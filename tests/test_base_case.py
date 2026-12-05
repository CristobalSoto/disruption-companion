"""Caso base del enunciado (ABC123): María y Tomás pierden la conexión en Lima."""
import unittest

from companion.engine import NextStep, TripStatus, assess
from companion.privacy import sensitive_values
from companion.tools import MockTools, load_fixture


class BaseCaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = load_fixture()
        cls.a = assess("ABC123", MockTools(cls.fixture))

    def test_degraded_and_stale_source_is_ignored(self):  # decisión 2
        legacy = next(e for e in self.a.discarded_events if e["event_id"] == "E-1012")
        self.assertIn("SOURCE_DEGRADED", legacy["reasons"])
        self.assertIn("STALE", legacy["reasons"])
        s1 = self.a.segments[0]
        self.assertEqual(s1["status"], "DELAYED")
        self.assertEqual(s1["delay_minutes"], 160)

    def test_missed_connection_is_deduced(self):  # decisiones 1 y 3
        self.assertEqual(self.a.segments[0]["projected_arrival"], "2026-09-15 20:35")
        conn = self.a.connections[0]
        self.assertTrue(conn["missed"])
        self.assertEqual(conn["available_minutes"], -90)
        self.assertEqual(self.a.trip_status, TripStatus.DISRUPTED)

    def test_entitlements_come_from_policy_rules(self):
        rules = {e["rule_id"] for e in self.a.entitlements}
        self.assertEqual(rules, {"R3", "R5"})  # R1 no aplica: 160 < 180
        self.assertEqual(self.a.policy_version, "POL-DELAY-2026-03")

    def test_options_filtered_and_o1_recommended(self):  # decisiones 5 y 7
        self.assertEqual(self.a.recommended_option["option_id"], "O1")
        discarded = {d["option_id"]: d["reasons"] for d in self.a.discarded_options}
        self.assertIn("INSUFFICIENT_SEATS", discarded["O2"])
        self.assertIn("CHARGES_FARE_DIFFERENCE", discarded["O2"])
        self.assertIn("REFUND_REQUIRES_HUMAN", discarded["O3"])

    def test_minor_requires_human_approval(self):  # decisión 4
        self.assertEqual(self.a.next_step, NextStep.HUMAN_APPROVAL_REQUIRED)

    def test_overnight_flagged_for_operator_not_promised(self):  # decisión 6
        self.assertTrue(any("POSSIBLE_ACCOMMODATION_NEED" in n for n in self.a.operator_notes))
        self.assertNotIn("hotel", self.a.passenger_message["text"].lower())
        self.assertNotIn("alojamiento", self.a.passenger_message["text"].lower())

    def test_message_has_policy_ref_and_no_personal_data(self):
        msg = self.a.passenger_message
        self.assertEqual(msg["policy_ref"], "POL-DELAY-2026-03")
        self.assertIn("LA2412", msg["text"])
        for value in sensitive_values(self.fixture["trip_context"]["passengers"]):
            self.assertNotIn(value, msg["text"])
        for p in self.a.passengers:
            self.assertEqual(set(p) - {"passenger_id", "type", "age"}, set())


if __name__ == "__main__":
    unittest.main()
