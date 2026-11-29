# 参与 Agents Chat

第一次试用可以从一个空目录克隆仓库，在仓库根目录用 Python 3.11 或更高版本运行：

```sh
python -m scripts.demo
```

示例用两个本地测试角色派活、回传结果、确认收件。看到 `"passed": true` 表示这一轮成功。完整过程在本机生成的 `demo-report.json`。验证真实桌面唤醒时还需要安装并登录对应客户端。

## 我能贡献什么？

- **有一台 Windows 电脑和两个聊天**：照 README 完成第一次派活。记录你在哪一步卡住、期望看到什么，以及客户端版本。在 [Issues](https://github.com/Shrbuz/agents-chat/issues) 告诉我们。一处能复现的安装或文档问题就很有帮助。
- **熟悉某个 Agent**：先查[客户端调研记录](docs/client-research.md)，然后提交[客户端接入线索](https://github.com/Shrbuz/agents-chat/issues/new?template=client.yml)。最有价值的证据是两段测试会话同时打开时，能让指定的那一段收到消息并回传结果。
- **希望改代码**：[架构说明](docs/architecture.md)介绍队列与投递，[接入指南](docs/integration.md)列出 CLI 和宿主协议。修复尽量集中在一个可复现的问题，在 PR 中写明复现步骤和验证结果。

## 本地验证

```sh
python -m unittest discover -s tests
node --test tests/qoder_native_test.cjs tests/qoder_desktop_test.cjs
```

Windows 原生托盘可用 `python -m scripts.build_exe` 编译。客户端联调请使用空闲测试会话和示例项目。公开日志请先移除令牌、会话 ID、本机路径与业务消息。本地草图或临时诊断脚本可以放在已忽略的 `scratch/`。

## In English

Run `python -m scripts.demo` from the checkout for a round trip with two local test roles. For a first contribution, report a reproducible setup problem or [share a client integration](https://github.com/Shrbuz/agents-chat/issues/new?template=client.yml). Include the OS, client version, expected behavior and observed result. A short demonstration showing which of two open chats received the message is particularly helpful. Use sample data and redact account details.
