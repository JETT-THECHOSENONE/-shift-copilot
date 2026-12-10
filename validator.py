from collections import Counter


def validate_schedule(assignments, employees, days, shifts, max_weekly_shifts, unavailable):
    """检查排班记录，返回问题列表；空列表表示通过。"""
    errors = []
    coverage = Counter()
    daily_counts = Counter()
    weekly_counts = Counter()

    for name, day, shift in assignments:
        if name not in employees or day not in days or shift not in shifts:
            errors.append(f"出现未知员工、日期或班次：{(name, day, shift)}")
            continue

        coverage[day, shift] += 1
        daily_counts[name, day] += 1
        weekly_counts[name] += 1

        if (name, day) in unavailable:
            errors.append(f"请假冲突：{name}在{day}被安排了{shift}")

    for day in days:
        for shift in shifts:
            count = coverage[day, shift]
            if count != 1:
                errors.append(f"人数错误：{day}{shift}应为1人，实际为{count}人")

    for name in employees:
        for day in days:
            if daily_counts[name, day] > 1:
                errors.append(f"重复排班：{name}在{day}超过1个班次")
        if weekly_counts[name] > max_weekly_shifts:
            errors.append(f"超出周上限：{name}共{weekly_counts[name]}班")

    return errors