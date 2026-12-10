from validator import validate_schedule

employees = ["小王", "小李", "小张"]
days = ["周一", "周二"]
shifts = ["早班", "晚班"]
unavailable = {("小王", "周二")}

# 一份符合要求的小型排班，方便逐条修改和检查。
valid = [
    ("小王", "周一", "早班"),
    ("小李", "周一", "晚班"),
    ("小张", "周二", "早班"),
    ("小李", "周二", "晚班"),
]


def check(records, limit=2):
    return validate_schedule(records, employees, days, shifts, limit, unavailable)


assert check(valid) == [], "正确的排班被误判了"
print("通过：正确排班没有被误判")

leave_conflict = valid.copy()
leave_conflict[2] = ("小王", "周二", "早班")

daily_conflict = valid.copy()
daily_conflict[1] = ("小王", "周一", "晚班")

unknown_employee = valid.copy()
unknown_employee[0] = ("陌生人", "周一", "早班")

cases = [
    ("漏排", valid[:-1], 2, "人数错误"),
    ("同一班安排多人", valid + [valid[0]], 2, "人数错误"),
    ("同一天上两个班", daily_conflict, 2, "重复排班"),
    ("请假当天仍被排班", leave_conflict, 2, "请假冲突"),
    ("超过周班次上限", valid, 1, "超出周上限"),
    ("出现未知员工", unknown_employee, 2, "未知员工"),
]

for label, records, limit, expected in cases:
    errors = check(records, limit)
    assert any(expected in error for error in errors), f"未能识别：{label}"
    print(f"通过：成功识别{label}")

print("\n全部 7 项测试通过。")