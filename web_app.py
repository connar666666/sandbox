import json
import os
import queue
import threading
from datetime import timedelta
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

from proxy_compat import sanitize_proxy_env

sanitize_proxy_env()
load_dotenv()

from deepagents import create_deep_agent
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessageChunk
from langchain_openai import ChatOpenAI
from langchain_opensandbox import OpenSandboxBackend
from opensandbox import SandboxSync
from opensandbox.config.connection_sync import ConnectionConfigSync
from opensandbox.models.execd import RunCommandOpts
from opensandbox.models.execd_sync import ExecutionHandlersSync
from opensandbox.models.filesystem import WriteEntry
from pydantic import BaseModel, Field, model_validator

app = FastAPI()
INDEX = Path(__file__).parent / "static" / "index.html"


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)


class RunRequest(BaseModel):
    mode: Literal["chat", "example", "testfix"] = "chat"
    # tools：Agent 在服务进程内，仅命令进沙箱（默认）
    # agent：Agent 进程整体放进沙箱容器运行
    exec_mode: Literal["tools", "agent"] = "tools"
    messages: list[Message] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def require_user_message(self):
        if self.mode == "chat" and (not self.messages or self.messages[-1].role != "user"):
            raise ValueError("请提供用户消息")
        return self


def model_config():
    provider = os.getenv("MODEL_PROVIDER", "anthropic")
    prefix = "OPENAI" if provider == "openai" else "ANTHROPIC"
    return provider, os.getenv("MODEL_NAME", "claude-sonnet-4-6"), os.getenv(
        "MODEL_API_KEY", os.getenv(f"{prefix}_API_KEY", "")
    ), os.getenv("MODEL_BASE_URL", os.getenv(f"{prefix}_BASE_URL", ""))


@app.get("/")
def index():
    return FileResponse(INDEX)


@app.get("/health")
def health():
    provider, name, key, _ = model_config()
    return {"status": "ok", "provider": provider, "model": name, "model_configured": bool(key)}


def create_sandbox(image: str, env: dict | None = None) -> SandboxSync:
    return SandboxSync.create(
        image,
        connection_config=ConnectionConfigSync(
            domain=os.getenv("SANDBOX_DOMAIN", "127.0.0.1:8080"),
            protocol="http",
            api_key=os.getenv("SANDBOX_API_KEY"),
            use_server_proxy=True,
        ),
        timeout=timedelta(minutes=10),
        ready_timeout=timedelta(seconds=180),
        env=env,
    )


def run_agent_inside_sandbox(sandbox: SandboxSync, request: "RunRequest"):
    """「Agent 进沙箱」模式：Agent 进程整体在沙箱容器内运行。

    沙箱使用内置完整依赖栈的镜像，runner 脚本在容器内构建 deepagents
    Agent 并以 LocalShellBackend 直接操作容器自身；事件经 runner 的
    stdout（NDJSON 单行 JSON）流出，由这里转发为 SSE。
    """
    runner = (Path(__file__).parent / "agent_runner.py").read_text(encoding="utf-8")
    sandbox.files.write_files(
        [
            WriteEntry(path="/tmp/agent_runner.py", data=runner, mode=644),
            WriteEntry(
                path="/tmp/messages.json",
                data=json.dumps([message.model_dump() for message in request.messages]),
                mode=644,
            ),
        ]
    )
    yield {"type": "tool", "text": "write_file /tmp/agent_runner.py（Agent 程序写入沙箱）"}

    events: queue.Queue = queue.Queue()

    def on_stdout(message) -> None:
        for line in (getattr(message, "text", "") or "").splitlines():
            if line.strip():
                events.put(line)

    def run_agent() -> None:
        try:
            execution = sandbox.commands.run(
                "python /tmp/agent_runner.py",
                opts=RunCommandOpts(timeout=timedelta(seconds=240)),
                handlers=ExecutionHandlersSync(on_stdout=on_stdout),
            )
            events.put(("__done__", execution.exit_code))
        except Exception as exc:
            events.put(("__fail__", str(exc)))

    threading.Thread(target=run_agent, daemon=True).start()
    while True:
        item = events.get()
        if isinstance(item, tuple):
            kind, value = item
            if kind == "__done__":
                if value != 0:
                    yield {"type": "error", "text": f"沙箱内 Agent 进程异常退出（退出码 {value}）"}
                break
            yield {"type": "error", "text": value}
            break
        line = item
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            if line.strip():
                yield {"type": "output", "text": line}
            continue
        if isinstance(event, dict) and event.get("type"):
            yield event
        elif line.strip():
            yield {"type": "output", "text": line}


