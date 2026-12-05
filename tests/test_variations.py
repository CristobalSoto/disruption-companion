"""Variaciones del caso base: el motor no está hecho a la medida de ABC123."""
import unittest

from companion.engine import NextStep, TripStatus, assess
from companion.tools import MockTools, load_fixture


def fixture_with(**changes):
    f = load_fixture()
    for fn in changes.values():
        fn(f)
    return f


class SourceReconciliationTest(unittest.TestCase):
    def test_conflict_between_healthy_sources_goes_to_human(self):
        def legacy_healthy_and_fresh(f):
            f["operational_events"]["_meta"]["sources_degraded"] = []
            f["operational_events"]["events"][2]["recorded_at"] = "2026-09-15T10:50:00Z"
        a = assess("ABC123", MockTools(fixture_with(x=legacy_healthy_and_fresh)))
        self.assertEqual(a.trip_status, TripStatus.UNVERIFIED)
        self.assertEqual(a.next_step, NextStep.HUMAN_REVIEW)
        self.assertEqual(a.review_reasons[0]["code"], "SOURCE_CONFLICT")
        self.assertIsNone(a.passenger_message)  # no se comunica nada no verificado
        self.assertIsNone(a.recommended_option)

    def test_same_category_different_detail_uses_hierarchy(self):
        def airport_reports_other_delay(f):
            f["operational_events"]["events"].append({
                "event_id": "E-1020", "segment_id": "S1", "type": "DELAY", "delay_minutes": 120,
                "new_departure": "16:30", "source": "AIRPORT_FEED",
                "recorded_at": "2026-09-15T10:58:00Z"})
        a = assess("ABC123", MockTools(fixture_with(x=airport_reports_other_delay)))
        self.assertEqual(a.segments[0]["delay_minutes"], 160)  # OPS_CORE manda
        self.assertEqual(a.trip_status, TripStatus.DISRUPTED)

    def test_unknown_event_type_is_not_guessed(self):
        def diversion(f):
            f["operational_events"]["events"].append({
                "event_id": "E-1030", "segment_id": "S1", "type": "DIVERSION",
                "source": "OPS_CORE", "recorded_at": "2026-09-15T11:00:00Z"})
        a = assess("ABC123", MockTools(fixture_with(x=diversion)))
        self.assertEqual(a.next_step, NextStep.HUMAN_REVIEW)
        self.assertEqual(a.review_reasons[0]["code"], "UNKNOWN_EVENT")


class RelevanceTest(unittest.TestCase):
    def _with_delay(self, minutes, new_dep):
        def set_delay(f):
            ev = f["operational_events"]["events"][0]
            ev["delay_minutes"], ev["new_departure"] = minutes, new_dep
        return fixture_with(x=set_delay)

    def test_small_delay_keeping_connection_is_informational(self):
        a = assess("ABC123", MockTools(self._with_delay(5, "14:35")))
        self.assertFalse(a.connections[0]["missed"])  # 65 min disponibles >= 60
        self.assertEqual(a.trip_status, TripStatus.INFORMATIONAL)
        self.assertEqual(a.next_step, NextStep.INFORM_ONLY)
        self.assertEqual(a.entitlements, [])

    def test_delay_below_threshold_can_still_miss_connection(self):
        a = assess("ABC123", MockTools(self._with_delay(20, "14:50")))
        self.assertTrue(a.connections[0]["missed"])  # 50 min < 60
        self.assertEqual(a.trip_status, TripStatus.DISRUPTED)


class PolicyAndOptionsTest(unittest.TestCase):
    def test_adults_only_gets_automatic_offer(self):
        def no_minor(f):
            f["trip_context"]["passengers"][1] = {"passenger_id": "P2", "name": "X", "type": "ADULT"}
        a = assess("ABC123", MockTools(fixture_with(x=no_minor)))
        self.assertEqual({e["rule_id"] for e in a.entitlements}, {"R3"})
        self.assertEqual(a.next_step, NextStep.AUTO_OFFER)
        self.assertEqual(a.recommended_option["option_id"], "O1")

    def test_no_valid_option_goes_to_human(self):
        def o1_full(f):
            f["eligible_options"]["options"][0]["seats_available"] = 1
        a = assess("ABC123", MockTools(fixture_with(x=o1_full)))
        self.assertEqual(a.next_step, NextStep.HUMAN_REVIEW)
        self.assertEqual(a.review_reasons[0]["code"], "NO_VALID_OPTION")

    def test_unsupported_rule_condition_goes_to_human(self):
        def or_rule(f):
            f["policy_rules"]["DELAY"]["rules"].append({
                "rule_id": "R9", "condition": "delay_minutes > 60 OR weather == true",
                "entitlement": "X", "requires_human_approval": False})
        a = assess("ABC123", MockTools(fixture_with(x=or_rule)))
        self.assertEqual(a.next_step, NextStep.HUMAN_REVIEW)
        self.assertIn({"code": "RULE_UNSUPPORTED", "detail": "R9"}, a.review_reasons)

    def test_option_with_superseded_policy_is_discarded(self):
        def old_policy(f):
            f["eligible_options"]["options"][0]["policy_ref"] = "POL-DELAY-2025-11"
        a = assess("ABC123", MockTools(fixture_with(x=old_policy)))
        o1 = next(d for d in a.discarded_options if d["option_id"] == "O1")
        self.assertIn("POLICY_SUPERSEDED", o1["reasons"])


class ToolFailureTest(unittest.TestCase):
    def test_trip_context_unavailable(self):
        a = assess("ABC123", MockTools(load_fixture(), fail={"get_trip_context"}))
        self.assertEqual(a.next_step, NextStep.HUMAN_REVIEW)
        self.assertEqual(a.review_reasons[0]["code"], "TRIP_CONTEXT_UNAVAILABLE")

    def test_events_unavailable_means_unverified(self):
        a = assess("ABC123", MockTools(load_fixture(), fail={"get_operational_events"}))
        self.assertEqual(a.trip_status, TripStatus.UNVERIFIED)
        self.assertIsNone(a.passenger_message)

    def test_unknown_booking(self):
        a = assess("ZZZ999", MockTools(load_fixture()))
        self.assertEqual(a.review_reasons[0]["detail"], "NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
