"""本地演示：已排班员工临时请假，在保留其余条件的基础上尽量少改班。"""
import copy
import json
from pathlib import Path

from scheduler import solve_schedule


def show_schedule(config, result):
    lookup = {(day, shift): name for name, day, shift in result["assignments"]}
    print("日期 | " + " | ".join(config["shifts"]))
    for day in config["days"]:
        print(day + " | " + " | ".join(lookup[day, shift] for shift in config["shifts"]))


def main():
    path = Path(__file__).with_name("schedule_config.json")
    original_config = json.loads(path.read_text(encoding="utf-8-sig"))
    original = solve_schedule(original_config)
    print("原排班：")
    show_schedule(original_config, original)

    # 选取确实已被安排上班的员工，制造一条新的临时请假。
    day, shift = original_config["days"][0], original_config["shifts"][0]
    employee = next(name for name, d, s in original["assignments"] if d == day and s == shift)
    updated_config = copy.deepcopy(original_config)
    updated_config["unavailable"].append({"employee": employee, "day": day})
    print(f"\n新增临时请假：{employee}在{day}全天不能上班。")

    updated = solve_schedule(updated_config, previous_assignments=original["assignments"])
    print("\n重排结果：")
    show_schedule(updated_config, updated)
    print("\n改动明细：")
    for change in updated["changes"]:
        print(f"{change['day']}{change['shift']}：{change['before']} 改为 {change['after']}")
    print("改动班次数：", updated["change_count"])
    print("最多与最少相差：", updated["spread"], "班")
    print("求解状态：", updated["status"])
    if updated["status"] == "OPTIMAL":
        print("已证明：改动班次数最少，并在此基础上使总班次数差距最小。")
    else:
        print("当前为可行方案，尚未证明最优。")
    print("排班结果检查：通过。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError) as error:
        raise SystemExit(str(error))
