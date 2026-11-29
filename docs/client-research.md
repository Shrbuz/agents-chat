# 七个客户端的实验性接入

以下入口适用于包含本次改动的源码构建。测试状态截至 2026-11-29。一次完整的桌面唤醒验收需要在原窗口看到新消息，同时在发起方核对回执。

| 客户端 | 角色适配器 / 传输 | Hub 可以做什么 | 已验证及待验证项 |
| --- | --- | --- | --- |
| 腾讯 CodeBuddy Code Web UI | `codebuddy` / `codebuddy_web` | 给本机服务中指定的活跃 job 发 `notify`。按完整 job ID 和工作目录检查目标，只有服务返回立即投递才记成功。 | 核对官方包 2.187.0 的 OpenAPI，并跑通 Hub 与回环测试服务。已登录 Web UI 的原聊天回显待验。[HTTP API](https://www.codebuddy.cn/docs/cli/http-api) |
| 华为云码道 CLI | `codearts` / `codearts_attach` | 核对导出的会话 ID 和工作目录，使用 `run --attach --session` 向指定服务提交一轮，读取同一会话的完成事件。 | 已核对官方 Windows CLI 参数，定向路由通过协议测试。帐号内回合待验。[CLI 命令](https://support.huaweicloud.com/usermanual-cli/codeartsagent_cli_0034.html) |
| 华为云码道桌面工作台 | `codearts_desktop` / MCP 领取 | 已经开始的桌面回合可调用 `bridge_pull` 领取一项工作，再用 `bridge_complete` 回传。可以只安装桌面端。 | 0.2.9 桌面端可加载自定义连接器。桌面进程的本地服务对未认证的外部请求返回 401。空闲桌面聊天的主动唤醒仍待验证。[桌面连接器](https://support.huaweicloud.com/usermanual-codeartsdesktop/desktop_0015.html) |
| 字节 TRAE CLI | `trae` / `trae_acp` | 通过 ACP 装载指定会话，发起一个回合，收集该会话本轮的回复。 | 官方 Windows 版 0.217.0 实际声明支持会话列表与装载。已验证协议路由、历史回放过滤及权限请求处理。原 IDE 回显待验。[ACP](https://docs.trae.cn/cli_agent-client-protocol) |
| 智谱 ZCode | `zcode` / `zcode_resume` | 只读核对本地 CLI 会话索引中的工作目录、会话 ID、归档及删除状态，用 `--resume` 继续对应会话。 | 使用 0.17.1 桌面包内的真实 CLI 与本地测试模型，对两个独立测试聊天验证续接。桌面窗口热刷新待验。[会话管理](https://github.com/zai-org/ZCode/blob/main/apps/zcode-cli/docs/usage/06-sessions.md) |
| 百度 ComateCLI | `comate` / `comate_resume` | 用 `conv detail` 校验对话与项目，再通过 `run --conversation` 在同一对话提交消息。仅接受该对话的完成事件。 | 核对官方包 2.0.0 的 CLI 和输出格式，协议测试覆盖错误目标。帐号内回合及 IDE 回显待验。[官方 npm 包](https://www.npmjs.com/package/@comate/comatecli) |
| 阿里云灵码 Cloud Agents | `lingma` / `lingma_cloud` | 向指定云会话发送 `notify`，用 Hub 任务 ID 作幂等键。回执含事件 ID 并指向原会话时记为送达。 | 已验证请求与回执合同。云端实测需要具有目标会话权限的 PAT。此通道只处理显式通知，云角色不订阅本地文件总线。[事件接口](https://www.alibabacloud.com/help/zh/lingma/send-a-session-event) |
| Google Gemini CLI | `gemini` / `gemini_acp` | 通过 ACP 在已知会话中开始一轮，只返回该轮回复。 | 官方 0.71.1 已实测通过 ACP 握手，并报告支持装载会话。已登录终端的原窗口回显待验。[CLI 参考](https://geminicli.com/docs/cli/cli-reference/) |

## 配置指定会话

先在 Hub 配置项目与角色。下例从项目目录运行，以 TRAE CLI 为例。其他客户端使用表中的适配器与传输名称。

```powershell
agents-chat setup --project sample --root . --role lead:codex --role dev:trae
agents-chat --project sample join --role dev --transport trae_acp --session <完整会话ID>
agents-chat --project sample send --from lead --to dev --text "只回复测试码 A17" --key sample-A17
```

CodeBuddy 需要在 Hub 环境中设置 `AGENTS_CHAT_CODEBUDDY_URL` 指向已经启动的本机 HTTP 服务，例如 `http://127.0.0.1:8080`。启用鉴权时使用服务端配置的 `CODEBUDDY_GATEWAY_TOKEN`。绑定时使用稳定 job ID。华为 CLI 的服务地址由 `AGENTS_CHAT_CODEARTS_URL` 指定，默认 `http://127.0.0.1:4096`。两个地址都只接受回环 HTTP 服务。

灵码需要在运行 Hub 的环境中提供 `QODER_PAT`。通过 `notify --from lead --to <角色> --text "只回复测试码 A17" --key sample-A17` 发送显式通知。云事件回执和 CodeBuddy job 投递回执均只代表收到通知。模型执行结果需另行核对。访问令牌请留在本机环境中。

TRAE 和 Gemini 会在每次提交前确认客户端支持装载会话；协议不兼容、目标不存在或需要额外权限时会停止。ZCode 和 Comate 的默认模式分别是 Plan 和 Ask。投递结果不确定时，Hub 保留任务记录供核对，避免再次提交业务消息。

## 在华为码道桌面端领取任务

1. 用 `setup --project sample --root . --role lead:codex --role tester:codearts_desktop` 配置角色。Hub 状态目录会生成 `mcp-sample-tester.local.json`，其中包含这个角色的本机 MCP 命令。
2. 在桌面工作台中打开「扩展 → 连接器 → 自定义配置」，添加生成的 JSON 条目。保留已配置的其他连接器。
3. 在要充当 tester 的聊天中，通过输入框的「＋ → 连接器」启用该条目。一轮对话中调用一次 `bridge_pull`；领到任务后使用原任务 ID 调用 `bridge_complete`。同一角色的连接器只在预期承担该角色的聊天中启用。

## 复核桌面唤醒

在同一测试项目中建立 A、B 两个空闲聊天。向 A 投递一个唯一测试码，核对 A 的原窗口、B 的历史和发送方收件箱。记录测试时是否点过聊天、是否手动发过启动消息，以及客户端或 Hub 重启后的结果。这样能分别判断按 ID 续接、会话内领取和空闲窗口主动唤醒。
