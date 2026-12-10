import argparse
import json
from pathlib import Path

from ortools.sat.python import cp_model

# 1. 支持指定配置文件；不指定时使用原来的默认配置。
parser = argparse.ArgumentParser(description="根据配置文件生成员工排班")
parser.add_argument("config", nargs="?", default="schedule_config.json", help="配置文件路径")
args = parser.parse_args()
config_path = Path(__file__).resolve().parent / args.config
with config_path.open(encoding="utf-8-sig") as file:
    config = json.load(file)

employees = config["employees"]
days = config["days"]
shifts = config["shifts"]
max_weekly_shifts = config["max_weekly_shifts"]
unavailable = {
    (item["employee"], item["day"])
    for item in config["unavailable"]
}

for values in (employees, days, shifts):
    if not values or len(values) != len(set(values)):
        raise ValueError("员工、日期和班次列表不能为空，且各自不能有重复项。")

if type(max_weekly_shifts) is not int or max_weekly_shifts < 0:
    raise ValueError("每周班次上限必须是非负整数。")

for name, day in unavailable:
    if name not in employees or day not in days:
        raise ValueError(f"请假记录中的员工或日期不存在：{name}，{day}")

print("读取配置：", config_path.name)
print("每人每周最多：", max_weekly_shifts, "班")

# 2. 建立模型：x[e, d, s] 为 1，表示员工 e 在第 d 天上 s 班。
model = cp_model.CpModel()
x = {}
for e in range(len(employees)):
    for d in range(len(days)):
        for s in range(len(shifts)):
            x[e, d, s] = model.new_bool_var(f"x_{e}_{d}_{s}")

# 3. 每天的每个班次恰好安排 1 人。
for d in range(len(days)):
    for s in range(len(shifts)):
        model.add_exactly_one(x[e, d, s] for e in range(len(employees)))

# 4. 每名员工每天最多上 1 个班次。
for e in range(len(employees)):
    for d in range(len(days)):
        model.add_at_most_one(x[e, d, s] for s in range(len(shifts)))

# 5. 统计每人的周班次数，并按配置限制每周班次上限。
workloads = []
for e in range(len(employees)):
    count = model.new_int_var(0, max_weekly_shifts, f"count_{e}")
    model.add(count == sum(x[e, d, s] for d in range(len(days)) for s in range(len(shifts))))
    workloads.append(count)

# 6. 按配置中的请假记录，禁止安排对应员工当天的所有班次。
for name, day in unavailable:
    e = employees.index(name)
    d = days.index(day)
    for s in range(len(shifts)):
        model.add(x[e, d, s] == 0)

# 7. 公平目标：尽量缩小最多与最少周班次数的差距。
most = model.new_int_var(0, max_weekly_shifts, "most")
least = model.new_int_var(0, max_weekly_shifts, "least")
model.add_max_equality(most, workloads)
model.add_min_equality(least, workloads)
model.minimize(most - least)

# 8. 调用求解器，最多计算 10 秒。
solver = cp_model.CpSolver()
solver.parameters.max_time_in_seconds = 10
status = solver.solve(model)
print("求解状态：", solver.status_name(status))

if status == cp_model.INFEASIBLE:
    raise SystemExit("这些条件无法同时满足，没有可行排班。")
if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
    raise SystemExit("本次没有获得可用方案，请检查求解状态。")

# 9. 输出排班表和每人的周班次数。
print("\n日期 | " + " | ".join(shifts))
for d in range(len(days)):
    assigned = []
    for s in range(len(shifts)):
        name = next(employees[e] for e in range(len(employees)) if solver.value(x[e, d, s]))
        assigned.append(name)
    print(f"{days[d]} | " + " | ".join(assigned))

print("\n每人周班次数：")
for e, name in enumerate(employees):
    print(f"{name}：{solver.value(workloads[e])} 班")

print("最多与最少相差：", solver.value(most) - solver.value(least), "班")
# 10. 将求解结果整理成排班记录，再独立检查。
from validator import validate_schedule

assignments = []
for e, name in enumerate(employees):
    for d, day in enumerate(days):
        for s, shift in enumerate(shifts):
            if solver.value(x[e, d, s]):
                assignments.append((name, day, shift))

errors = validate_schedule(
    assignments=assignments,
    employees=employees,
    days=days,
    shifts=shifts,
    max_weekly_shifts=max_weekly_shifts,
        unavailable=unavailable,
)

print("\n排班结果检查：")
if errors:
    for error in errors:
        print("发现问题：", error)
    raise SystemExit("检查未通过，请检查以上问题。")

print("通过：每班人数、每天班次、每周上限和请假要求均满足。")
