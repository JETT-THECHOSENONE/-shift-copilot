import copy
import csv
import io
import json
from pathlib import Path

import streamlit as st
from openai import APIConnectionError, APIStatusError

from parse_request import parse_requirements
from scheduler import solve_schedule, validate_config


def reset_reschedule():
    st.session_state.pop("rescheduled", None)


def reset_review():
    st.session_state.pop("parsed", None)
    st.session_state.pop("result", None)
    st.session_state["confirmed"] = False
    reset_reschedule()


def schedule_rows(config, result):
    lookup = {(day, shift): name for name, day, shift in result["assignments"]}
    return [
        {"日期": day, **{shift: lookup[day, shift] for shift in config["shifts"]}}
        for day in config["days"]
    ]


def schedule_csv(rows, shifts):
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["日期", *shifts])
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8-sig")


st.set_page_config(page_title="Shift Copilot · 智能排班助手", page_icon="📅", layout="wide")
st.title("Shift Copilot")
st.caption("用中文提出要求，核对条件后生成一周排班。")

try:
    base = json.loads(Path(__file__).with_name("schedule_config.json").read_text(encoding="utf-8-sig"))
    validate_config(base)
except (OSError, ValueError) as error:
    st.error(f"默认排班条件无法加载：{error}")
    st.stop()

signature = json.dumps(base, ensure_ascii=False, sort_keys=True)
if st.session_state.get("base_signature") != signature:
    reset_review()
    st.session_state["base_signature"] = signature

columns = st.columns(3)
columns[0].metric("员工", len(base["employees"]))
columns[1].metric("排班天数", len(base["days"]))
columns[2].metric("每日班次", len(base["shifts"]))
with st.expander("查看当前员工与班次"):
    st.write("员工：" + "、".join(base["employees"]))
    st.write("日期：" + "、".join(base["days"]))
    st.write("班次：" + "、".join(base["shifts"]))

st.subheader("输入排班要求")
st.caption("支持全天请假、统一的每周班次上限。每班安排 1 人，每人每天最多 1 班，并尽量均衡总班次数。")
request = st.text_area(
    "请描述你的要求",
    value="小王周三请假，小李周一请假，每人每周最多上4个班。",
    height=110,
    key="request_text",
    on_change=reset_review,
)
st.caption("点击“解析需求”会调用模型并按用量计费。每次是一份新需求，未提请假则视为无请假；未提周上限则沿用默认值。")
if st.button("解析需求", type="primary", key="parse", disabled=not request.strip()):
    reset_review()
    try:
        with st.spinner("正在理解排班要求……"):
            st.session_state["parsed"] = parse_requirements(request, base)
    except APIStatusError as error:
        messages = {401: "密钥认证失败，请检查本地配置。", 402: "API 账户余额不足，请到开放平台查看余额。"}
        st.error(messages.get(error.status_code, f"模型调用失败，状态码：{error.status_code}"))
    except APIConnectionError:
        st.error("模型连接失败或超时，请稍后重试。")
    except ValueError as error:
        st.error(str(error))

config = st.session_state.get("parsed")
if config is None:
    st.info("解析后，这里会展示需要你核对的排班条件。")
    st.stop()

st.divider()
st.subheader("核对排班条件")
st.write(f"每人每周最多 **{config['max_weekly_shifts']}** 个班次。")
if config["unavailable"]:
    st.dataframe(
        [{"员工": item["employee"], "请假日期": item["day"]} for item in config["unavailable"]],
        hide_index=True,
        width="stretch",
    )
else:
    st.write("本次没有请假要求。")
confirmed = st.checkbox("我已核对以上条件，确认与需求一致", key="confirmed")
if not confirmed:
    st.session_state.pop("result", None)
    reset_reschedule()
