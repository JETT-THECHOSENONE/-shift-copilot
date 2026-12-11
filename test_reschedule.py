"""最小改动重排的离线测试。"""
import copy
import itertools
import unittest

from scheduler import solve_schedule
from validator import validate_schedule


def tiny_config():
    return {
        "employees": ["小王", "小李", "小张"],
        "days": ["周一", "周二", "周三"],
        "shifts": ["早班"],
        "max_weekly_shifts": 1,
        "unavailable": [],
    }


class RescheduleTests(unittest.TestCase):
    def test_balance_priority_then_minimal_changes(self):
        config = tiny_config()
        config["employees"] = ["小王", "小李"]
        config["days"] = ["周一", "周二"]
        config["max_weekly_shifts"] = 2
        previous = [("小王", "周一", "早班"), ("小王", "周二", "早班")]
        result = solve_schedule(config, previous, replan_priority="balance", random_seed=7)
        self.assertEqual((result["spread"], result["change_count"]), (0, 1))
        self.assertEqual(result["status"], "OPTIMAL")

    def test_invalid_priority_or_time_limit(self):
        with self.assertRaisesRegex(ValueError, "优先级"):
            solve_schedule(tiny_config(), replan_priority="unknown")
        for limit in (0, -1, float("nan"), float("inf"), True):
            with self.subTest(limit=limit), self.assertRaisesRegex(ValueError, "时间上限"):
                solve_schedule(tiny_config(), time_limit_seconds=limit)

    def test_preserve_valid_schedule_before_improving_balance(self):
        config = tiny_config()
        config["employees"] = ["小王", "小李"]
        config["days"] = ["周一", "周二"]
        config["max_weekly_shifts"] = 2
        previous = [("小王", "周一", "早班"), ("小王", "周二", "早班")]
        result = solve_schedule(config, previous)
        self.assertEqual(result["change_count"], 0)
        self.assertEqual(result["spread"], 2)
        self.assertEqual(result["changes"], [])
        self.assertEqual(set(result["assignments"]), set(previous))

    def test_one_change_and_fairness_tiebreak(self):
        config = tiny_config()
        config["max_weekly_shifts"] = 3
        config["unavailable"] = [{"employee": "小王", "day": "周一"}]
        previous = [("小王", "周一", "早班"), ("小王", "周二", "早班"), ("小李", "周三", "早班")]
        original = copy.deepcopy(previous)
        result = solve_schedule(config, previous)
        self.assertEqual(result["change_count"], 1)
        self.assertEqual(result["spread"], 0)
        self.assertEqual(result["changes"], [{"day": "周一", "shift": "早班", "before": "小王", "after": "小张"}])
        self.assertEqual(previous, original)

    def test_swap_matches_exhaustive_search(self):
        config = tiny_config()
        config["unavailable"] = [{"employee": "小王", "day": "周一"}]
        previous = [("小王", "周一", "早班"), ("小李", "周二", "早班"), ("小张", "周三", "早班")]
        best = None
        # 仅 27 个候选，独立枚举该小例子的真实最优目标。
        for names in itertools.product(config["employees"], repeat=3):
            records = [(name, day, "早班") for name, day in zip(names, config["days"])]
            if validate_schedule(records, config["employees"], config["days"], config["shifts"], 1, {("小王", "周一")}):
                continue
            changes = sum(new[0] != old[0] for new, old in zip(records, previous))
            counts = [names.count(name) for name in config["employees"]]
            objective = (changes, max(counts) - min(counts))
            best = objective if best is None else min(best, objective)
        result = solve_schedule(config, previous)
        self.assertEqual(best, (2, 0))
        self.assertEqual((result["change_count"], result["spread"]), best)
        self.assertEqual(result["status"], "OPTIMAL")

    def test_infeasible_new_leave(self):
        config = tiny_config()
        config["unavailable"] = [{"employee": "小王", "day": day} for day in config["days"]]
        previous = [("小王", "周一", "早班"), ("小李", "周二", "早班"), ("小张", "周三", "早班")]
        with self.assertRaisesRegex(ValueError, "没有可行排班"):
            solve_schedule(config, previous)

    def test_reject_incomplete_reference(self):
        with self.assertRaisesRegex(ValueError, "原排班"):
            solve_schedule(tiny_config(), [("小王", "周一", "早班")])

    def test_reject_reference_outside_current_roster(self):
        previous = [("陌生人", "周一", "早班"), ("小李", "周二", "早班"), ("小张", "周三", "早班")]
        with self.assertRaisesRegex(ValueError, "原排班"):
            solve_schedule(tiny_config(), previous)


if __name__ == "__main__":
    unittest.main()
