"""离线回归测试：模拟模型回复，不读取密钥或访问付费 API。"""
import copy
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from parse_request import build_config, parse_requirements
from scheduler import solve_schedule, validate_config


def base_config():
    return {
        "employees": ["小王", "小李", "小张", "小刘", "小陈", "小赵"],
        "days": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"],
        "shifts": ["早班", "晚班"],
        "max_weekly_shifts": 4,
        "unavailable": [{"employee": "小王", "day": "周三"}, {"employee": "小李", "day": "周一"}],
    }


class SolverTests(unittest.TestCase):
    def test_feasible_schedule_and_counts(self):
        for limit in (4, 5):
            with self.subTest(limit=limit):
                config = base_config()
                config["max_weekly_shifts"] = limit
                result = solve_schedule(config)
                assignments = result["assignments"]
                coverage = Counter((day, shift) for name, day, shift in assignments)
                self.assertTrue(all(coverage[day, shift] == 1 for day in config["days"] for shift in config["shifts"]))
                daily = Counter((name, day) for name, day, shift in assignments)
                self.assertTrue(all(value <= 1 for value in daily.values()))
                self.assertTrue(all(daily[item["employee"], item["day"]] == 0 for item in config["unavailable"]))
                actual = Counter(name for name, day, shift in assignments)
                self.assertEqual(result["workloads"], dict(actual))
                self.assertTrue(all(value <= limit for value in actual.values()))
                self.assertEqual(result["spread"], 1)
                self.assertEqual(result["status"], "OPTIMAL")

    def test_infeasible_conditions(self):
        config = base_config()
        config["max_weekly_shifts"] = 2
        with self.assertRaisesRegex(ValueError, "没有可行排班"):
            solve_schedule(config)

    def test_invalid_configuration(self):
        for field, value in [("employees", []), ("days", "周一"), ("shifts", ["早班", "早班"]), ("max_weekly_shifts", True), ("unavailable", [{"employee": "陌生人", "day": "周一"}])]:
            with self.subTest(field=field):
                config = base_config()
                config[field] = value
                with self.assertRaises(ValueError):
                    validate_config(config)


class ParserTests(unittest.TestCase):
    def test_parse_with_simulated_response(self):
        data = {"error": None, "max_weekly_shifts": 3, "unavailable": []}
        response = SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content='{"error": null, "max_weekly_shifts": 3, "unavailable": []}'))])
        base = base_config()
        original = copy.deepcopy(base)
        with patch("parse_request.load_dotenv"), patch("parse_request.os.getenv", return_value="offline-test"), patch("parse_request.OpenAI") as client:
            client.return_value.chat.completions.create.return_value = response
            result = parse_requirements("没有人请假，每人最多3班。", base)
            client.return_value.chat.completions.create.assert_called_once()
        self.assertEqual(result["max_weekly_shifts"], data["max_weekly_shifts"])
        self.assertEqual(result["unavailable"], [])
        self.assertEqual(base, original)

    def test_reject_invalid_or_unsupported_response(self):
        valid = {"error": None, "max_weekly_shifts": 4, "unavailable": []}
        cases = [dict(valid, error="半天请假暂未支持"), dict(valid, max_weekly_shifts=True), dict(valid, unavailable=[{"employee": "陌生人", "day": "周一"}]), dict(valid, extra="未支持条件")]
        for data in cases:
            with self.subTest(data=data), self.assertRaises(ValueError):
                build_config(base_config(), data)