if st.button("生成排班", type="primary", key="solve", disabled=not confirmed):
    st.session_state.pop("result", None)
    reset_reschedule()
    try:
        with st.spinner("正在安排班次并检查结果……"):
            st.session_state["result"] = solve_schedule(config)
    except (ValueError, RuntimeError) as error:
        st.error(str(error))

result = st.session_state.get("result")
if result is not None:
    st.divider()
    st.subheader("排班结果")
    st.success("排班已生成，每班人数、每天班次、每周上限和请假要求检查均通过。")
    columns = st.columns(3)
    columns[0].metric("已安排班次", len(result["assignments"]))
    columns[1].metric("最多与最少相差", f"{result['spread']} 班")
    columns[2].metric("方案状态", "已证明最优" if result["status"] == "OPTIMAL" else "可行方案")
    st.caption("这里的均衡目标，是缩小每人总班次数的最大差距。")

    rows = schedule_rows(config, result)
    st.dataframe(rows, hide_index=True, width="stretch")
    st.download_button(
        "下载排班表（CSV）",
        data=schedule_csv(rows, config["shifts"]),
        file_name="schedule.csv",
        mime="text/csv",
    )
    st.write("每人班次数")
    st.dataframe(
        [{"员工": name, "班次数": count} for name, count in result["workloads"].items()],
        hide_index=True,
        width="stretch",
    )

    st.divider()
    st.subheader("临时请假重排")
    st.caption("以本页上方的原排班为基准，保留原有条件，每次只新增当前选择的这一条全天请假。")
    st.caption("优先减少换人的班次数，再在相同改动数量下均衡工作量。此操作在本地计算。")
    columns = st.columns(2)
    with columns[0]:
        leave_employee = st.selectbox(
            "临时请假员工", config["employees"], key="leave_employee", on_change=reset_reschedule
        )
    with columns[1]:
        leave_day = st.selectbox(
            "请假日期", config["days"], key="leave_day", on_change=reset_reschedule
        )
    if st.button("按此请假重排", key="reschedule", type="primary"):
        reset_reschedule()
        leave = {"employee": leave_employee, "day": leave_day}
        if leave in config["unavailable"]:
            st.info("这条请假已包含在原条件中，无需再次添加。")
        else:
            updated_config = copy.deepcopy(config)
            updated_config["unavailable"].append(leave)
            try:
                with st.spinner("正在尽量保留原安排并检查新排班……"):
                    updated = solve_schedule(updated_config, previous_assignments=result["assignments"])
                st.session_state["rescheduled"] = {"config": updated_config, "result": updated}
            except (ValueError, RuntimeError) as error:
                st.error(str(error))

    preview = st.session_state.get("rescheduled")
    if preview is not None:
        updated_config, updated = preview["config"], preview["result"]
        st.subheader("重排预览")
        st.success(f"已满足{leave_employee}在{leave_day}全天请假的新要求，排班约束检查通过。")
        columns = st.columns(3)
        columns[0].metric("改动班次数", updated["change_count"])
        columns[1].metric("最多与最少相差", f"{updated['spread']} 班")
        columns[2].metric("重排状态", "最优已证明" if updated["status"] == "OPTIMAL" else "可行方案")
        st.caption("这里的最优是先最少改动，再均衡班次数；均衡程度可能与原排班不同。")
        if updated["changes"]:
            st.write("相对原排班的改动明细")
            st.dataframe(
                [{"日期": item["day"], "班次": item["shift"], "原员工": item["before"], "新员工": item["after"]} for item in updated["changes"]],
                hide_index=True,
                width="stretch",
            )
        else:
            st.info("该员工当天原本没有班次，无需修改原排班。")
        updated_rows = schedule_rows(updated_config, updated)
        st.write("新排班表")
        st.dataframe(updated_rows, hide_index=True, width="stretch")
        st.download_button(
            "下载重排表（CSV）",
            data=schedule_csv(updated_rows, updated_config["shifts"]),
            file_name="rescheduled_schedule.csv",
            mime="text/csv",
        )
