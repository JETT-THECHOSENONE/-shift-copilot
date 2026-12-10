# Shift Copilot：智能排班助手
基于自然语言理解和运筹优化的员工排班项目，目前处于开发阶段。
## 项目目标
用户使用中文描述排班要求，系统提取约束、调用优化求解器，
生成排班表并展示结果。
## 第一版场景
- 为 6 名员工安排 7 天的班次。
- 每天设置早班、晚班，每班需要 1 人。
- 每名员工每天最多安排 1 个班次。
- 每名员工每周最多工作 5 天。
- 支持指定员工在指定日期不能上班。
- 在满足以上条件的前提下，尽量均衡工作量。
## 技术栈
- Python
- OR-Tools：建立并求解排班模型
- 大模型 API：将自然语言转换为结构化排班要求
- Streamlit：制作交互界面

## 本地启动

在项目目录安装依赖：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

第一次使用时，先用 `python -m venv .venv` 创建独立环境；将 `.env.example`
复制为 `.env`，在本地填写自己的 DeepSeek API Key。真实密钥不提交到仓库。

启动网页：

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

在浏览器打开终端显示的本地地址。输入需求，点击“解析需求”，核对请假记录和
周班次上限，勾选确认后点击“生成排班”。支持查看班次表、每人班次数和下载 CSV。
只有点击“解析需求”才会调用模型并产生按量费用；生成排班和核对条件使用本地逻辑。

当前自然语言输入支持全天请假和统一的每周班次上限。员工、日期和班次由
`schedule_config.json` 提供。每次输入是一份新需求，不继承上次请假；未提周上限时
沿用默认值。模型输出仍需人工核对，字段合法并不代表语义一定正确。

命令行方式仍然可用：

```powershell
.\.venv\Scripts\python.exe parse_request.py
.\.venv\Scripts\python.exe scheduler.py parsed_config.json
```

不传文件名时，`scheduler.py` 使用默认的 `schedule_config.json`。
公平目标为最小化员工总班次数的最大差距；只有求解状态为 `OPTIMAL` 才表示该目标已证明最优。

## 离线检查

```powershell
.\.venv\Scripts\python.exe test_validator.py
.\.venv\Scripts\python.exe -m unittest -v test_workflow
```

网页测试使用模拟模型回复，不访问模型 API。覆盖核对后求解、输入变更清除旧结果、
解析失败清除旧结果，以及无可行方案等流程。

## 后续计划
- [x] 实现基础排班模型
- [x] 实现排班结果检查
- [x] 接入自然语言需求解析
- [x] 制作交互界面
- [ ] 实现临时请假后的最小改动重排
- [ ] 完成实验与项目演示
