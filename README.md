# Agent 沙箱选型与 OpenSandbox Demo

[笔试答案](方聪%20AI%20平台工程师%20笔试题结果/agent-sandbox-selection.md) 比较 OpenShell 和 OpenSandbox 的选型理由，并说明 OpenCode、Hermes 和 DeepSeek Harness 的实际做法。

[Demo](demo.py) 基于 OpenSandbox 的 Deep Agents 示例。Agent 在本机调用模型，文件和命令工具通过 OpenSandbox 在 Docker 容器里运行。Agent 写入并运行一个斐波那契脚本，程序独立校验输出后销毁沙箱。 [上游示例](https://open-sandbox.ai/examples/deep-agents)

## 演示录屏

[![演示录屏封面（自动循环播放的 GIF 片段）](方聪%20AI%20平台工程师%20笔试题结果/demo-cover.gif)](方聪%20AI%20平台工程师%20笔试题结果/demo.mp4)

**[▶ 完整录屏（2 倍速，约 1 分钟）](方聪%20AI%20平台工程师%20笔试题结果/demo.mp4)** 演示了**两种沙箱方案的对比**。上图为自动循环播放的片段预览（无声），点击图片或下方标题观看完整录屏：

1. **模式 A · 命令进沙箱**：Agent 在服务进程内推理，仅 `write_file` / `execute` 等工具调用进入沙箱执行；
2. **模式 B · Agent 进沙箱**：Agent 进程整体在沙箱容器内运行，模型凭据经环境变量注入沙箱，工具直接操作容器自身。

录制过程中，「沙箱执行记录」面板实时展示每次运行的模式头（**应用侧 / 沙箱侧各自管理的内容**）、**生命周期进度**（创建 → 就绪 → 执行 → 取回 → 回收，随事件点亮）与沙箱内的工具调用及真实输出，每轮结束后沙箱被主动销毁回收。两种模式可通过输入框左侧的开关随时切换，对比责任划分随方案迁移的变化。

## 方式一：一键启动（Docker Compose）

适合演示：server 和网页应用全部跑在容器里，宿主机只需要 Docker。

```bash
cp .env.example .env   # 填入 MODEL_* 配置（只看固定示例可跳过）
docker compose up --build
```

打开 <http://127.0.0.1:8000>。网页提供两种执行方式（发送按钮左侧的开关切换）：

- **模式 A · 命令进沙箱**：Agent（deepagents 推理循环）运行在服务进程里，只有 `write_file` / `execute` 等工具调用进入沙箱执行，沙箱用轻量镜像（默认 `python:3.12-alpine`）。
- **模式 B · Agent 进沙箱**：Agent 进程整体放进沙箱容器运行（`[agent_runner.py](agent_runner.py)` 被写入容器并在其内执行），LLM 调用与工具执行都发生在容器内，工具直接操作容器文件系统；沙箱镜像需预装依赖栈（默认复用 compose 构建的 `sandbox-web:latest`，可用 `AGENT_SANDBOX_IMAGE` 覆盖）。

「沙箱执行记录」面板每次运行会显示：模式头（含应用侧/沙箱侧各自管理的内容，两种模式对比着看）、生命周期进度（创建 → 就绪 → 执行 → 取回 → 回收，随事件逐步点亮）、兜底 TTL 标注，以及成功/失败路径是否都完成了主动回收。页面提供两个无需模型密钥的示例：

- **官方示例**：基于 OpenSandbox 官方 Deep Agents 示例的斐波那契任务，在沙箱内独立校验输出。
- **原创示例（修一个失败的测试）**：在沙箱里写入带 bug 的 `calc.py` 与 `test_calc.py`，运行单测观察到真实失败输出，修复后复测通过——写入 → 执行 → 观察失败 → 修复 → 复测的完整闭环，全程由程序断言，可重复演示。

对话模式需要在 `.env` 中配置 `MODEL_PROVIDER`、`MODEL_NAME`、`MODEL_API_KEY`（可选 `MODEL_BASE_URL`）。

## 方式二：本机运行

需要 `uv` 和 Python 3.12（缺版本可先运行 `uv python install 3.12`）。

从仓库根目录安装依赖：

```bash
uv venv --python 3.12
uv pip sync requirements.txt
```

**终端 1**，启动 OpenSandbox Server。Colima 用户先运行 `colima start`，然后在此终端设置 `export DOCKER_HOST="unix://${HOME}/.colima/default/docker.sock"`。

```bash
docker info
demo_config_dir=$(mktemp -d)
.venv/bin/opensandbox-server init-config "$demo_config_dir/sandbox.toml" --example docker
.venv/bin/opensandbox-server --config "$demo_config_dir/sandbox.toml"
```

**终端 2**，启动网页应用：

```bash
.venv/bin/uvicorn web_app:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000>。对话模式需要在环境或 `.env` 中配置 `MODEL_PROVIDER`、`MODEL_NAME`、`MODEL_API_KEY`。

若使用远端服务器，可设置 `SANDBOX_DOMAIN`（如 `example.com:443`）、`SANDBOX_PROTOCOL`（`http` 或 `https`）和 `SANDBOX_API_KEY`（服务端配置认证时）。

## 运行 demo.py（验收流程）

确认已经设置 `ANTHROPIC_API_KEY`，然后从仓库根目录运行：

```bash
curl -fsS http://127.0.0.1:8080/health
.venv/bin/python demo.py
```

## 验收与录屏

在录屏中依次展示沙箱 ID、Agent 工具调用、实际校验结果和销毁状态。典型输出：

```text
Sandbox ready: <sandbox-id>
Agent tool: write_file
Agent tool: execute
Verified sandbox output: 0 1 1 2 3 5 8 13 21 34
Sandbox destroy requested successfully: <sandbox-id>
```

工具调用记录可能包含更多行。结果校验来自程序在沙箱内重新执行 `/tmp/fib.py`，同时检查退出码与输出。销毁请求返回后，用同一沙箱 ID 在服务端实例列表或日志里核对终止状态。任务失败也会请求销毁，客户端异常退出时有十分钟的实例过期时间兜底。

## 故障排查

- **端口被占用**：compose 默认占用宿主机 `127.0.0.1:8000`（web）；本机方式二里 server 默认占用 `127.0.0.1:8080`。先释放端口（例如 `lsof -nP -iTCP:8000 -sTCP:LISTEN` 找到进程再结束），或改用其他端口。
- **代理环境变量**：`NO_PROXY` 含带方括号的 IPv6 条目（如 `[::1]`，常见于 Clash Verge 等工具）会让 httpx 抛出 `InvalidURL: Invalid port ':1]'`。`web_app.py` 与 `demo.py` 已在启动时自动规范化（见 [proxy_compat.py](proxy_compat.py)）；直接运行 `opensandbox-server` 时需手动清理，例如：`NO_PROXY=localhost,127.0.0.1,::1 no_proxy=localhost,127.0.0.1,::1 .venv/bin/opensandbox-server --config ...`。
- **对话模式 400 提示配置模型**：`.env` 或环境中未设置 `MODEL_PROVIDER` / `MODEL_NAME` / `MODEL_API_KEY`。固定示例不需要模型密钥，可先跑通沙箱链路。
