"""Agent 运行器：整体在 OpenSandbox 沙箱容器内执行（Agent-in-Sandbox 模式）。

由 web_app.py 在「Agent 进沙箱」模式下上传到沙箱并运行：
- 模型配置来自创建沙箱时注入的环境变量（MODEL_PROVIDER / MODEL_NAME /
  MODEL_API_KEY / MODEL_BASE_URL）
- Agent 的推理循环、LLM 调用与工具执行全部发生在沙箱容器内
- 工具通过 LocalShellBackend 直接操作容器自身的文件系统与 shell，
  不再经过 OpenSandbox 服务端转发
- 事件以单行 JSON（NDJSON）打印到 stdout，由外部进程逐行读取转发
"""

import json
import os
import sys

from deepagents import create_deep_agent
from deepagents.backends.local_shell import LocalShellBackend
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessageChunk
from langchain_openai import ChatOpenAI


def emit(event: dict) -> None:
    print(json.dumps(event, ensure_ascii=False), flush=True)


def build_model():
    provider = os.getenv("MODEL_PROVIDER", "openai")
    name = os.getenv("MODEL_NAME", "")
    key = os.getenv("MODEL_API_KEY", "")
    if not name or not key:
        raise RuntimeError("沙箱内缺少 MODEL_NAME / MODEL_API_KEY 环境变量")
    options = {"model": name, "api_key": key, "timeout": 90, "max_retries": 1}
    if os.getenv("MODEL_BASE_URL"):
        options["base_url"] = os.getenv("MODEL_BASE_URL")
    if provider == "openai":
        return ChatOpenAI(**options, use_responses_api=False)
    return ChatAnthropic(**options, max_tokens=4096)


def main() -> int:
    try:
        model = build_model()
        with open("/tmp/messages.json", encoding="utf-8") as f:
            messages = json.load(f)
    except Exception as exc:
        emit({"type": "error", "text": f"沙箱内 Agent 初始化失败：{exc}"})
        return 1

    backend = LocalShellBackend(root_dir="/tmp", virtual_mode=False)
    agent = create_deep_agent(
        model=model,
        tools=[],
        backend=backend,
        system_prompt=(
            "你是沙箱演示助手。你本身运行在 Docker 沙箱容器里，"
            "直接使用工具在容器内写文件并运行代码，展示真实结果。用中文回答。"
        ),
    )
    try:
        for stream_mode, chunk in agent.stream(
            {"messages": messages},
            config={"recursion_limit": 30},
            stream_mode=["updates", "messages"],
        ):
            if stream_mode == "messages":
                # 只把 AIMessageChunk 的文本增量发出去；ToolMessage 的完整
                # 输出走 output 事件，避免重复。
                message, _meta = chunk
                if not isinstance(message, AIMessageChunk):
                    continue
                content = message.content
                if isinstance(content, list):
                    content = "".join(b.get("text", "") for b in content if isinstance(b, dict))
                if content:
                    emit({"type": "delta", "text": content})
                continue
            update = chunk
            for value in update.values():
                if not isinstance(value, dict):
                    continue
                for message in value.get("messages", []):
                    for call in getattr(message, "tool_calls", []):
                        emit({"type": "tool", "text": f"{call['name']} {json.dumps(call['args'], ensure_ascii=False)}"})
                    if getattr(message, "type", "") == "tool":
                        emit({"type": "output", "text": str(message.content)[:16000]})
                    elif getattr(message, "type", "") == "ai" and message.content:
                        content = message.content
                        if isinstance(content, list):
                            content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
                        emit({"type": "answer", "text": content})
    except Exception as exc:
        emit({"type": "error", "text": f"沙箱内 Agent 运行失败：{exc}"})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
