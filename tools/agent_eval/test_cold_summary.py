"""Regression checks for the paired comparison, no model calls."""

from unittest import TestCase

from cold_summary import summary


class ColdSummary(TestCase):
    def test_arm_medians_and_pair_range(self):
        rows = []
        for arm, values in (("A", [1, 2, 4]), ("C", [2, 1, 1])):
            for index, value in enumerate(values):
                rows.append(
                    {
                        "arm": f"{arm}{index}",
                        "status": "pass",
                        "commands": 2,
                        "pass_s": value,
                        "session_s": value,
                        "usd": value,
                        "uncached_usd": value,
                        "input": 1,
                        "output": 1,
                        "reuse_ms": 1,
                    }
                )
        result = summary(rows)
        self.assertEqual(result["metrics"]["usd"]["saving_pct"], 50)
        self.assertEqual(result["metrics"]["usd"]["paired_range_pct"], [-100, 75])
        for bad in (
            rows[:-1],
            rows + rows[:1],
            [*rows[1:], dict(rows[0], status="failed")],
            [*rows[1:], dict(rows[0], usd="nan")],
        ):
            with self.assertRaises(ValueError):
                summary(bad)
