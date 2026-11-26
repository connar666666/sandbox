# Agent 沙箱选型与 OpenSandbox Demo

[笔试答案](agent-sandbox-selection.md) 比较 OpenShell 和 OpenSandbox 的选型理由，并说明 OpenCode、Hermes 和 DeepSeek Harness 的实际做法。

[Demo](demo.py) 基于 OpenSandbox 的 Deep Agents 示例。Agent 在本机调用模型，文件和命令工具通过 OpenSandbox 在 Docker 容器里运行。Agent 写入并运行一个斐波那契脚本，程序独立校验输出后销毁沙箱。 [上游示例](https://open-sandbox.ai/examples/deep-agents)

## 准备环境

- Docker Engine 或 Docker Desktop。macOS 也可使用 Colima。
- `uv` 和 Python 3.12。若本机缺少该版本，可先运行 `uv python install 3.12`。
- 可调用 Claude Sonnet 4.6 的 Anthropic API 密钥。通过终端环境设置 `ANTHROPIC_API_KEY`。

从仓库根目录安装依赖：

```bash
uv venv --python 3.12
uv pip sync requirements.txt
```

## 运行 Demo

**终端 1**，启动 Docker 后启动 OpenSandbox Server。Colima 用户先运行 `colima start`，然后在此终端设置 `export DOCKER_HOST="unix://${HOME}/.colima/default/docker.sock"`。

```bash
docker info
demo_config_dir=$(mktemp -d)
.venv/bin/opensandbox-server init-config "$demo_config_dir/sandbox.toml" --example docker
.venv/bin/opensandbox-server --config "$demo_config_dir/sandbox.toml"
```

**终端 2**，确认已经设置 `ANTHROPIC_API_KEY`，然后从仓库根目录运行：

```bash
curl -fsS http://127.0.0.1:8080/health
.venv/bin/python demo.py
```

若使用远端服务器，可设置 `SANDBOX_DOMAIN`（如 `example.com:443`）、`SANDBOX_PROTOCOL`（`http` 或 `https`）和 `SANDBOX_API_KEY`（服务端配置认证时）。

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
