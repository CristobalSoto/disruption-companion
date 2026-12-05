"""Acciones de alto impacto: guardas, idempotencia y resultado indeterminado (decisiones 4 y 8)."""
import unittest
from datetime import datetime, timezone

from companion.actions import (ActionBlocked, OptionsExpired, request_rebooking,
                               send_notification)
from companion.engine import assess
from companion.privacy import sensitive_values
from companion.tools import MockTools, load_fixture

IN_TTL = datetime(2026, 9, 15, 11, 3, 0, tzinfo=timezone.utc)      # opciones vigentes
AFTER_TTL = datetime(2026, 9, 15, 11, 10, 0, tzinfo=timezone.utc)  # TTL de 120 s vencido
no_sleep = lambda _s: None


def adults_only():
    f = load_fixture()
    f["trip_context"]["passengers"][1] = {"passenger_id": "P2", "type": "ADULT"}
    return f


class RebookingGuardsTest(unittest.TestCase):
    def test_blocked_without_operator_approval_when_minor(self):
        tools = MockTools(load_fixture())
        a = assess("ABC123", tools)
        with self.assertRaises(ActionBlocked):
            request_rebooking(a, "O1", tools, now=IN_TTL, sleep=no_sleep)
        self.assertEqual(tools.called("create_rebooking_request"), [])

    def test_allowed_with_operator_approval(self):
        tools = MockTools(load_fixture())
        a = assess("ABC123", tools)
        out = request_rebooking(a, "O1", tools, now=IN_TTL, approved_by="ejecutivo-17", sleep=no_sleep)
        self.assertEqual(out.state, "REQUESTED")

    def test_discarded_option_cannot_be_executed(self):
        tools = MockTools(adults_only())
        a = assess("ABC123", tools)
        with self.assertRaises(ActionBlocked):
            request_rebooking(a, "O2", tools, now=IN_TTL, sleep=no_sleep)

    def test_expired_options_require_reassessment(self):
        tools = MockTools(adults_only())
        a = assess("ABC123", tools)
        with self.assertRaises(OptionsExpired):
            request_rebooking(a, "O1", tools, now=AFTER_TTL, sleep=no_sleep)


class IdempotencyTest(unittest.TestCase):
    def test_timeout_then_duplicate_is_success_with_same_key(self):
        # El primer 503 sí se procesó en el upstream: el reintento con la misma clave recibe 409.
        tools = MockTools(adults_only(), rebook_script=[503], processed_on_timeout=True)
        a = assess("ABC123", tools)
        out = request_rebooking(a, "O1", tools, now=IN_TTL, sleep=no_sleep)
        self.assertEqual(out.state, "REQUESTED")
        self.assertEqual(out.attempts, 2)
        keys = {key for _opt, key in tools.called("create_rebooking_request")}
        self.assertEqual(len(keys), 1)  # nunca se generó una clave nueva
        self.assertEqual(tools.called("create_human_case"), [])

    def test_persistent_timeout_is_unknown_and_escalated(self):
        tools = MockTools(adults_only(), rebook_script=[503, 503, 503])
        a = assess("ABC123", tools)
        out = request_rebooking(a, "O1", tools, now=IN_TTL, sleep=no_sleep)
        self.assertEqual(out.state, "UNKNOWN")
        self.assertIsNone(out.request_id)
        self.assertEqual(out.human_case_id, "HC-4471")
        reason, evidence = tools.called("create_human_case")[0]
        self.assertEqual(reason, "REBOOKING_OUTCOME_UNKNOWN")
        for value in sensitive_values(adults_only()["trip_context"]["passengers"]):
            self.assertNotIn(value, str(evidence))  # evidencia sin datos personales
        self.assertNotIn("email", str(evidence))
        self.assertEqual(tools.called("notify_passenger"), [])


class NotificationTest(unittest.TestCase):
    def test_verified_message_is_sent(self):
        tools = MockTools(load_fixture())
        a = assess("ABC123", tools)
        self.assertEqual(send_notification(a, tools), "NT-9912")

    def test_unverified_situation_is_never_notified(self):
        tools = MockTools(load_fixture(), fail={"get_operational_events"})
        a = assess("ABC123", tools)
        with self.assertRaises(ActionBlocked):
            send_notification(a, tools)
        self.assertEqual(tools.called("notify_passenger"), [])


if __name__ == "__main__":
    unittest.main()
