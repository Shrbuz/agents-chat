# 候选客户端的会话接入调查

核对日期为 2026-11-29。当前版本已实现的连接器见 [README](../README.md#桌面聊天绑定)。下表记录后续实验的依据。

| 客户端 | 已找到的接口 | 下一项验证 |
| --- | --- | --- |
| 腾讯 CodeBuddy Code Web UI | 本机启动官方 npm 包 2.187.0 的回环服务，其 OpenAPI 列出了 job 列表、按 ID 回复及 SSE 输出。官方文档限定回复对象为等待输入的实例。[HTTP API](https://www.codebuddy.cn/docs/cli/http-api) | 在已登录的 Web UI 同时打开两个测试 job，确认回复进入指定的原聊天，并从重放的 SSE 中分辨本轮结果。另行验证 WorkBuddy 桌面端。 |
| 华为云码道 CodeArts Agent CLI | 文档支持运行本地服务、连接运行中的服务、按 session ID 继续对话及 JSON 输出。[命令参考](https://support.huaweicloud.com/intl/en-us/usermanual-cli/codeartsagent_cli_0034.html) | 在两个附加到同一服务的会话中验证按 ID 定向投递、当前回合完成标记和断线恢复。 |
| 字节 TRAE CLI | 2.0 提供本地会话恢复和非交互 JSONL 输出。[CLI 参数](https://docs.trae.cn/cli_command-line-parameters) | 区分恢复磁盘上的历史与写入正在运行的聊天，单独验证 CLI 与 IDE 的会话能否互通。 |
| 智谱 ZCode | 官方已公开桌面端和 CLI 源码，Remote Control 支持从另一端继续现有任务。[源码](https://github.com/zai-org/ZCode) · [Remote Control](https://zcode.z.ai/en/docs/remote-control) | 确认可供第三方本地连接器使用的授权入口、稳定任务 ID 和完成事件。 |
| 百度文心快码 Comate | ComateCLI 的交互命令 `/resume` 可以选取并重放历史会话。IDE 另有编程智能体 Zulu。[CLI 手册](https://bce.bdstatic.com/p3m/pdf/bce-doc/online/COMATE/COMATE.pdf?timeStamp=1793059200081) · [IDE 文档](https://comate.baidu.com/docs/vscode.html) | 征集按 ID 从外部向运行中会话发送消息的公开入口及双会话复现。 |
| 阿里云灵码 Cloud Agents | 云端可按 session ID 发送 `user.message` 事件。[发送 Session Event](https://www.alibabacloud.com/help/zh/lingma/cloud-agents-cn/send-a-session-event) | 单列云端模式，验证用户授权、完成事件及费用。此接口只能证明云会话能力。 |
| Google Gemini CLI | 支持按完整 UUID 恢复项目会话，headless 模式提供结构化输出。[会话管理](https://geminicli.com/docs/cli/session-management/) · [Headless](https://geminicli.com/docs/cli/headless/) | 检查原终端是否同步收到该轮消息，以及两个进程同时使用会话时的行为。 |

实机验收请使用同一工作区的两个空闲测试聊天。给 A 发送一次测试码，在 A 中核对收到一次、B 保持安静，再检查发起方收到与该轮对应的结果。重启客户端后再做一轮，记录旧会话能否重新定位。只拿到 CLI 退出码时请注明，避免把它当成目标聊天已收到的证据。
