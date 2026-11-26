# Agent 沙箱技术选型与 OpenSandbox Demo

## 一、选型结论

**已有自己的 Agent，需要按需提供隔离的工作区、文件操作和命令执行，优先评估 OpenSandbox。要托管完整的第三方 Agent，并统一约束它自身及子进程的文件访问、出网和凭据使用，优先评估 OpenShell。**

可以把沙箱先理解成一个带隔离和权限限制的执行环境。镜像把 Python、Node.js、shell 和依赖打包好，Docker 或 Kubernetes 把镜像启动成一个实例。把什么放进去，有两种常见做法：

- **只把执行放进去。** Agent 在外面看报错、决定下一步，沙箱负责写文件、跑测试并返回结果。一个任务里的文件操作和 shell 需要使用同一份工作区。
- **把整个 Agent 放进去。** 把 OpenCode 或 Hermes 和代码一起交给沙箱，只给它一个目标。Agent Loop 在里面管理上下文、调用模型、选择工具并重复执行。模型 API、会话存储和一些远端工具仍可以在外面。

这是部署方式的区别。**OpenSandbox 也能托管完整 Agent，OpenShell 也能提供命令执行。** 产品选择主要看平台希望谁负责执行环境、访问策略和任务状态。CLI、桌面 App 和网页是用户入口，同一个入口可以连接本地或远端 Agent。 [OpenShell 架构](https://docs.nvidia.com/openshell/about/architecture) · [OpenSandbox 架构](https://open-sandbox.ai/architecture/) · [OpenCode 远程连接](https://opencode.ai/docs/cli/web)

## 二、从哪些维度选择？

以「修好一个仓库的失败测试」为例，两条路线都能完成任务，成本落在不同地方。

| 维度 | OpenShell | OpenSandbox |
| --- | --- | --- |
| **要隔离谁** | 想同时约束第三方 Agent 自身和它拉起的进程，适合把完整 Agent 装进受控环境。可以保留原有 Agent 的工作方式。 | 信任应用自己的 Agent，主要要隔离用户代码、构建和测试时，适合只把工作区和执行工具交给沙箱。也可以把完整 CLI 放进去。 |
| **访问权限谁来执行** | 可信 Supervisor 在沙箱边界外按策略处理出网，并可向允许的请求提供凭据。适合明确规定 Agent 能访问哪些目录、域名和服务。接入模型、包仓库或工具时，需要配置并维护相应策略。 | 有按实例配置的出网策略和凭据代理。Agent Loop 留在应用侧时，模型调用和模型凭据可以一起留在应用侧。应用仍需管理沙箱外工具的权限，选用的运行后端也要支持需要的网络策略。 |
| **对已有 Agent 改动多少** | 能在 Linux 环境独立跑的 Agent，通常可以装入镜像再配置允许访问的服务。主要工作是适配镜像、工作区、权限与持久化。 | 有可替换的文件与 shell 后端时，可以直接做适配。要同时接通读文件、写文件、执行和产物取回，并保证操作同一个环境。 |
| **按任务还是按会话交付** | 适合将一个完整 Agent 作为受管实例交付，例如长期在线的 Hermes。持续运行时，要决定会话与工作区如何保存。 | 适合批量给任务分配实例，例如测试、代码解释器、云 IDE。短任务量大时，可评估预热池。交互式任务可按会话复用工作区。 |

我会先根据三种具体情况做选择：

1. **个人本地开发。** Agent 在使用者自己的仓库工作，优先评估本地审批或本地进程限制，保留本地工具链和交互体验。OpenCode 和 DSH 的默认路线可作为两个例子。
2. **已有平台，替用户按需跑脚本。** 让平台继续掌握 Agent Loop 和任务进度，优先评估 OpenSandbox。重点测从提交到第一条命令的延迟、并发容量、工作区读写和产物回收。
3. **托管第三方 Agent，尤其是无人值守运行。** 优先评估 OpenShell，重点验收文件和出网规则、凭据是否由可信侧提供，以及 Agent 重启后如何接续。若主要诉求是批量启动完整 CLI、取回结果后销毁，OpenSandbox 也值得优先评估。

**底层隔离强度是另一项选择。** 选完平台后，再看运行的是个人可信代码还是多租户上传的不可信代码，再决定普通容器、gVisor 或基于虚拟机的后端。验证时把所需的网络策略和所选后端一起测。 [OpenShell 架构](https://docs.nvidia.com/openshell/about/architecture) · [OpenSandbox 架构](https://open-sandbox.ai/architecture/) · [OpenSandbox 隔离后端](https://open-sandbox.ai/guides/secure-container) · [OpenSandbox 凭据代理](https://open-sandbox.ai/guides/credential-vault)

## 三、开源 Agent 实际怎么做？

| 项目 | 上游的实际做法 | 对选型的启发 |
| --- | --- | --- |
| **OpenCode** | 自带工具授权和审批。获准启动的 shell 具备运行 OpenCode 的用户权限。OpenShell 和 OpenSandbox 都有把完整 OpenCode 放进沙箱的示例。 | 本地交互可沿用工具审批。云端运行可以直接封装完整 CLI，选平台时看重的是权限治理还是任务环境交付。 [工具文档](https://opencode.ai/docs/tools) · [OpenShell 示例](https://docs.nvidia.com/openshell/latest/about/run-your-first-agent) · [OpenSandbox 示例](https://open-sandbox.ai/examples/opencode) |
| **Hermes Agent** | 终端默认是 `local`，也可切换到 Docker、SSH、Modal、Daytona 等。NVIDIA 的 NemoHermes 还提供把整个 Hermes 托管到 OpenShell 的部署方式。 | 同一个 Agent 可以因需求不同采取两种路线。只需隔离终端命令时换执行后端，需要管住长期在线的助手本身时托管完整 Agent。SSH 提供远端执行位置，隔离强度取决于远端环境。 [终端配置](https://hermes-agent.nousresearch.com/docs/user-guide/configuration#terminal-backend-configuration) · [NemoHermes](https://docs.nvidia.com/nemoclaw/latest/user-guide/hermes/get-started/quickstart/) |
| **DeepSeek Harness（DSH）** | 默认 `workspace-write` 约束本地 shell 和文件工具的写入范围，本地读取和出网仍沿用原有权限。可选的 E2B 概念验证将文件和子进程接到同一远程沙箱，Agent Loop 和会话留在宿主侧。 | 个人开发可以采用本地轻量约束。云端要只隔离执行时，可以一起切换文件和进程后端，让读写与命令操作同一份工作区。 [CLI 权限说明](https://github.com/deepseek-ai/deepseek-harness/tree/master/apps/cli/reference) · [E2B 示例](https://github.com/deepseek-ai/deepseek-harness/blob/master/examples/headless-agent/README.md#e2b-poc-overlay) |

## 四、真实执行需要管理多少生命周期？

**创建、就绪、执行、取回结果、回收，是一次性任务的最小闭环。** 成功和失败都应该主动回收，调用方崩溃时用实例到期时间兜底。后端可以换成 Docker 或 Kubernetes，这个闭环都需要成立。Kubernetes Job 已经有成熟的完成后自动清理机制，OpenSandbox 也提供创建、就绪检查和到期机制。 [Kubernetes Job 自动清理](https://kubernetes.io/docs/concepts/workloads/controllers/ttlafterfinished/) · [OpenSandbox 生命周期](https://open-sandbox.ai/architecture/control-plane/server)

复杂性主要来自长任务。比如 Agent 已经改完代码，发出了创建 PR 的请求，响应回来前容器挂了。恢复时要分别回答三个问题：

1. 修改过的**文件**还在吗？用工作区卷或磁盘快照。
2. Agent 的**任务进度**到哪一步？由应用保存会话、工具结果和任务进度。
3. **外部操作**成功了吗？先查远端系统或使用它支持的去重机制，再决定是否重试。

因此，**实例管理有现成方案，任务恢复要按业务定义。** 保留文件、恢复进程内存、让 Agent 从上一步继续，三者各有自己的条件。普通 Demo 验证一次性任务即可。 [OpenSandbox 快照机制](https://open-sandbox.ai/architecture/fast-sandbox/checkpoints) · [Temporal 重试与去重](https://docs.temporal.io/activity-definition)

## 五、Demo：Deep Agents + OpenSandbox

### 为什么用官方示例做底座？

用 OpenSandbox 官方文档里的 **Deep Agents** 示例。它已有可用的接入方式，使用 `langchain-sandbox-opensandbox` 把 Agent 的文件和命令工具接到 OpenSandbox。下面保留这个接法，增加**独立结果校验**和显式的实例到期时间。这样即使模型口头答对，实际缺少脚本或运行结果不对，Demo 也会失败。 [官方运行说明](https://open-sandbox.ai/examples/deep-agents) · [官方示例源码](https://github.com/opensandbox-group/OpenSandbox/blob/main/examples/deep-agents/main.py) · [适配器实现](https://github.com/AyushSonuu/langchain-sandbox-opensandbox)

```text
本机 Python
  Deep Agents → 远程模型 API
      │
      └── OpenSandbox 适配器 → OpenSandbox Server → Docker 沙箱
                                                     │
                                                     └── 写入并执行 /tmp/fib.py
```

### 运行与验收

按 [README](README.md) 启动 OpenSandbox Server 并运行 [demo.py](demo.py)。程序记录沙箱 ID、Agent 实际发起的 `write_file` 和 `execute` 调用，并在沙箱内独立重跑 `/tmp/fib.py`，比较退出码和标准输出。预期输出为 `0 1 1 2 3 5 8 13 21 34`。最后通过 SDK 销毁实例，并用沙箱 ID 在服务端核对回收结果。显式的十分钟到期时间用于客户端异常退出时的兜底。

如果题目指定 **OpenCode**，可以使用 OpenSandbox 的官方 OpenCode 示例。让容器中的 OpenCode 写文件并执行脚本，再在销毁前通过沙箱接口独立校验。OpenCode 示例展示整 Agent 托管，本文的 Deep Agents 示例展示应用保留 Agent Loop、OpenSandbox 提供执行环境。 [OpenCode 官方示例](https://open-sandbox.ai/examples/opencode)
