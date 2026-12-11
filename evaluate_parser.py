"""默认仅检查样本；显式 --live 才调用模型，每条最多一次，不自动重试。"""
import argparse
import copy
import csv
from datetime import datetime, timedelta, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import time

from openai import APIConnectionError, APIStatusError

from parse_request import MODEL, ParserSetupError, RequirementRejected, parse_requirements
from scheduler import validate_config

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "eval_data" / "parser_cases.json"
CATEGORIES = {"supported": "可处理需求", "clarify": "需澄清或未知信息", "unsupported": "未支持需求"}
SCORABLE = {"accept", "reject", "parse_error"}


def canonical(config):
    validate_config(config)
    return (
        tuple(config["employees"]), tuple(config["days"]), tuple(config["shifts"]),
        config["max_weekly_shifts"], frozenset((item["employee"], item["day"]) for item in config["unavailable"]),
    )


def gold_config(base, expected):
    result = copy.deepcopy(base)
    result["max_weekly_shifts"] = expected["max_weekly_shifts"]
    result["unavailable"] = copy.deepcopy(expected["unavailable"])
    return result


def load_dataset(path=DATASET):
    dataset = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    validate_config(dataset["base_config"])
    if not isinstance(dataset["cases"], list) or not dataset["cases"]:
        raise ValueError("测试集必须包含样本。")
    seen = set()
    for case in dataset["cases"]:
        if not isinstance(case["id"], str) or not case["id"].strip() or case["id"] in seen:
            raise ValueError("样本编号必须为非空且不能重复。")
        seen.add(case["id"])
        if case["category"] not in CATEGORIES or not isinstance(case["text"], str) or not case["text"].strip():
            raise ValueError("样本类别或需求文字有误。")
        expected = case["expected"]
        if expected["decision"] not in ("accept", "reject"):
            raise ValueError("标准答案必须明确接受或拒绝。")
        if expected["decision"] == "accept":
            canonical(gold_config(dataset["base_config"], expected))
    return dataset


def score_prediction(base, case, outcome, config=None):
    if outcome not in ("accept", "reject"):
        return False
    expected = case["expected"]
    if expected["decision"] == "reject":
        return outcome == "reject"
    if outcome != "accept":
        return False
    try:
        return canonical(config) == canonical(gold_config(base, expected))
    except (ValueError, KeyError, TypeError):
        return False


def summarize(rows, selected):
    scored = [row for row in rows if row["outcome"] in SCORABLE]
    summary = {"selected": selected, "attempted": len(rows), "scored": len(scored),
               "correct": sum(row["correct"] for row in scored), "categories": {}}
    for category in CATEGORIES:
        group = [row for row in scored if row["category"] == category]
        summary["categories"][category] = {"scored": len(group), "correct": sum(row["correct"] for row in group)}
    return summary


def evaluate_cases(dataset, limit, parser=parse_requirements, on_record=None):
    selected = dataset["cases"][:limit]
    if not selected or limit < 1 or limit > len(dataset["cases"]):
        raise ValueError("limit 必须介于 1 和测试集样本总数之间。")
    rows, details = [], []
    for case in selected:
        trace, predicted, stop = {}, None, False
        started = time.perf_counter()
        error = ""
        try:
            predicted = parser(case["text"], copy.deepcopy(dataset["base_config"]), trace=trace)
            outcome = "accept"
        except RequirementRejected as rejection:
            outcome, error = "reject", str(rejection)
        except ParserSetupError as setup_error:
            outcome, error, stop = "setup_error", str(setup_error), True
        except APIStatusError as api_error:
            outcome, error, stop = "api_error", f"HTTP 状态码：{api_error.status_code}", True
        except APIConnectionError:
            outcome, error, stop = "api_error", "模型连接失败或超时", True
        except (ValueError, KeyError, TypeError) as parse_error:
            outcome, error = "parse_error", str(parse_error)
        row = {
            "id": case["id"], "category": case["category"], "expected": case["expected"]["decision"],
            "outcome": outcome, "correct": score_prediction(dataset["base_config"], case, outcome, predicted),
            "elapsed_ms": (time.perf_counter() - started) * 1000,
            "prompt_tokens": (trace.get("usage") or {}).get("prompt_tokens"),
            "completion_tokens": (trace.get("usage") or {}).get("completion_tokens"), "error": error,
        }
        rows.append(row)
        details.append({"case": case, "predicted_config": predicted, "trace": trace, "record": row})
        if on_record is not None:
            on_record(rows, details)
        label = "正确" if row["correct"] else "未通过"
        print(f"{len(rows)}/{len(selected)} {case['id']}：{label}，结果={outcome}", flush=True)
        if stop:
            print("错误详情：", error, flush=True)
            print("本地配置或接口异常，已停止后续调用，并保留已完成记录。", flush=True)
            break
    return {"rows": rows, "details": details, "summary": summarize(rows, len(selected))}


