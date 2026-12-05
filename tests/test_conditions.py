import unittest

from companion.conditions import UnsupportedCondition, evaluate


class ConditionsTest(unittest.TestCase):
    def test_comparison_and_flags(self):
        self.assertTrue(evaluate("delay_minutes >= 180", {"delay_minutes": 200}))
        self.assertFalse(evaluate("delay_minutes >= 180", {"delay_minutes": 160}))
        self.assertTrue(evaluate("missed_connection == true", {"missed_connection": True}))
        self.assertTrue(evaluate("delay_minutes >= 240 AND international",
                                 {"delay_minutes": 300, "international": True}))

    def test_three_valued_logic(self):
        self.assertIsNone(evaluate("missed_connection == true", {}))  # dato faltante = desconocido
        # Una cláusula falsa basta aunque falte la otra
        self.assertFalse(evaluate("delay_minutes >= 240 AND international", {"delay_minutes": 160}))
        self.assertIsNone(evaluate("delay_minutes >= 240 AND international", {"delay_minutes": 300}))

    def test_unsupported_syntax_is_rejected_not_executed(self):
        for cond in ("a > 1 OR b > 2", "(a > 1)", "__import__('os').system('x')", "a in [1,2]"):
            with self.assertRaises(UnsupportedCondition):
                evaluate(cond, {"a": 1, "b": 2})


if __name__ == "__main__":
    unittest.main()
