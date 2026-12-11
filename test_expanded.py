"""扩展实验的生成、配对统计和小规模完整运行检查。"""
import contextlib
import io
import unittest
from unittest.mock import patch

from benchmark_expanded import METHODS, make_config, run_suite
from benchmark_reschedule import summarize


class ExpandedTests(unittest.TestCase):
    def test_generated_conditions_are_reproducible(self):
        first, second = make_config(6, 2, 7), make_config(6, 2, 7)
        self.assertEqual(first, second)
        self.assertEqual(len(first["days"]), 7)
        self.assertNotEqual(first["unavailable"], make_config(6, 2, 8)["unavailable"])

    def test_summary_requires_all_three_methods(self):
        rows = [{"case_id": 1, "method": method, "status": "OPTIMAL", "changed_shifts": 1, "workload_spread": 1, "elapsed_ms": 1} for method in ("direct", "minimal")]
        summary = summarize(rows, METHODS)
        self.assertEqual(summary["paired_cases"], 0)
        self.assertIsNone(summary["methods"]["direct"]["mean_changed_shifts"])

    def test_small_suite_preserves_all_conditions_and_three_runs(self):
        with contextlib.redirect_stdout(io.StringIO()):
            data = run_suite(1, 1, seed=7, scales=[("test", 3, 1)])
        self.assertEqual(data["summary"]["paired_cases"], 1)
        self.assertEqual(len(data["rows"]), 3)
        self.assertEqual(set(data["cases"][0]["runs"]), set(METHODS))
        self.assertEqual(data["cases"][0]["config"]["unavailable"][:-1], data["references"][0]["config"]["unavailable"])

    def test_failed_reference_is_recorded_without_resampling(self):
        with patch("benchmark_expanded.solve_schedule", side_effect=RuntimeError("未获得方案")) as solve, contextlib.redirect_stdout(io.StringIO()):
            data = run_suite(1, 2, seed=7, scales=[("test", 3, 1)])
        self.assertEqual(solve.call_count, 1)
        self.assertEqual(len(data["rows"]), 6)
        self.assertTrue(all(row["status"] == "SKIPPED_REFERENCE" for row in data["rows"]))
        self.assertEqual(data["summary"]["paired_cases"], 0)


if __name__ == "__main__":
    unittest.main()
