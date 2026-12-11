"""固定一份原排班，比较单人临时请假后的两种重排策略；不调用模型 API。"""
import argparse
import copy
import csv
from datetime import datetime, timedelta, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import random
import statistics
import time

from scheduler import solve_schedule, validate_config
from validator import validate_schedule

ROOT = Path(__file__).resolve().parent
METHODS = {"direct": "直接重排（仅优化均衡）", "minimal": "最小改动重排"}
SUCCESS = {"OPTIMAL", "FEASIBLE"}


def measure_result(config, previous, result):
    """从实际排班记录独立计算指标。"""
    errors = validate_schedule(
        result["assignments"], config["employees"], config["days"], config["shifts"],
        config["max_weekly_shifts"], {(item["employee"], item["day"]) for item in config["unavailable"]},
    )
    if errors:
        raise RuntimeError("实验结果未通过独立校验：" + "；".join(errors))
    old = {(day, shift): name for name, day, shift in previous}
    new = {(day, shift): name for name, day, shift in result["assignments"]}
    if old.keys() != new.keys():
        raise RuntimeError("实验中原排班和新排班的日期、班次不一致。")
    changed = sum(old[cell] != new[cell] for cell in old)
    counts = [sum(name == employee for name, day, shift in result["assignments"]) for employee in config["employees"]]
    return changed, max(counts) - min(counts)


def summarize(rows, methods=None):
    methods = METHODS if methods is None else methods
    paired = {
        row["case_id"] for row in rows
        if all(any(other["case_id"] == row["case_id"] and other["method"] == method and other["status"] in SUCCESS for other in rows) for method in methods)
    }
    summary = {"paired_cases": len(paired), "methods": {}}
    for method in methods:
        attempts = [row for row in rows if row["method"] == method]
        valid = [row for row in attempts if row["case_id"] in paired and row["status"] in SUCCESS]
        summary["methods"][method] = {
            "attempted": len(attempts),
            "successful": sum(row["status"] in SUCCESS for row in attempts),
            "optimal": sum(row["status"] == "OPTIMAL" for row in attempts),
            "mean_changed_shifts": statistics.mean(row["changed_shifts"] for row in valid) if valid else None,
            "mean_workload_spread": statistics.mean(row["workload_spread"] for row in valid) if valid else None,
            "mean_elapsed_ms": statistics.mean(row["elapsed_ms"] for row in valid) if valid else None,
        }
    return summary


def run_experiment(config, cases=10, seed=20261210):
    validate_config(config)
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("随机种子必须是 0 到 2147483647 之间的整数。")
    if type(cases) is not int or not 1 <= cases <= len(config["days"]) * len(config["shifts"]):
        raise ValueError("场景数应介于 1 和原排班的总班次数之间。")
    original = solve_schedule(config, random_seed=seed)
    candidates = sorted(original["assignments"], key=lambda item: (config["days"].index(item[1]), config["shifts"].index(item[2])))
    selected = random.Random(seed).sample(candidates, cases)
    rows, details = [], []

    for index, (employee, day, shift) in enumerate(selected, start=1):
        updated = copy.deepcopy(config)
        updated["unavailable"].append({"employee": employee, "day": day})
        scenario = {"case_id": index, "new_leave": {"employee": employee, "day": day}, "config": updated, "runs": {}}
        # 交替运行顺序，减少固定先后顺序对计时的影响。
        order = list(METHODS) if index % 2 else list(reversed(METHODS))
        scenario["run_order"] = order
        for method in order:
            row = {"case_id": index, "employee": employee, "day": day, "method": method,
                   "status": "FAILED", "changed_shifts": None, "workload_spread": None, "elapsed_ms": None, "error": ""}
            started = time.perf_counter()
            try:
                result = solve_schedule(updated, previous_assignments=original["assignments"] if method == "minimal" else None, random_seed=seed)
            except (ValueError, RuntimeError) as error:
                row["elapsed_ms"] = (time.perf_counter() - started) * 1000
                row["error"] = str(error)
                scenario["runs"][method] = {"error": str(error)}
            else:
                row["elapsed_ms"] = (time.perf_counter() - started) * 1000
                changed, spread = measure_result(updated, original["assignments"], result)
                if method == "minimal" and result["change_count"] != changed:
                    raise RuntimeError("重排报告的改动数与独立统计不一致。")
                if spread != result["spread"]:
                    raise RuntimeError("班次数差距与独立统计不一致。")
                row.update(status=result["status"], changed_shifts=changed, workload_spread=spread)
                scenario["runs"][method] = result
            rows.append(row)
        details.append(scenario)
        print(f"已完成场景 {index}/{cases}：{employee}在{day}临时请假", flush=True)
    return {"base_config": config, "original": original, "cases": details, "rows": rows, "summary": summarize(rows)}


