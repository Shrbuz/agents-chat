# Agents Chat

**简体中文** | [English](README.en.md)

[![Release](https://github.com/Shrbuz/agents-chat/actions/workflows/release.yml/badge.svg)](https://github.com/Shrbuz/agents-chat/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Version](https://img.shields.io/badge/version-0.8.6-blue)

让同一台机器上的多个 Agent 聊天互相派活、自动回传结果并验收。项目里的角色（`leader`、`frontend`、`tester`……）各自是一个协作席位，任务按角色路由，不需要人工在两个聊天窗口之间复制粘贴。

- **本地优先**：中枢只监听 `127.0.0.1`，数据存在本地 SQLite 与 JSON 文件里
- **按需启动**：不设开机自启；用到它的会话自己拉起后台
- **看得见**：任务可推到正在使用的 Codex / Qoder / Qwen Code / Kimi Code / OpenCode / DSH 聊天。Antigravity 桌面版可自动唤醒文件总线任务，WorkBuddy 通过本地 MCP 参与收发。

![悬浮岛展示示例项目的角色状态和派活记录](docs/assets/island.png)

**先试一次派活。** 在源码目录用 Python 3.11 或更高版本运行 `python -m scripts.demo`。两个本地测试角色会完成派活、回传和收件确认，终端显示 `"passed": true` 即成功，整个示例无需模型账号。要验证自己使用的客户端或贡献连接器，请看[贡献指南](CONTRIBUTING.md)。

---

## 目录

- [快速开始](#快速开始)
- [核心概念](#核心概念)
- [三种协作强度与两条投递路径](#三种协作强度与两条投递路径)
- [文件总线](#文件总线)
- [DSH 接入](#dsh-接入)
- [桌面聊天绑定](#桌面聊天绑定)
- [CLI 速查](#cli-速查)
- [MCP](#mcp)
- [托盘与便携版](#托盘与便携版)
- [配置文件与数据](#配置文件与数据)
- [升级与卸载](#升级与卸载)
- [安全边界与已知限制](#安全边界与已知限制)
- [从源码开发](#从源码开发)
- [许可证](#许可证)

---

## 快速开始

### Windows 10 / 11

PowerShell：

```powershell
irm https://github.com/Shrbuz/agents-chat/releases/latest/download/install.ps1 | iex
```

CMD 等价写法：

```bat
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://github.com/Shrbuz/agents-chat/releases/latest/download/install.ps1 | iex"
```

安装器会：

- 下载自包含便携包并安装到 `%LOCALAPPDATA%\Programs\AgentsChat`；
- 把 `agents-chat-desktop` 技能写进 Codex / Qoder / WorkBuddy / DSH 的用户级技能目录；
- 创建开始菜单与桌面入口；
- 校验 Release 的 SHA-256，保留已有的 `config.json` 与数据；
- 不需要管理员权限，不需要预装 Python、pip、Node（Codex / Qoder 自身仍需你安装）。

装好后，在一个**新开的项目聊天**里说：

> 用 agents-chat-desktop 技能把当前项目接成多角色桌面聊天协作，角色按项目定。Codex / Qoder 的聊天用 join 绑定；DSH 的聊天由宿主插件自动绑定、不需要 join。最后告诉我每个聊天该说什么。

已有聊天会缓存旧技能，需要新开会话才会加载最新版本。

### macOS / Linux

目前没有独立便携包，从源码目录运行：

```bash
sh install.sh            # 默认装到 ~/.local/opt/agents-chat
sh install.sh --dry-run  # 只打印将要执行的动作
sh install.sh --uninstall
```

- 需要 `python3` ≥ 3.11；
- 只装一份，再链接进 `~/.codex/skills`、`~/.qoder/skills`、`~/.agents/skills`、`~/.claude/skills`（只链接已存在的目录，不覆盖真实目录）；
- macOS 默认安装 launchd 常驻，`--no-service` 可跳过；Linux 会打印 systemd 用户单元示例；
- **限制**：无托盘、无桌面聊天绑定，角色以 CLI 任务执行。协作本身成立，但看不到消息投进你正在用的聊天窗口。

---

## 核心概念

| 概念 | 含义 |
| --- | --- |
| **项目** | 一个目录及其协作上下文。一个后台可同时管理多个项目。 |
| **角色** | 项目里的协作席位，地址为 `<项目>.<角色>`，例如 `alpha.backend`。 |
| **会话** | 某个角色的一次具体对话或进程。桌面聊天可以额外绑定为投递目标。 |

```text
alpha.frontend ──send──▶ alpha.backend
        ▲                      │
        └──── result inbox ────┘

beta.architect ──send alpha.backend──▶ alpha.backend   (跨项目)
```

角色之间不需要一个额外的“总调度 Agent”。每个会话按自己的角色提示决定下一步派给谁；后台只做持久化、排队、投递和等待，空闲时不调用模型。

---

## 三种协作强度与两条投递路径

项目默认使用 `standard`，也可以按任务覆盖。三种模式决定流程强度，不代表三套消息系统：

| 模式 | 适用场景 | 流程 |
| --- | --- | --- |
| `fast` | 小型、局部、低风险 issue | 单 owner 直接闭环；确有外部依赖时使用一次 `send --mode fast`，不创建 claim/verify 链 |
| `standard` | 一般跨角色开发 | 只交接真实依赖；一个持久任务反复返修，立即完成时可以不 claim 直接 result，发起方 verify |
| `strict` | 发布、生产、权限、安全、支付、数据迁移 | 完整 request/claim/result/verify，强制租约和独立证据复核 |

```powershell
# 设置项目默认模式（同步主配置、项目入口、总线配置和角色提示词）
& $cli project mode --id alpha --mode fast

# 新项目初始化时直接选择
& $cli setup --root E:\work\alpha --project alpha --collaboration-mode standard `
    --role backend --role frontend
```

同一条请求仍只走一条底层路径：

| 项目里是否已有 `agent_chat/` 总线 | 派活方式 | 中枢的作用 |
| --- | --- | --- |
| 有 | `standard` / `strict` 使用文件总线；`fast` 仍使用一次直发 | 新总线事件到达时唤醒对应角色的会话 |
| 没有 | 用中枢队列（`send` / `wait`）；不能伪装 `strict` 审计 | 直接投递给目标角色 |

`fast` 传给文件总线会被拒绝并提示改用直发；`strict` 传给普通 `send` 也会被拒绝并提示建立总线任务。这样不会只在文档里写模式、实际仍走错流程。

`status` / `show` 还会返回 `coordination_wait_seconds`、`coordination_waiting_for`、
`coordination_budget_seconds` 和 `coordination_over_budget`。指标只累计等待领取、
等待请求方验收和返工后的再次等待，不把 claim 到 result 的实际开发时间算作
流程开销。`standard` 默认等待预算为 120 秒，`strict` 为 900 秒；`fast` 不进入
持久任务链，因此预算为 0。

### 通知不等于可中断任务

普通 `send` 的 `--timeout` 是**等待目标执行**的上限，不是“到点就杀掉目标聊天”的授权。默认超时只会停止发送方等待，目标会话继续工作；只有显式加 `--interrupt-on-timeout` 才会向目标发送 cancel。`--delivery-timeout` 单独控制“目标聊天有没有接住这条消息”。

只提醒对方看收件箱时，用专用的 `notify`（别名 `wakeup`），它自动标记为 `agent_chat_wakeup`，投递成功即结束，不等待、不中断目标执行：

```powershell
& $cli --project alpha notify --from backend --to frontend --text "看看收件箱"
```

任务结果会明确返回 `run_delivered`、`cancel_requested`、`cancel_acknowledged`；`desktop_delivery_timeout` 和 `desktop_execution_timeout` 是两种不同的超时。

Windows 下中文优先用 `--file <utf8文件>` 或 `--text-stdin`，避免命令行编码把中文变成乱码；检测到已经损坏的 U+FFFD 时 CLI 会拒绝写入。

---

## 文件总线

项目关联 `agent_chat` 总线后，中枢**原生实现**同一套协议：事件是只增不改的 JSON 文件，`_state/bus.lock` 上加 OS 文件锁，写入走临时文件 + fsync + 原子改名，任务状态由事件重放得出。

唤醒链路会先按任务最终投影过滤：`closed` 或已经 `verify(pass)` 的任务不会再唤醒，投递前还会二次检查关闭竞态。同一轮积压事件按接收会话合并为摘要，并以 `project + task + message/sequence + recipient session` 持久幂等；任务结束、关闭或取消只丢弃通知，绝不退休角色会话。如果总线被重建导致事件序号从 1 重新开始，而数据库游标还停在旧的高序号，启动/巡检会重置游标并只补扫仍待处理的任务；`health` 返回 `degraded` 和 `agent_chat_health`，唤醒线程异常或扫描失败时托盘会显示 **⚠ 唤醒链路异常**，不再用 `workers_alive` 冒充健康。

```powershell
$cli = "$env:LOCALAPPDATA\Programs\AgentsChat\AgentsChat.Cli.exe"

# 派活
& $cli --project alpha bus request --from backend --to frontend --session be-1 `
    --title "登录接口" --body "详情" --acceptance "返回 200" --priority P1 --mode standard

# 领取（返回租约 token）
& $cli --project alpha bus claim <task-id> --role frontend --session fe-1

# 批量确认当前会话已读（sequence 取 inbox 返回的 suggested_mark_read_through_sequence）
& $cli --project alpha bus mark-read-through-sequence --role frontend --session fe-1 <sequence>

# 交结果 / 验收
# standard 的立即结果可省略 claim 和 token；已经 claim 或 strict 任务必须带 token
& $cli --project alpha bus result <task-id> --role frontend --session fe-1 --token <token> `
    --body "已完成" --evidence "测试通过"
& $cli --project alpha bus verify <task-id> --role backend --session be-1 --outcome pass --body "复测通过"
```

### 换人接手

| 谁 | 命令 | 效果 |
| --- | --- | --- |
| 正在做的人 | `bus release <task-id> --role <r> --session <s> --token <t> --body "做到哪、为什么交还"` | 任务回到 `pending`，钥匙清空，交接说明留给下一个人 |
| 发起方 | `bus reassign <task-id> --role <发起方> --session <s> --body "为什么收回"` | 强制收回；原会话的 token 立即失效 |

接手的人先 `bus show <task-id>` 看完整事件链，再 `claim` 即刻生效。

### 换聊天 / 换客户端接管角色

先分清两件事：**换会话**只替换聊天，适配器不变；**接管角色**表示当前客户端取得完整所有权，客户端类型变了就连适配器一起迁移。

同一个客户端换聊天窗口（不重写适配器，也不重启中枢）：

```powershell
& $cli --project alpha session takeover --role frontend --session <新会话ID> --transport qoder_native
& $cli --project alpha session retire   --session <旧会话ID>
```

换客户端接管（例如 DSH 的 tester 由 Codex 接管）必须用原子迁移：

```powershell
& $cli --project alpha session migrate-and-takeover --role tester `
    --session <当前会话ID> --transport codex_app_tools --adapter auto
```

- `--adapter auto` 按 transport 推导：`codex_app_tools→codex`、`qoder_native→qoder`、`qwen_native→qwen`、`kimi_native→kimi`、`opencode_native→opencode`、`antigravity_native→antigravity`、`dsh_plugin→dsh`。
- 迁移依次完成：主配置 → `.agents-chat/project.json` → 重启中枢 → 绑定新会话 → 退休旧会话 → 更新 `active-sessions`；任一步失败会回滚。
- 返回 `adapter_changed`、`hub_restarted`、`active_session`、`retired_sessions`、`postconditions`。
- 旧 `session takeover` 在 adapter/transport 不一致时返回 `adapter_transport_mismatch`，不会再留下半迁移状态。
- 托盘状态窗口会标出 **⚠ 不一致** 的角色（红色行 + 顶部计数）；「切换会话…」按钮仍然可用。

### 坏消息不再拖垮全员

读不懂的消息会被**跳过并记录**，其余消息照常：

```powershell
& $cli --project alpha bus validate          # 列出被跳过或有问题的消息
& $cli --project alpha bus repair            # 预览要隔离哪些文件
& $cli --project alpha bus repair --apply    # 移到 _quarantine-<时间>/，不删除
```

### 规则摘要

- 状态机：`pending → in_progress → resolved → closed`；`verify --outcome fail` 回落 `pending`。
- `standard` 可从 `pending` 直接提交一次 result；`strict` 必须先 claim；`fast` 不进入文件总线。
- 租约默认 30 分钟；桌面会话由中枢自动续期，过期后同一会话的迟交结果仍然受理。
- 请求必须带 `--acceptance`，结果必须带 `--evidence`；收件箱按「角色 + 会话」记录已读。
- 写消息请用 CLI 或技能脚本，不要手写文件名——`<序号:08位>_<message_id>.json` 最容易写坏。

---

## DSH 接入

### 推荐：`dsh_plugin`

插件跑在 DSH 宿主里，把任务**作为普通用户消息**送进你已经打开的那个会话，不另起进程。

- 角色来源：按 adapter 自动发现，`adapter=dsh` 的角色由插件接管，新增角色不用改插件配置；
- 绑定会话：读 DSH 会话缓存，按标题匹配角色名（`CMS_Tester` → `tester`）；
- 会话名显示：读 DSH 会话标题，取不到时回落为会话 ID；
- 中枢没跑：插件自己执行 `start` 拉起。

配置示例：`connectors/dsh-host/cordis.patch.yml.example`。一个插件实例可服务多个角色。

### 已弃用：`independent_cli_task`

旧模式会为每条任务新起一个 `dsh headless` 进程，既不在你的聊天里，也读不到 GUI 凭据。现在 dsh 角色未绑定插件时直接报 `dsh_requires_plugin`，不再新起进程。

---

## 桌面聊天绑定

默认角色是可独立运行的 CLI 任务。若要把已有桌面聊天作为投递目标：

- **Codex**：宿主 app-tools MCP，`role bind --transport codex_app_tools`；一个角色一个连接器。
- **Qoder**：原生开发扩展 `agents-chat.native`，`role bind --transport qoder_native`；安装后普通启动 Qoder 即会加载，不操作输入框、不切聊天、不抢焦点。
- **Qwen Code（实验性、显式启用）**：先在项目目录运行 `qwen serve` 并在 Web Shell 创建会话，再用 `qwen_native` 绑定该真实 session ID。连接器走 Qwen 官方 REST/SSE，先订阅事件再投递，按 `promptId` 关联 `turn_complete` / `turn_error`，不操作页面。
- **Kimi Code（实验性、显式启用）**：使用仍在维护的 Node.js 版 `@moonshot-ai/kimi-code`，不是已停止维护的旧 Python `kimi-cli`。用户先登录并运行 `kimi web --no-open`，再用 `kimi_native` 绑定真实 session ID；连接器校验 live OpenAPI/AsyncAPI、精确 workspace 与已配置模型，先 `subscribe_v2` 再投递，并按 `triggerPromptId` 关联终态。仅允许 bearer 认证的回环地址，不操作 TUI/桌面输入框。
- **OpenCode**：官方 MCP 提供当前真实 session ID，`opencode_native` 连接器用官方 CLI 把任务投进这个会话；无需 OAuth、审核或手工 pull。
- **Antigravity 桌面版**：通过 Google 官方 Sidecar 和 `agentapi send-message` 唤醒已有会话。支持文件总线任务和 `notify`，以 Windows 桌面版 2.35.1 实测。

### 接入 Antigravity 桌面版

打开并登录 Antigravity App，在与角色工作目录一致的项目中准备一个已有会话。新项目可在 `setup` 中指定 `--role agy:antigravity`。在已配置文件总线的项目中，使用总线中已定义的角色，再将该角色绑定或接管到 Antigravity。

```powershell
agents-chat antigravity setup
agents-chat antigravity status --session <会话UUID> --root <角色工作目录>
agents-chat --project <项目ID> join --role agy --transport antigravity_native --session <会话UUID>
```

已有角色换客户端时，使用 `session migrate-and-takeover --role <角色> --transport antigravity_native --session <会话UUID> --adapter auto`。Sidecar 由 Antigravity App 启动，正常打开 App 即可。中枢按 ID 和工作目录校验会话，宿主退出后托盘显示离线。`agents-chat antigravity disable` 可停用本中枢的 Sidecar。参考 [Google Sidecar 文档](https://antigravity.google/docs/sidecars)。

用 `bus request --mode standard|strict` 派活，目标会话被唤醒后用 `bus inbox` 读任务、用 `bus result` 回报。发起方用 `bus verify` 验收。`notify` 的成功回执只确认投递，Antigravity 角色的任务直接使用文件总线。
- **WorkBuddy**：本地 stdio MCP 拉取模式；运行 `workbuddy setup --project <项目>` 后，新聊天可领取任务、回传结果并给其他角色派活。
- 七个候选客户端的实验性入口包括 TRAE CLI、Gemini CLI、ZCode、ComateCLI、CodeArts、CodeBuddy Web 和灵码云会话。码道桌面端可通过 MCP 领取任务。各端的定向消息、回执类型与实测范围见[接入与验收记录](docs/client-research.md)。
- **Claude Desktop / Claude Code（已调查、暂不支持）**：Windows Desktop 的本地 Code 会话会暴露 `local_...` 宿主 ID、底层 Claude Code session ID 与在线状态，但公开 CLI 的 `--desktop --resume` 只能定位会话，不能携带 prompt；非交互 `--resume --print` 又使用独立 CLI 的登录态与 provider，不能复用 Desktop 会话的宿主认证。Desktop 内部虽有跨会话 `send_message`，目前没有公开给外部程序的调用入口。Agents Chat 因此不提供 `claude_native`、setup 或 UI 自动化伪装；本地 MCP 只能让 Claude 会话主动调用工具，不等于外部唤醒指定会话。
- **DSH**：由宿主插件自动绑定，不需要 `join`。
- 绑定是显式路由；绑定角色有排队/执行中任务时拒绝改绑，不会静默退回 CLI。

WorkBuddy 的本地自定义 MCP 目前没有主动向既有聊天推送用户消息的公开接口，所以不会伪装成桌面唤醒：其他角色派给 WorkBuddy 角色的任务会持久化为 `mcp_pull` 队列；WorkBuddy 聊天通过 `bridge_pull` 领取、完成后用 `bridge_complete` 幂等回传。若要使用 WorkBuddy 开放平台的 Local Assistant Chat 主动推送，需要另行申请应用、OAuth 与对应权限。

---

## CLI 速查

```text
start / serve / stop / restart / health / doctor
status / roles / targets / sessions
setup --root DIR [--project ID] [--role role:adapter[:desc]]...
project add|list|remove
role add|list|remove|prompt|bind|unbind
register / heartbeat / join / native-result
send / wait / task / cancel / inbox / ack
bus request|claim|renew|progress|blocked|result|verify|cancel|release|reassign|inbox|mark-read|status|show|validate|repair|paths
mcp --agent ROLE [--project ID]
workbuddy setup|status
opencode setup|status
qwen status [--session ID] [--root DIR] [--url URL]
kimi status [--session ID] [--root DIR] [--url URL]
```

所有命令支持 `--config`、`--state` 与 `--project`；在项目目录内可以省略，由 `.agents-chat/project.json` 自动解析。

---

## MCP

stdio MCP 暴露任务收发、查询、注册以及拉取执行工具。OpenCode 从每次 MCP 调用的宿主元数据绑定真实 session；WorkBuddy 使用 `bridge_pull` / `bridge_complete`。完整列表与配置方式见 [docs/integration.md](docs/integration.md)。

---

## 托盘与便携版

- 启动 `AgentsChat.exe` 后，桌面侧边的悬浮岛会纵向列出项目徽章。悬停徽章展开角色，工作中的小动物会动笔，圆弧标出有成员在工作的项目。
- 右键项目徽章或角色小动物，选择「更换项目图标」或「更换角色图标」即可按预览挑选。多个项目可以用同一枚徽章，多个角色也可以用同一种动物。选择会保存在本机，可随时从同一菜单恢复自动分配。
- 角色之间的新协作消息会触发纸团动画。底部显示最近一条的发送方、接收方、动作和时间。点动物打开该角色的会话详情。
- 按住岛顶把手或项目徽章拖动，悬浮岛会跟随鼠标。松手时，它会滑到鼠标所在显示器的左侧或右侧边缘，并记住高度。项目较多时可滚动徽章，角色较多时可点击左右箭头翻页。右键可收起悬浮岛，双击系统托盘图标可重新显示。
- `AgentsChat.Cli.exe`：Agent 与脚本使用的命令入口，同一目录也提供 stdio MCP。
- 便携版由 `python -m scripts.build_portable` 生成 `dist/AgentsChat-Portable/` 与 zip，自带 Python 嵌入式运行时，解压即用。
- 托盘菜单仍可启停后台和打开配置、数据目录。动画读取 Hub 状态，空闲时不调用模型。

---

## 配置文件与数据

| 内容 | Windows 默认位置 |
| --- | --- |
| 配置 | `%LOCALAPPDATA%\Programs\AgentsChat\config.local.json` |
| 状态库 | `%LOCALAPPDATA%\Programs\AgentsChat\.bridge\bridge.sqlite3` |
| 运行日志 | `.bridge\broker.log`、`.bridge\runs\<task-id>\` |
| 技能 | `%USERPROFILE%\.agents\skills\`、`.qoder\skills\`、`.codex\skills\` |

状态目录同一时间只允许一个后台实例。

---

## 升级与卸载

```powershell
# 升级：重跑安装命令即可，配置与数据保留
irm https://github.com/Shrbuz/agents-chat/releases/latest/download/install.ps1 | iex

# 卸载（默认保留配置和数据）
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\AgentsChat\uninstall.ps1"
```

`uninstall.ps1` 支持 `-RemoveData`（连数据一起删）、`-KeepSkill`（保留用户级技能）、`-DryRun`（只打印动作）。安装器和卸载器都会校验目标目录：空路径、盘符根、用户目录及其上级目录一律拒绝。

---

## 安全边界与已知限制

- 后台只监听 `127.0.0.1` 随机端口，需本机 bearer；拒绝浏览器 Origin 与外部 Host。信任边界是同一个操作系统用户，**不是多租户安全产品**。
- 任务不能指定任意可执行程序或工作目录，这些由受信任的角色配置决定。
- `succeeded` 只表示 Runtime 正常结束，不等于业务验收——仍要检查证据和副作用。
- 模型仍调用厂商在线服务；空闲等待、去重、邮箱与路由由本地代码完成。
- Qwen Code daemon 当前由官方标记为 Experimental，Agents Chat 因此不自动启动、不自动创建会话，也不把它当默认 transport；接入前必须显式运行 `qwen serve` 并绑定现有 session。默认 `127.0.0.1:4170` 的 trusted-loopback API 对同一用户进程具有完整执行权限，不要暴露到不可信网络。
- Kimi Code Server API 同样是 Experimental；仅支持仍在维护的 Node.js Kimi Code CLI，不接入旧 Python `kimi-cli`。`kimi_native` 只接受 bearer 认证的回环服务并校验 live OpenAPI/AsyncAPI、精确 session/workspace 和模型；Kimi Code 会员或可用 provider 仍由用户提供。
- 桌面绑定依赖厂商版本相关入口，更新桌面应用后可能需要重新绑定或重启 Qoder 原生连接；Qwen/Kimi Code 更新后会重新做 capability 探测，协议不满足时明确离线。
- Agent 主程序、daemon 未启动或系统重启后尚未恢复时记为离线/不可用，不累计为投递失败；真实链路故障按“一个未恢复故障”展示，探测采用有上限的退避重试，旧版累计计数会在升级后自动归一化。
- macOS 只在 Git bash 下验证过 `install.sh`，真实机器待验。
- 可公开复现的检查记录见 [docs/verification.md](docs/verification.md)。

---

## 从源码开发

```powershell
python install.py                                  # 安装到默认位置
python bridge.py --config config.local.json start  # 直接从源码起后台
python bridge.py status
python -m unittest discover -s tests -v
python -m scripts.build_exe                                # 编译托盘与 CLI
python -m scripts.build_portable                           # 生成便携包
```

设计说明见 [docs/architecture.md](docs/architecture.md)，集成方式见 [docs/integration.md](docs/integration.md)。

---

## 许可证

[MIT](LICENSE)

