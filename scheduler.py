from ortools.sat.python import cp_model

# 1. 基础数据：日期从 0 开始编号，所以周三对应 2。
employees = ["小王", "小李", "小张", "小刘", "小陈", "小赵"]
days = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
shifts = ["早班", "晚班"]
max_weekly_shifts = 5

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

# 5. 统计每人的周班次数，并限制每周最多上 5 个班次。
workloads = []
for e in range(len(employees)):
    count = model.new_int_var(0, max_weekly_shifts, f"count_{e}")
    model.add(count == sum(x[e, d, s] for d in range(len(days)) for s in range(len(shifts))))
    workloads.append(count)

# 6. 小王（编号 0）周三（编号 2）请假，两个班次都不能安排。
for s in range(len(shifts)):
    model.add(x[0, 2, s] == 0)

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
print("\n日期 | 早班 | 晚班")
for d in range(len(days)):
    assigned = []
    for s in range(len(shifts)):
        name = next(employees[e] for e in range(len(employees)) if solver.value(x[e, d, s]))
        assigned.append(name)
    print(f"{days[d]} | {assigned[0]} | {assigned[1]}")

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
    unavailable={("小王", "周三")},
)

print("\n排班结果检查：")
if errors:
    for error in errors:
        print("发现问题：", error)
    raise SystemExit("检查未通过，请检查以上问题。")

print("通过：每班人数、每天班次、每周上限和请假要求均满足。")