def format_report(data, metadata):
    summary = data["summary"]
    lines = ["# 单人临时请假重排对比", "", f"固定同一份原排班，选取 {metadata['cases']} 个不同的单人全天请假场景。",
             f"两种方法都成功的配对场景：{summary['paired_cases']}。下列均值只使用这些配对场景。", "",
             "| 方法 | 成功/尝试 | OPTIMAL 数 | 平均改动班次数 | 平均班次数差距 | 平均耗时（毫秒） |",
             "| --- | --- | --- | --- | --- | --- |"]
    for method, label in METHODS.items():
        values = summary["methods"][method]
        metrics = ["—" if values[key] is None else f"{values[key]:.3f}" for key in ("mean_changed_shifts", "mean_workload_spread", "mean_elapsed_ms")]
        lines.append(f"| {label} | {values['successful']}/{values['attempted']} | {values['optimal']} | " + " | ".join(metrics) + " |")
    lines += ["", "实验设置：", "",
              f"- 随机种子：{metadata['seed']}；求解器固定单线程，每次求解时间上限 10 秒。",
              "- 每个场景两种方法使用相同原排班、新条件和求解器种子，运行顺序交替。",
              "- 计时包含建模、求解和求解器函数内部的结果检查；不包含模型 API、文件保存和实验额外校验。",
              "- 完整条件、原排班和各次新排班保存在 details.json；逐次指标及失败记录保存在 results.csv。",
              "", "解释范围：", "",
              "- 直接重排只优化班次数均衡，同等均衡方案之间的选择也会影响改动数；未专门最小化改动。",
              "- 最小改动重排先优化稳定性，再优化均衡；更少改动可能伴随更大的班次数差距。",
              "- 本实验是同一份小型原排班上的合成场景演示，不是独立业务样本或通用性能结论。",
              "- 不评估自然语言解析准确率，不调用模型 API。耗时是当前机器的一次观察，重跑会波动。",
              "- OPTIMAL 仅证明相应方法各自目标最优；失败场景保留记录，未把未求出方案解释为必然无解。", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="本地比较直接重排和最小改动重排")
    parser.add_argument("--cases", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261210)
    parser.add_argument("--config", default="schedule_config.json")
    args = parser.parse_args()
    config = json.loads((ROOT / args.config).read_text(encoding="utf-8-sig"))
    data = run_experiment(config, args.cases, args.seed)
    metadata = {
        "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "cases": args.cases, "seed": args.seed, "workers": 1, "time_limit_seconds": 10,
        "python": platform.python_version(), "platform": platform.platform(), "ortools": version("ortools"),
        "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in ("scheduler.py", "benchmark_reschedule.py")},
    }
    output = ROOT / "benchmark_results"
    output.mkdir(exist_ok=True)
    report = format_report(data, metadata)
    (output / "details.json").write_text(json.dumps({"metadata": metadata, **data}, ensure_ascii=False, indent=2), encoding="utf-8")
    with (output / "results.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(data["rows"][0]))
        writer.writeheader()
        writer.writerows(data["rows"])
    (output / "summary.md").write_text(report, encoding="utf-8")
    print("\n" + report)
    print("结果已保存到 benchmark_results 文件夹。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError) as error:
        raise SystemExit(str(error))