def run_testfix_example(sandbox, request):
    """原创示例：在沙箱里构造一个失败的测试，观察真实失败、修复、复测通过。

    对应笔试文档中「修好一个仓库的失败测试」的任务闭环：写入 → 执行 →
    观察失败 → 修复 → 复测。全程由程序断言各阶段结果，不依赖模型，
    可重复演示。
    """
    buggy = (
        "class Calculator:\n"
        "    def add(self, a, b):\n"
        "        return a + b\n"
        "\n"
        "    def average(self, numbers):\n"
        "        # bug: 分母多加了 1\n"
        "        return sum(numbers) / (len(numbers) + 1)\n"
    )
    fixed = buggy.replace(
        "        # bug: 分母多加了 1\n"
        "        return sum(numbers) / (len(numbers) + 1)\n",
        "        return sum(numbers) / len(numbers)\n",
    )
    test = (
        "import unittest\n"
        "from calc import Calculator\n"
        "\n"
        "\n"
        "class TestCalculator(unittest.TestCase):\n"
        "    def test_add(self):\n"
        "        self.assertEqual(Calculator().add(2, 3), 5)\n"
        "\n"
        "    def test_average(self):\n"
        "        self.assertEqual(Calculator().average([2, 4, 6]), 4)\n"
        "\n"
        "\n"
        "if __name__ == \"__main__\":\n"
        "    unittest.main(verbosity=2)\n"
    )
    backend = OpenSandboxBackend(sandbox=sandbox, timeout=60)

    sandbox.files.write_files(
        [
            WriteEntry(path="/tmp/calc.py", data=buggy, mode=644),
            WriteEntry(path="/tmp/test_calc.py", data=test, mode=644),
        ]
    )
    yield {"type": "tool", "text": "write_file /tmp/calc.py（average 分母带 bug）"}
    yield {"type": "tool", "text": "write_file /tmp/test_calc.py"}
    yield {"type": "tool", "text": "execute python -m unittest test_calc -v"}
    first = backend.execute("cd /tmp && python -m unittest test_calc -v")
    yield {"type": "output", "text": first.output}
    if first.exit_code == 0 or "FAILED" not in first.output:
        raise RuntimeError("预期 test_average 失败，但首次运行未出现失败输出，示例数据有误")

    sandbox.files.write_files([WriteEntry(path="/tmp/calc.py", data=fixed, mode=644)])
    yield {"type": "tool", "text": "write_file /tmp/calc.py（修复：分母改为 len(numbers)）"}
    yield {"type": "tool", "text": "execute python -m unittest test_calc -v"}
    second = backend.execute("cd /tmp && python -m unittest test_calc -v")
    yield {"type": "output", "text": second.output}
    if second.exit_code != 0 or "OK" not in second.output:
        raise RuntimeError("修复后测试仍未通过：\n" + second.output)
    yield {
        "type": "answer",
        "text": "原创示例完成：构造失败的测试 → 观察真实失败输出 → 修复 → 复测通过（2 tests OK）。",
    }


