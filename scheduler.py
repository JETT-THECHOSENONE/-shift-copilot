import argparse
import json
from pathlib import Path

from ortools.sat.python import cp_model

from validator import validate_schedule


def validate_config(config):
    """检查求解器能够处理的配置，避免静默忽略未知条件。"""
    fields = {"employees", "days", "shifts", "max_weekly_shifts", "unavailable"}
    if not isinstance(config, dict) or set(config) != fields:
        raise ValueError("排班配置必须包含员工、日期、班次、周上限和请假记录五项。")
    for field, label in [("employees", "员工"), ("days", "日期"), ("shifts", "班次")]:
        values = config[field]
        if not isinstance(values, list) or not values:
            raise ValueError(f"{label}必须是非空列表。")
        if any(not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError(f"{label}必须使用非空文字。")
        if len(values) != len(set(values)):
            raise ValueError(f"{label}列表不能有重复项。")
    limit = config["max_weekly_shifts"]
    if type(limit) is not int or limit < 0:
        raise ValueError("每周班次上限必须是非负整数。")
    if not isinstance(config["unavailable"], list):
        raise ValueError("请假记录必须是列表。")
    for item in config["unavailable"]:
        if not isinstance(item, dict) or set(item) != {"employee", "day"}:
            raise ValueError("每条请假记录必须包含员工和日期。")
        if item["employee"] not in config["employees"] or item["day"] not in config["days"]:
            raise ValueError("请假记录中的员工或日期不存在。")


def solve_schedule(config):
    """求解并检查排班，供命令行和网页共同调用。"""
    validate_config(config)
    employees, days, shifts = config["employees"], config["days"], config["shifts"]
    weekly_limit = config["max_weekly_shifts"]
    unavailable = {(item["employee"], item["day"]) for item in config["unavailable"]}
    # 每人每天至多一班，实际班次数也不会超过排班天数。
    upper = min(weekly_limit, len(days))

    model = cp_model.CpModel()
    x = {}
    for e in range(len(employees)):
        for d in range(len(days)):
            for s in range(len(shifts)):
                x[e, d, s] = model.new_bool_var(f"x_{e}_{d}_{s}")

    # 每个班次恰好一人，每人每天至多一班。
    for d in range(len(days)):
        for s in range(len(shifts)):
            model.add_exactly_one(x[e, d, s] for e in range(len(employees)))
    for e in range(len(employees)):
        for d in range(len(days)):
            model.add_at_most_one(x[e, d, s] for s in range(len(shifts)))

    workloads = []
    for e in range(len(employees)):
        count = model.new_int_var(0, upper, f"count_{e}")
        model.add(count == sum(x[e, d, s] for d in range(len(days)) for s in range(len(shifts))))
        workloads.append(count)

    for name, day in unavailable:
        e, d = employees.index(name), days.index(day)
        for s in range(len(shifts)):
            model.add(x[e, d, s] == 0)

    most = model.new_int_var(0, upper, "most")
    least = model.new_int_var(0, upper, "least")
    model.add_max_equality(most, workloads)
    model.add_min_equality(least, workloads)
    model.minimize(most - least)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 10
    status = solver.solve(model)
    if status == cp_model.INFEASIBLE:
        raise ValueError("这些条件无法同时满足，没有可行排班。请调整请假或班次上限。")
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(f"本次未获得可用排班方案，求解状态：{solver.status_name(status)}")

    assignments = [
        (name, day, shift)
        for e, name in enumerate(employees)
        for d, day in enumerate(days)
        for s, shift in enumerate(shifts)
        if solver.value(x[e, d, s])
    ]
    errors = validate_schedule(assignments, employees, days, shifts, weekly_limit, unavailable)
    if errors:
        raise RuntimeError("排班结果检查未通过：" + "；".join(errors))
    return {
        "status": solver.status_name(status),
        "assignments": assignments,
        "workloads": {name: solver.value(workloads[e]) for e, name in enumerate(employees)},
        "spread": solver.value(most) - solver.value(least),
    }


def main():
    parser = argparse.ArgumentParser(description="根据配置文件生成员工排班")
    parser.add_argument("config", nargs="?", default="schedule_config.json", help="配置文件路径")
    args = parser.parse_args()
    config_path = Path(__file__).resolve().parent / args.config
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    result = solve_schedule(config)
    print("读取配置：", config_path.name)
    print("每人每周最多：", config["max_weekly_shifts"], "班")
    print("求解状态：", result["status"])
    lookup = {(day, shift): name for name, day, shift in result["assignments"]}
    print("\n日期 | " + " | ".join(config["shifts"]))
    for day in config["days"]:
        print(day + " | " + " | ".join(lookup[day, shift] for shift in config["shifts"]))
    print("\n每人周班次数：")
    for name, count in result["workloads"].items():
        print(f"{name}：{count} 班")
    print("最多与最少相差：", result["spread"], "班")
    print("\n排班结果检查：")
    print("通过：每班人数、每天班次、每周上限和请假要求均满足。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError) as error:
        raise SystemExit(str(error))
