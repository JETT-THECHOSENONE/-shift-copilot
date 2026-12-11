"""多个原排班上的三策略对比：均衡、均衡后少改、少改后均衡。"""
import argparse
import copy
import csv
from datetime import datetime, timedelta, timezone
import hashlib
from importlib.metadata import version
import json
import math
from pathlib import Path
import platform
import random
import time

from benchmark_reschedule import measure_result, summarize
from scheduler import solve_schedule

ROOT = Path(__file__).resolve().parent
METHODS = {"direct": "直接重排（仅均衡）", "balanced": "均衡优先，再少改动", "minimal": "少改动优先，再均衡"}
SCALES = [("small", 6, 2), ("medium", 10, 3), ("large", 16, 4)]


def make_config(employee_count, shift_count, seed):
    if not 1 <= shift_count <= 4 or employee_count < shift_count:
        raise ValueError("场景需要 1 到 4 个班次，且员工数不能小于班次数。")
    rng = random.Random(seed)
    employees = [f"员工{i + 1:02d}" for i in range(employee_count)]
    days = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    return {
        "employees": employees, "days": days,
        "shifts": ["早班", "晚班"] if shift_count == 2 else ["早班", "午班", "晚班", "夜班"][:shift_count],
        "max_weekly_shifts": min(7, math.ceil(7 * shift_count / employee_count) + 1),
        "unavailable": [{"employee": name, "day": day} for name in employees for day in days if rng.random() < 0.08],
    }


def run_suite(bases_per_scale=3, cases_per_base=3, seed=20261210, time_limit=2, scales=None):
    scales = SCALES if scales is None else scales
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("随机种子必须是 0 到 2147483647 之间的整数。")
    if type(bases_per_scale) is not int or bases_per_scale < 1 or type(cases_per_base) is not int or cases_per_base < 1:
        raise ValueError("原排班数量和每份原排班的场景数必须是正整数。")
    if type(time_limit) not in (int, float) or not math.isfinite(time_limit) or time_limit <= 0:
        raise ValueError("求解时间上限必须是正的有限数值。")
    if any(cases_per_base > 7 * shifts for scale, employees, shifts in scales):
        raise ValueError("临时请假场景数不能超过每份原排班的总班次数。")

    references, cases, rows = [], [], []
    method_names = list(METHODS)
    total = len(scales) * bases_per_scale * cases_per_base
    completed = 0
    for scale_index, (scale, employees, shifts) in enumerate(scales):
        for base_index in range(bases_per_scale):
            basis_id = f"{scale}-b{base_index + 1}"
            basis_seed = (seed + scale_index * 10000 + base_index * 100) % (2**31)
            config = make_config(employees, shifts, basis_seed)
            basis = {"basis_id": basis_id, "scale": scale, "seed": basis_seed, "config": config}
            try:
                original = solve_schedule(config, random_seed=basis_seed, time_limit_seconds=time_limit)
            except (ValueError, RuntimeError) as error:
                basis["error"] = str(error)
                original = None
            else:
                basis["original"] = original
            references.append(basis)
            if original is not None:
                candidates = sorted(original["assignments"], key=lambda item: (config["days"].index(item[1]), config["shifts"].index(item[2])))
                selected = random.Random(basis_seed + 1).sample(candidates, cases_per_base)
            else:
                selected = [None] * cases_per_base

            for case_index, selection in enumerate(selected, start=1):
                case_id = f"{basis_id}-c{case_index}"
                scenario = {"case_id": case_id, "basis_id": basis_id, "runs": {}}
                offset = (case_index - 1) % len(method_names)
                order = method_names[offset:] + method_names[:offset]
                scenario["run_order"] = order
                employee, day = (selection[0], selection[1]) if selection else (None, None)
                if selection:
                    updated = copy.deepcopy(config)
                    updated["unavailable"].append({"employee": employee, "day": day})
                    scenario["new_leave"] = {"employee": employee, "day": day}
                    scenario["config"] = updated
                for method in order:
                    row = {"case_id": case_id, "basis_id": basis_id, "scale": scale, "employee": employee, "day": day,
                           "method": method, "status": "FAILED", "changed_shifts": None, "workload_spread": None, "elapsed_ms": None, "error": ""}
                    if original is None:
                        row.update(status="SKIPPED_REFERENCE", error=basis["error"])
                        rows.append(row)
                        continue
                    started = time.perf_counter()
                    try:
                        result = solve_schedule(
                            updated, previous_assignments=None if method == "direct" else original["assignments"],
                            replan_priority="balance" if method == "balanced" else "changes",
                            random_seed=basis_seed, time_limit_seconds=time_limit,
                        )
                    except (ValueError, RuntimeError) as error:
                        row.update(elapsed_ms=(time.perf_counter() - started) * 1000, error=str(error))
                        scenario["runs"][method] = {"error": str(error)}
                    else:
                        elapsed = (time.perf_counter() - started) * 1000
                        changed, spread = measure_result(updated, original["assignments"], result)
                        if spread != result["spread"] or (method != "direct" and changed != result["change_count"]):
                            raise RuntimeError("排班指标与独立核对结果不一致。")
                        row.update(status=result["status"], changed_shifts=changed, workload_spread=spread, elapsed_ms=elapsed)
                        scenario["runs"][method] = result
                    rows.append(row)
                cases.append(scenario)
                completed += 1
                print(f"已处理场景 {completed}/{total}：{case_id}", flush=True)
    return {"references": references, "cases": cases, "rows": rows, "summary": summarize(rows, METHODS)}


