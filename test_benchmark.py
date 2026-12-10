"""验证实验指标和失败场景的汇总口径。"""
import unittest

from benchmark_reschedule import measure_result, run_experiment, summarize


class BenchmarkTests(unittest.TestCase):
    def test_metrics_count_changed_cells_and_zero_workload(self):
        config = {"employees": ["甲", "乙", "丙"], "days": ["周一", "周二"], "shifts": ["早班"], "max_weekly_shifts": 2, "unavailable": []}
        old = [("甲", "周一", "早班"), ("乙", "周二", "早班")]
        result = {"assignments": [("乙", "周一", "早班"), ("乙", "周二", "早班")]}
        self.assertEqual(measure_result(config, old, result), (1, 2))

    def test_failed_pair_is_counted_but_excluded_from_paired_means(self):
        rows = [
            {"case_id": 1, "method": "direct", "status": "OPTIMAL", "changed_shifts": 4, "workload_spread": 1, "elapsed_ms": 10},
            {"case_id": 1, "method": "minimal", "status": "OPTIMAL", "changed_shifts": 1, "workload_spread": 2, "elapsed_ms": 12},
            {"case_id": 2, "method": "direct", "status": "OPTIMAL", "changed_shifts": 8, "workload_spread": 1, "elapsed_ms": 20},
            {"case_id": 2, "method": "minimal", "status": "FAILED", "changed_shifts": None, "workload_spread": None, "elapsed_ms": 30},
        ]
        summary = summarize(rows)
        self.assertEqual(summary["paired_cases"], 1)
        self.assertEqual(summary["methods"]["direct"]["mean_changed_shifts"], 4)
        self.assertEqual(summary["methods"]["minimal"]["attempted"], 2)
        self.assertEqual(summary["methods"]["minimal"]["successful"], 1)

    def test_repeated_small_experiment_has_same_cases_and_quality(self):
        config = {"employees": ["甲", "乙", "丙"], "days": ["周一", "周二"], "shifts": ["早班"], "max_weekly_shifts": 2, "unavailable": []}
        first, second = run_experiment(config, cases=2, seed=7), run_experiment(config, cases=2, seed=7)
        self.assertEqual([case["new_leave"] for case in first["cases"]], [case["new_leave"] for case in second["cases"]])
        self.assertEqual(first["original"], second["original"])
        for a, b in zip(first["rows"], second["rows"]):
            for field in ("case_id", "method", "status", "changed_shifts", "workload_spread"):
                self.assertEqual(a[field], b[field])


if __name__ == "__main__":
    unittest.main()
