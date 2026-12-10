import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI, APIStatusError, APIConnectionError

# 从项目目录读取密钥。
env_path = Path(__file__).with_name(".env")
load_dotenv(env_path, encoding="utf-8-sig")

api_key = os.getenv("DEEPSEEK_API_KEY")
if not api_key:
    raise SystemExit("没有读到密钥，请检查 .env 文件是否保存正确。")

client = OpenAI(
    api_key=api_key,
    base_url="https://api.deepseek.com",
    timeout=30.0,
    max_retries=0,
)

print("正在连接 DeepSeek……")

try:
    response = client.chat.completions.create(
        model="deepseek-flash",
        messages=[
            {"role": "user", "content": "请只回复：连接成功"}
        ],
        max_tokens=64,
        extra_body={"thinking": {"type": "disabled"}},
    )
except APIStatusError as error:
    raise SystemExit(f"调用失败，HTTP 状态码：{error.status_code}")
except APIConnectionError:
    raise SystemExit("连接失败或超时，请检查网络后重试。")

content = response.choices[0].message.content
if not content or not content.strip():
    raise SystemExit("收到空回复，请检查模型调用结果。")

print("模型回复：", content)