def report_table(summary):
    lines = ["| 方法 | 有方案/计划 | OPTIMAL 数 | 平均改动班次数 | 平均班次数差距 | 平均耗时（毫秒） |",
             "| --- | --- | --- | --- | --- | --- |"]
    for method, label in METHODS.items():
        values = summary["methods"][method]
        metrics = ["—" if values[key] is None else f"{values[key]:.3f}" for key in ("mean_changed_shifts", "mean_workload_spread", "mean_elapsed_ms")]
        lines.append(f"| {label} | {values['successful']}/{values['attempted']} | {values['optimal']} | " + " | ".join(metrics) + " |")
    return "\n".join(lines)


def format_report(data, metadata):
    successful_bases = sum("original" in basis for basis in data["references"])
    lines = ["# 多基础排班的三策略对比", "",
             f"原排班生成成功：{successful_bases}/{len(data['references'])}；计划临时请假场景：{len(data['cases'])}。",
             f"三种方法都获得可用方案的场景：{data['summary']['paired_cases']}。均值只使用三方均成功的场景。", "",
             report_table(data["summary"]), "", "## 分规模结果", ""]
    for scale, employees, shifts in metadata["scales"]:
        subset = [row for row in data["rows"] if row["scale"] == scale]
        summary = summarize(subset, METHODS)
        lines += [f"### {employees} 人、7 天、每天 {shifts} 个班次", "",
                  f"三方均成功场景：{summary['paired_cases']}。", "", report_table(summary), ""]
    lines += ["## 实验设置与解释范围", "",
              f"- 主种子：{metadata['seed']}；每种规模 {metadata['bases_per_scale']} 份原排班，每份抽取 {metadata['cases_per_base']} 个不同的单人全天请假场景。",
              "- 每份原配置按员工和日期组合，以 8% 概率生成已有全天请假；每周上限为平均需求向上取整后加 1，最多 7 班。",
              "- 新增请假选自原排班中确实上班的员工和日期，保留全部已有条件。原配置未求出排班时记录并跳过对应场景，不重新抽样掩盖失败。",
              f"- 各方法使用相同原排班、新条件和种子，固定单线程；每次求解时间上限 {metadata['time_limit_seconds']} 秒，轮换方法运行顺序。",
              "- 直接重排只优化均衡；均衡优先对照先最小化差距，再最小化改动；稳定性优先方法交换这两个目标的顺序。",
              "- 每次新排班均重新检查约束，并从实际记录统计改动数和班次数差距。只有 OPTIMAL 表示相应分层目标已证明最优。",
              "- 计时包括建模、求解和求解器内检查，不含文件保存与实验额外校验。耗时为本机一次测量，会随负载变化。",
              "- 同一原排班下的场景彼此相关，这些场景不是相互独立的业务样本；这仍是小型合成实验，不能推出通用性能优势。",
              "- 不调用模型 API，不评估中文解析准确率。完整条件、排班、状态、失败记录和源码指纹见 details.json 与 results.csv。", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="多基础排班、三策略重排对比")
    parser.add_argument("--bases", type=int, default=3)
    parser.add_argument("--cases", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261210)
    parser.add_argument("--time-limit", type=float, default=2)
    args = parser.parse_args()
    data = run_suite(args.bases, args.cases, args.seed, args.time_limit)
    metadata = {
        "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "seed": args.seed, "bases_per_scale": args.bases, "cases_per_base": args.cases, "scales": SCALES,
        "workers": 1, "time_limit_seconds": args.time_limit, "python": platform.python_version(),
        "platform": platform.platform(), "ortools": version("ortools"),
        "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in ("scheduler.py", "benchmark_reschedule.py", "benchmark_expanded.py")},
    }
    output = ROOT / "benchmark_results" / "expanded"
    output.mkdir(parents=True, exist_ok=True)
    report = format_report(data, metadata)
    (output / "details.json").write_text(json.dumps({"metadata": metadata, **data}, ensure_ascii=False, indent=2), encoding="utf-8")
    with (output / "results.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(data["rows"][0]))
        writer.writeheader()
        writer.writerows(data["rows"])
    (output / "summary.md").write_text(report, encoding="utf-8")
    print("\n" + report)
    print("结果已保存到 benchmark_results/expanded，前一轮结果保留。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError) as error:
        raise SystemExit(str(error))
