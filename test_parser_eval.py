"""评分器与调用记录的离线测试；其中的模拟正确率不代表真实模型效果。"""
import contextlib
import copy
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx2
from openai import APIConnectionError, APIStatusError

from evaluate_parser import evaluate_cases, gold_config, load_dataset, report_text, score_prediction
from parse_request import ParserSetupError, RequirementRejected, build_config, parse_requirements


class ParserEvalTests(unittest.TestCase):
    def setUp(self):
        self.dataset = load_dataset()
        self.base = self.dataset["base_config"]

    def test_dataset_size_and_smoke_category_coverage(self):
        cases = self.dataset["cases"]
        self.assertEqual(len(cases), 24)
        self.assertEqual({case["category"] for case in cases[:3]}, {"supported", "clarify", "unsupported"})

    def test_semantic_match_ignores_order_and_repeated_leave(self):
        case = self.dataset["cases"][0]
        config = gold_config(self.base, case["expected"])
        config["unavailable"] = list(reversed(config["unavailable"])) + config["unavailable"][:1]
        self.assertTrue(score_prediction(self.base, case, "accept", config))

    def test_wrong_limit_or_missing_leave_does_not_pass(self):
        case = self.dataset["cases"][0]
        config = gold_config(self.base, case["expected"])
        config["max_weekly_shifts"] = 5
        self.assertFalse(score_prediction(self.base, case, "accept", config))
        config = gold_config(self.base, case["expected"])
        config["unavailable"].pop()
        self.assertFalse(score_prediction(self.base, case, "accept", config))

    def test_technical_error_is_not_a_correct_rejection(self):
        case = self.dataset["cases"][1]
        self.assertTrue(score_prediction(self.base, case, "reject"))
        for outcome in ("parse_error", "api_error", "setup_error", "accept"):
            self.assertFalse(score_prediction(self.base, case, outcome))

    def test_mocked_mixed_cases_are_scored_without_network(self):
        by_text = {case["text"]: case for case in self.dataset["cases"]}
        original = copy.deepcopy(self.base)

        def fake_parser(text, base, trace=None):
            case = by_text[text]
            base["unavailable"] = []
            if case["expected"]["decision"] == "reject":
                raise RequirementRejected("需要澄清或暂不支持")
            return gold_config(base, case["expected"])

        with contextlib.redirect_stdout(io.StringIO()):
            result = evaluate_cases(self.dataset, 3, parser=fake_parser)
        self.assertEqual(result["summary"]["correct"], 3)
        self.assertEqual(result["summary"]["scored"], 3)
        self.assertEqual(self.dataset["base_config"], original)

    def test_malformed_outputs_are_failures_including_reject_cases(self):
        def fake_parser(text, base, trace=None):
            raise ValueError("错误 JSON")

        with contextlib.redirect_stdout(io.StringIO()):
            result = evaluate_cases(self.dataset, 3, parser=fake_parser)
        self.assertEqual(result["summary"]["correct"], 0)
        self.assertEqual(result["summary"]["scored"], 3)

    def test_setup_or_connection_failure_stops_without_semantic_score(self):
        request = httpx2.Request("POST", "https://example.invalid/chat/completions")
        failures = (
            ParserSetupError("缺少配置"),
            APIConnectionError(request=request),
            APIStatusError("fixture", response=httpx2.Response(402, request=request), body=None),
        )
        for failure in failures:
            def fake_parser(text, base, trace=None):
                raise failure

            with self.subTest(failure=type(failure).__name__), contextlib.redirect_stdout(io.StringIO()):
                result = evaluate_cases(self.dataset, 3, parser=fake_parser)
            self.assertEqual(result["summary"]["attempted"], 1)
            self.assertEqual(result["summary"]["scored"], 0)
            self.assertIn("未完成", report_text(result["summary"]))

    def test_invalid_error_field_is_not_business_rejection(self):
        for value in (False, 0, "", {}, []):
            with self.subTest(value=value):
                try:
                    build_config(self.base, {"error": value, "max_weekly_shifts": 5, "unavailable": []})
                except RequirementRejected:
                    self.fail("无效 error 字段不能计作业务拒绝")
                except ValueError:
                    pass
                else:
                    self.fail("无效 error 字段应被拒绝")

    def test_refusal_trace_preserves_model_and_usage_without_credentials(self):
        trace = {}
        response = SimpleNamespace(
            model="offline-fixture-model",
            usage=SimpleNamespace(model_dump=lambda: {"prompt_tokens": 11, "completion_tokens": 6}),
            choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=json.dumps({"error": "半天请假暂未支持", "max_weekly_shifts": 5, "unavailable": []})))],
        )
        with patch("parse_request.load_dotenv"), patch("parse_request.os.getenv", return_value="offline-dummy-key"), patch("parse_request.OpenAI") as client:
            client.return_value.chat.completions.create.return_value = response
            with self.assertRaises(RequirementRejected):
                parse_requirements("小王周三上午请假。", self.base, trace=trace)
        self.assertEqual(trace["model_returned"], "offline-fixture-model")
        self.assertEqual(trace["usage"]["prompt_tokens"], 11)
        self.assertNotIn("offline-dummy-key", json.dumps(trace))

    def test_completed_record_is_checkpointed_before_interruption(self):
        saved = []
        count = 0

        def fake_parser(text, base, trace=None):
            nonlocal count
            count += 1
            if count == 2:
                raise KeyboardInterrupt
            return gold_config(base, self.dataset["cases"][0]["expected"])

        def checkpoint(rows, details):
            saved.append(copy.deepcopy(rows))

        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            evaluate_cases(self.dataset, 3, parser=fake_parser, on_record=checkpoint)
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0][0]["id"], "S01")


if __name__ == "__main__":
    unittest.main()