class WebTests(unittest.TestCase):
    def app(self):
        return AppTest.from_file(str(Path(__file__).with_name("app.py")), default_timeout=15).run()

    def test_review_generate_and_invalidate_on_edit(self):
        with patch("parse_request.parse_requirements", return_value=base_config()) as parse:
            app = self.app()
            self.assertEqual(len(app.exception), 0)
            parse.assert_not_called()
            app.button(key="parse").click().run()
            self.assertTrue(app.button(key="solve").disabled)
            self.assertNotIn("result", app.session_state)
            app.checkbox(key="confirmed").check().run()
            app.button(key="solve").click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(app.session_state["result"]["spread"], 1)
            self.assertEqual(len(app.dataframe), 3)
            parse.assert_called_once()
            app.text_area(key="request_text").set_value("小张周一请假。").run()
            self.assertNotIn("parsed", app.session_state)
            self.assertNotIn("result", app.session_state)
            parse.assert_called_once()

    def test_failed_reparse_clears_previous_result(self):
        with patch("parse_request.parse_requirements", return_value=base_config()) as parse:
            app = self.app()
            app.button(key="parse").click().run()
            app.checkbox(key="confirmed").check().run()
            app.button(key="solve").click().run()
            self.assertIn("result", app.session_state)
            parse.side_effect = ValueError("半天请假暂未支持")
            app.button(key="parse").click().run()
            self.assertNotIn("result", app.session_state)
            self.assertNotIn("parsed", app.session_state)
            self.assertIn("半天请假", app.error[0].value)
            self.assertEqual(len(app.exception), 0)

    def test_infeasible_conditions_do_not_show_schedule(self):
        config = base_config()
        config["max_weekly_shifts"] = 2
        with patch("parse_request.parse_requirements", return_value=config):
            app = self.app()
            app.button(key="parse").click().run()
            app.checkbox(key="confirmed").check().run()
            app.button(key="solve").click().run()
            self.assertNotIn("result", app.session_state)
            self.assertIn("没有可行排班", app.error[0].value)
            self.assertEqual(len(app.exception), 0)

    def generate_original(self):
        app = self.app()
        app.button(key="parse").click().run()
        app.checkbox(key="confirmed").check().run()
        app.button(key="solve").click().run()
        return app

    def add_leave_for_assigned_employee(self, app):
        config = app.session_state["parsed"]
        day, shift = config["days"][0], config["shifts"][0]
        employee = next(name for name, d, s in app.session_state["result"]["assignments"] if d == day and s == shift)
        app.selectbox(key="leave_employee").select(employee).run()
        app.selectbox(key="leave_day").select(day).run()
        app.button(key="reschedule").click().run()
        return employee, day

    def test_reschedule_preserves_original_and_needs_no_extra_api(self):
        with patch("parse_request.parse_requirements", return_value=base_config()) as parse:
            app = self.generate_original()
            original = copy.deepcopy(app.session_state["result"])
            original_config = copy.deepcopy(app.session_state["parsed"])
            employee, day = self.add_leave_for_assigned_employee(app)
            preview = app.session_state["rescheduled"]
            self.assertEqual(app.session_state["result"], original)
            self.assertEqual(app.session_state["parsed"], original_config)
            self.assertEqual(preview["config"]["unavailable"], original_config["unavailable"] + [{"employee": employee, "day": day}])
            self.assertEqual(preview["result"]["change_count"], 1)
            self.assertFalse(any(name == employee and d == day for name, d, s in preview["result"]["assignments"]))
            self.assertEqual(len(app.exception), 0)
            parse.assert_called_once()

    def test_selection_and_request_changes_invalidate_preview(self):
        with patch("parse_request.parse_requirements", return_value=base_config()) as parse:
            app = self.generate_original()
            self.add_leave_for_assigned_employee(app)
            self.assertIn("rescheduled", app.session_state)
            original = copy.deepcopy(app.session_state["result"])
            app.selectbox(key="leave_day").select("周二").run()
            self.assertNotIn("rescheduled", app.session_state)
            self.assertEqual(app.session_state["result"], original)
            app.button(key="reschedule").click().run()
            self.assertIn("rescheduled", app.session_state)
            app.text_area(key="request_text").set_value("小张周五请假。").run()
            for key in ("parsed", "result", "rescheduled"):
                self.assertNotIn(key, app.session_state)
            self.assertEqual(len(app.exception), 0)
            parse.assert_called_once()

    def test_failed_reschedule_keeps_original_without_stale_preview(self):
        config = base_config()
        config["unavailable"] = [{"employee": name, "day": "周一"} for name in config["employees"][2:]]
        with patch("parse_request.parse_requirements", return_value=config) as parse:
            app = self.generate_original()
            original = copy.deepcopy(app.session_state["result"])
            app.selectbox(key="leave_employee").select("小王").run()
            app.selectbox(key="leave_day").select("周一").run()
            app.button(key="reschedule").click().run()
            self.assertNotIn("rescheduled", app.session_state)
            self.assertEqual(app.session_state["result"], original)
            self.assertIn("没有可行排班", app.error[0].value)
            self.assertEqual(len(app.exception), 0)
            parse.assert_called_once()

    def test_regenerating_original_removes_reschedule_preview(self):
        with patch("parse_request.parse_requirements", return_value=base_config()) as parse:
            app = self.generate_original()
            self.add_leave_for_assigned_employee(app)
            self.assertIn("rescheduled", app.session_state)
            app.button(key="solve").click().run()
            self.assertNotIn("rescheduled", app.session_state)
            self.assertIn("result", app.session_state)
            self.assertEqual(len(app.exception), 0)
            parse.assert_called_once()


if __name__ == "__main__":
    unittest.main()
