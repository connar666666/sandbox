# Agent 沙箱选型：OpenShell 与 OpenSandbox

> 仓库地址：<https://github.com/connar666666/sandbox>（本文对应的选型分析与 Demo 实现均在其中）

## 目录

- [1. 结论](#1-结论)
- [2. 两种部署形态](#2-两种部署形态)
- [3. 选型维度](#3-选型维度)
- [4. 三种典型场景](#4-三种典型场景)
- [5. 隔离强度：第二层决策](#5-隔离强度第二层决策)
- [6. 开源 Agent 的实际做法](#6-开源-agent-的实际做法)
- [7. 生命周期管理](#7-生命周期管理)
- [8. Demo 实现与验收](#8-demo-实现与验收)
- [9. 参考](#9-参考)

## 1. 结论

一句话版本：

- **Agent Loop 在自己手里，只需要隔离代码执行** → 选 OpenSandbox。
- **要托管第三方 Agent，并约束它自身及子进程的文件访问、出网和凭据** → 选 OpenShell。

注意这不是能力边界问题。OpenSandbox 也能托管完整 Agent，OpenShell 也能执行命令。差别在治理重心：

- OpenShell 的重心是**策略**——谁能访问哪个目录、哪个域名、哪份凭据。
- OpenSandbox 的重心是**任务环境交付**——按需起实例、收结果、按时回收。

## 2. 两种部署形态

沙箱就是「镜像 + 容器运行时」：镜像打包 Python、Node.js、shell 和依赖，Docker 或 Kubernetes 把它跑成实例。决定形态的问题是：**什么放进去。**

| 形态 | 放进沙箱 | 沙箱外保留 | 适用 |
| --- | --- | --- | --- |
| 只把执行放进去 | 文件读写、命令执行（同一份工作区） | Agent Loop、模型调用、会话存储 | 平台已有 Agent，要隔离用户代码 |
| 整个 Agent 放进去 | 完整 CLI 与代码仓库 | 模型 API、远端工具、任务编排 | 托管无人值守的第三方 Agent |

这是部署形态的区别，不是产品的能力边界。CLI、桌面 App、网页只是用户入口，同一入口可以接本地或远端 Agent。

## 3. 选型维度

以「修好一个仓库的失败测试」为共同任务，两条路线都能完成，成本落点不同：

| 维度 | OpenShell | OpenSandbox |
| --- | --- | --- |
| 隔离对象 | 第三方 Agent 本身及其拉起的进程 | 用户代码、构建、测试等任务执行 |
| 策略执行点 | 沙箱外的可信 Supervisor：出网按策略放行，凭据按需下发 | 按实例的网络策略与凭据代理；Agent 留在应用侧时，模型凭据一并留在应用侧 |
| 对已有 Agent 的改动 | 能在 Linux 跑的 Agent 装进镜像；工作在适配镜像、工作区与策略维护 | 有可替换文件/shell 后端即可接入；要打通读写、执行、产物取回走同一工作区 |
| 交付粒度 | 一个受管的长期实例（如常驻 Hermes） | 按任务批量分配实例；短任务量大可加预热池 |

## 4. 三种典型场景

| 场景 | 选择 | 重点验证 |
| --- | --- | --- |
| 个人本地开发 | 本地审批 / 本地进程限制 | 保留本地工具链与交互体验（OpenCode、DSH 的默认路线） |
| 平台替用户按需跑脚本 | OpenSandbox | 提交到首条命令的延迟、并发容量、工作区读写、产物回收 |
| 托管第三方 Agent（无人值守） | OpenShell | 文件与出网规则、凭据是否由可信侧提供、Agent 重启后如何接续 |

补充：如果诉求只是「批量启动完整 CLI、取回结果、销毁」，OpenSandbox 同样胜任。

## 5. 隔离强度：第二层决策

平台选完是第一层。第二层看**代码可信度**：

- 个人可信代码 → 普通容器。
- 多租户上传的不可信代码 → gVisor 或 microVM 后端。

验证时把网络策略与所选后端一起测。

## 6. 开源 Agent 的实际做法

| 项目 | 实际做法 | 启发 |
| --- | --- | --- |
| OpenCode | 工具自带授权与审批；获准的 shell 继承用户权限。OpenShell 与 OpenSandbox 都有将其整体装入沙箱的示例 | 本地交互沿用审批；云端封装完整 CLI——按「要策略治理」还是「要环境交付」来选平台 |
| Hermes | 终端默认 `local`，可切换 Docker、SSH、Modal、Daytona；NemoHermes 提供托管到 OpenShell 的部署 | 同一 Agent 两种路线都成立：只隔离命令就换执行后端；要管住助手本身就托管整体 |
| DeepSeek Harness | 默认 `workspace-write` 限制本地写入范围；E2B PoC 把文件与子进程一起切到远程沙箱，Agent Loop 与会话留在宿主侧 | 本地用轻量约束即可；云端只隔离执行时，文件与进程后端一起切，保证读写与命令操作同一工作区 |

## 7. 生命周期管理

一次性任务的最小闭环是五个动作：**创建 → 就绪 → 执行 → 取回结果 → 回收**。

- 成功和失败都要主动回收；调用方崩溃时用实例 TTL 兜底。
- 换 Docker 或 Kubernetes 后端，闭环不变。Kubernetes Job 有 TTL-after-finished，OpenSandbox 提供就绪检查与到期机制。

复杂性来自长任务。典型情况：Agent 已改完代码、创建 PR 的请求在途，此时容器挂了。恢复要分别回答三个问题：

| 问题 | 手段 |
| --- | --- |
| 修改过的文件还在吗 | 工作区卷 / 磁盘快照 |
| 任务进度到哪一步 | 应用侧保存会话、工具结果、任务状态 |
| 外部操作成功了吗 | 查远端系统或用幂等去重，再决定是否重试 |

结论：**实例管理有现成方案，任务恢复要按业务定义**。Demo 验证一次性任务即可。

## 8. Demo 实现与验收

### 底座

用 OpenSandbox 官方 Deep Agents 示例，经 `langchain-sandbox-opensandbox` 接入。在其上增加两项：**独立结果校验**与显式的十分钟 TTL。模型口头答对而脚本缺失或输出不对时，Demo 也会失败。

```text
本机 Python
  Deep Agents → 远程模型 API
      │
      └── OpenSandbox 适配器 → OpenSandbox Server → Docker 沙箱
                                                      │
                                                      └── 写入并执行 /tmp/fib.py
```

### 运行与验收

按 [README](../README.md) 启动，运行 [demo.py](../demo.py)。程序依次记录：

1. 沙箱 ID；
2. Agent 实际发起的 `write_file` 与 `execute` 调用；
3. 在沙箱内独立重跑 `/tmp/fib.py`，校验退出码与输出（预期 `0 1 1 2 3 5 8 13 21 34`）；
4. SDK 销毁实例，用同一沙箱 ID 在服务端核对回收状态。

仓库中的网页 Demo（[web_app.py](../web_app.py)）把第 2 节的两种形态做成了可切换的开关：模式 A（命令进沙箱）与模式 B（Agent 进沙箱）。执行记录面板的运行头会同时展示两条线索：一是**生命周期进度**——创建、就绪、执行、取回、回收随事件逐步点亮，并标注 10 分钟兜底 TTL，成功与失败路径都会发出销毁事件；二是**责任划分**——两种模式各自列出应用侧与沙箱侧管理的内容（模式 B 下模型凭据与 Agent 进程都移入沙箱，应用侧只剩编排），直观呈现第 7 节的最小闭环在两种形态下的落点。

若题目指定 OpenCode，用 OpenSandbox 的官方 OpenCode 示例：容器中的 OpenCode 写文件并执行脚本，销毁前经沙箱接口独立校验。OpenCode 示例展示整 Agent 托管，本文示例展示应用保留 Agent Loop、OpenSandbox 提供执行环境。

### 原创示例：修一个失败的测试

官方示例的底座是斐波那契任务，只覆盖「写入 → 执行 → 校验」。网页 Demo 另有一个**原创示例**，把本文第 3 节的任务（修好一个仓库的失败测试）做成了确定性闭环：

1. 写入带 bug 的 `calc.py`（`average` 分母 +1）与 `test_calc.py`；
2. 运行 `python -m unittest test_calc -v`，得到真实的失败输出（`AssertionError: 3.0 != 4`，退出码 1）——程序断言失败必须真实发生；
3. 覆写修复版 `calc.py`；
4. 复测通过（`Ran 2 tests ... OK`，退出码 0）——程序断言通过；
5. 销毁沙箱。

与官方示例相比，它多展示了「观察失败 → 定位 → 修复 → 复测」的迭代环节，且不依赖模型，演示时稳定可复现。

## 9. 参考

**选型与架构**

- OpenShell 架构：<https://docs.nvidia.com/openshell/about/architecture>
- OpenSandbox 架构：<https://open-sandbox.ai/architecture/>
- OpenSandbox 隔离后端：<https://open-sandbox.ai/guides/secure-container>
- OpenSandbox 凭据代理：<https://open-sandbox.ai/guides/credential-vault>
- OpenCode 远程连接：<https://opencode.ai/docs/cli/web>

**开源项目实践**

- OpenCode 工具授权：<https://opencode.ai/docs/tools>
- OpenShell 运行 OpenCode 示例：<https://docs.nvidia.com/openshell/latest/about/run-your-first-agent>
- OpenSandbox OpenCode 示例：<https://open-sandbox.ai/examples/opencode>
- Hermes 终端后端配置：<https://hermes-agent.nousresearch.com/docs/user-guide/configuration#terminal-backend-configuration>
- NemoHermes 托管部署：<https://docs.nvidia.com/nemoclaw/latest/user-guide/hermes/get-started/quickstart/>
- DSH CLI 权限说明：<https://github.com/deepseek-ai/deepseek-harness/tree/master/apps/cli/reference>
- DSH E2B PoC：<https://github.com/deepseek-ai/deepseek-harness/blob/master/examples/headless-agent/README.md#e2b-poc-overlay>

**生命周期**

- Kubernetes Job TTL-after-finished：<https://kubernetes.io/docs/concepts/workloads/controllers/ttlafterfinished/>
- OpenSandbox 生命周期：<https://open-sandbox.ai/architecture/control-plane/server>
- OpenSandbox 快照：<https://open-sandbox.ai/architecture/fast-sandbox/checkpoints>
- Temporal 重试与去重：<https://docs.temporal.io/activity-definition>

**Demo**

- Deep Agents 示例：<https://open-sandbox.ai/examples/deep-agents>
- 示例源码：<https://github.com/opensandbox-group/OpenSandbox/blob/main/examples/deep-agents/main.py>
- langchain-sandbox-opensandbox：<https://github.com/AyushSonuu/langchain-sandbox-opensandbox>