def report_text(summary):
    lines = ["# 中文需求解析开发集评测", "", f"计划评测：{summary['selected']} 条；已尝试：{summary['attempted']} 条；可评分：{summary['scored']} 条。"]
    if summary["scored"]:
        lines.append(f"已评分样本正确：{summary['correct']}/{summary['scored']}，即 {summary['correct'] / summary['scored']:.1%}。")
    if summary["scored"] < summary["selected"]:
        lines.append("本轮尚未完成，不能把已评分子集的比例当作整轮或完整测试集准确率。")
    lines += ["", "| 类别 | 正确 / 可评分 |", "| --- | --- |"]
    for category, label in CATEGORIES.items():
        group = summary["categories"][category]
        lines.append(f"| {label} | {group['correct']} / {group['scored']} |")
    lines += ["", "评分口径：", "",
              "- 可处理需求须与预设标准答案一致：员工、日期、班次保持不变，周上限和请假集合正确；请假记录顺序和重复项不影响语义比较。",
              "- 需拒绝需求只在模型明确返回非空业务拒绝原因时计正确；JSON/字段错误不算正确拒绝。暂不自动判断拒绝理由文本是否充分。",
              "- JSON/字段等解析错误计为未通过；鉴权、余额、连接和本地配置异常单列，不混作语义拒绝，并停止后续调用。",
              "- 这些是助手辅助编写的预设开发样本，尚未独立人工标注，不是独立留出集；3 条试测只能检查流程，不能代表 24 条完整开发集表现。",
              "- 修改提示词若参考了这些样本，应使用新留出样本再次验证；本评测不检查排班可行性，也不代表真实业务泛化能力。",
              "- 模型回复、标准答案、逐条错误、用量和源码指纹保存在同目录的 details.json 与 results.csv。", ""]
    return "\n".join(lines)


def main():
    cli = argparse.ArgumentParser(description="检查中文解析样本，或显式开启真实模型评测")
    cli.add_argument("--live", action="store_true", help="调用真实模型，产生 API 用量费用")
    cli.add_argument("--limit", type=int, default=3, help="最多评测多少条，默认3条")
    args = cli.parse_args()
    dataset = load_dataset()
    print(f"测试集检查通过：{len(dataset['cases'])} 条，版本 {dataset['version']}。")
    for category, label in CATEGORIES.items():
        print(f"{label}：{sum(case['category'] == category for case in dataset['cases'])} 条")
    if not args.live:
        print("当前仅检查样本，未调用模型，没有准确率结果。")
        print("试测前3条：.\\.venv\\Scripts\\python.exe evaluate_parser.py --live --limit 3")
        return
    if not 1 <= args.limit <= len(dataset["cases"]):
        raise ValueError("limit 必须介于 1 和测试集样本总数之间。")
    print(f"即将最多调用 {args.limit} 次模型，按用量计费；每条不自动重试。", flush=True)
    now = datetime.now(timezone(timedelta(hours=8)))
    output = ROOT / "parser_eval_results" / now.strftime("%Y%m%d_%H%M%S_%f")
    output.mkdir(parents=True)
    metadata = {
        "created_at": now.isoformat(), "mode": "live", "dataset_version": dataset["version"], "selected": args.limit,
        "model_requested": MODEL, "python": platform.python_version(), "openai_sdk": version("openai"),
        "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in ("parse_request.py", "evaluate_parser.py", "eval_data/parser_cases.json")},
    }

    def save(rows, details):
        summary = summarize(rows, args.limit)
        (output / "details.json").write_text(json.dumps({"metadata": metadata, "base_config": dataset["base_config"], "summary": summary, "details": details}, ensure_ascii=False, indent=2), encoding="utf-8")
        with (output / "results.csv").open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        (output / "summary.md").write_text(report_text(summary), encoding="utf-8")

    result = evaluate_cases(dataset, args.limit, on_record=save)
    print("\n" + report_text(result["summary"]))
    print("结果目录：", output.relative_to(ROOT))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n评测已中断，已完成样本的记录已保留。")
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit(str(error))