def run_events(request):
    sandbox = None
    failed = False
    try:
        agent_mode = request.mode == "chat" and request.exec_mode == "agent"
        if agent_mode:
            # Agent 进沙箱：镜像需要预装 deepagents 依赖栈（复用 compose 构建的 web 镜像）
            image = os.getenv("AGENT_SANDBOX_IMAGE", "sandbox-web:latest")
            provider, name, key, url = model_config()
            env = {
                "MODEL_PROVIDER": provider,
                "MODEL_NAME": name,
                "MODEL_API_KEY": key,
                "MODEL_BASE_URL": url,
            }
            sandbox = create_sandbox(image, env)
        else:
            image = os.getenv("SANDBOX_IMAGE", "python:3.12-alpine")
            sandbox = create_sandbox(image)
        yield {
            "type": "sandbox",
            "sandbox_id": sandbox.id,
            "exec_mode": "agent" if agent_mode else "tools",
            "image": image,
            "ttl_minutes": 10,
        }
        if request.mode == "example":
            backend = OpenSandboxBackend(sandbox=sandbox, timeout=60)
            code = "a,b=0,1\nvalues=[]\nfor _ in range(10):\n values.append(a)\n a,b=b,a+b\nprint(*values)\n"
            sandbox.files.write_files([WriteEntry(path="/tmp/fib.py", data=code, mode=644)])
            yield {"type": "tool", "text": "write_file /tmp/fib.py"}
            yield {"type": "tool", "text": "execute python /tmp/fib.py"}
            result = backend.execute("python /tmp/fib.py")
            output = " ".join(result.output.split())
            if result.exit_code != 0 or output != "0 1 1 2 3 5 8 13 21 34":
                raise RuntimeError("沙箱输出校验失败")
            yield {"type": "output", "text": output}
            yield {"type": "answer", "text": "斐波那契脚本已在 Docker 沙箱中执行，输出校验通过。"}
        elif request.mode == "testfix":
            for event in run_testfix_example(sandbox, request):
                yield event
        elif agent_mode:
            for event in run_agent_inside_sandbox(sandbox, request):
                yield event
        else:
            provider, name, key, url = model_config()
            options = {"model": name, "api_key": key, "timeout": 90, "max_retries": 1}
            if url:
                options["base_url"] = url
            model = ChatOpenAI(**options, use_responses_api=False) if provider == "openai" else ChatAnthropic(**options, max_tokens=4096)
            agent = create_deep_agent(
                model=model, tools=[], backend=OpenSandboxBackend(sandbox=sandbox, timeout=60),
                system_prompt="你是沙箱演示助手。使用沙箱工具写文件并运行代码，展示真实结果。用中文回答。每轮使用全新沙箱，前轮文件已清理，需要时重建。",
            )
            for stream_mode, chunk in agent.stream(
                {"messages": [message.model_dump() for message in request.messages]},
                config={"recursion_limit": 30}, stream_mode=["updates", "messages"],
            ):
                if stream_mode == "messages":
                    # messages 模式同时包含 AIMessageChunk（token 增量）与 ToolMessage
                    # （完整工具输出），只把前者的文本增量推给前端。
                    message, _meta = chunk
                    if not isinstance(message, AIMessageChunk):
                        continue
                    content = message.content
                    if isinstance(content, list):
                        content = "".join(block.get("text", "") for block in content if isinstance(block, dict))
                    if content:
                        yield {"type": "delta", "text": content}
                    continue
                update = chunk
                for value in update.values():
                    if not isinstance(value, dict):
                        continue
                    for message in value.get("messages", []):
                        for call in getattr(message, "tool_calls", []):
                            yield {"type": "tool", "text": f"{call['name']} {json.dumps(call['args'], ensure_ascii=False)}"}
                        if getattr(message, "type", "") == "tool":
                            yield {"type": "output", "text": str(message.content)[:16000]}
                        elif getattr(message, "type", "") == "ai" and message.content:
                            content = message.content
                            if isinstance(content, list):
                                content = "\n".join(block.get("text", "") for block in content if isinstance(block, dict))
                            yield {"type": "answer", "text": content}
    except Exception as exc:
        failed = True
        _, _, key, _ = model_config()
        detail = str(exc)
        if key:
            detail = detail.replace(key, "[redacted]")
        yield {"type": "error", "text": detail}
    finally:
        if sandbox:
            try:
                sandbox.destroy()
                yield {
                    "type": "cleanup",
                    "sandbox_id": sandbox.id,
                    "reason": "error" if failed else "done",
                    "text": "沙箱销毁请求成功",
                }
            except Exception:
                yield {"type": "error", "text": "沙箱清理失败，将在十分钟 TTL 到期后回收"}
            finally:
                sandbox.close()


@app.post("/api/run")
def run(request: RunRequest):
    provider, _, key, _ = model_config()
    if request.mode == "chat" and (provider not in {"openai", "anthropic"} or not key):
        raise HTTPException(400, "请在 .env 中配置 MODEL_PROVIDER、MODEL_NAME 和 MODEL_API_KEY")

    def stream():
        for event in run_events(request):
            yield f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
