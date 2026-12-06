# Local AI

**简体中文** · [English](README.en.md)

Local AI 是一款 Windows 桌面应用，适合希望把文档留在自己电脑上处理的用户，也适合制作短片或翻译游戏的创作者。你可以让本地模型梳理 PDF 的要点，按分镜描述生成短片，或在翻译 RPG Maker 和 Unity 游戏时，用术语表统一角色和道具的译名。

**[下载 Windows 安装包](https://github.com/luokow/Local-AI-Desktop/releases/latest)** · [安装、升级与数据位置](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.7/local-chat/docs/windows-installer.md) · [发行记录](https://github.com/luokow/Local-AI-Desktop/releases)

[![Local AI 对话窗口，可添加文件、设置会话指令和发送消息](docs/screenshots/chat.png)](docs/screenshots/chat.png)

要使用英文界面，请在 1.0.9 或更高版本打开 **设置 → 通用 → 界面语言**，选择 **English**，然后关闭并重新打开 Local AI。

## 开始第一次对话

1. 在 **Windows 11 24H2 或更高版本的 x64 电脑**上，从发行页下载 `LocalAI-Setup-*.exe`。运行安装程序后，从开始菜单打开 **Local AI**。
2. 准备一个与 llama.cpp 兼容的 GGUF 模型文件，在 **设置 → 文本模型** 中选择它。安装包自带 CPU 推理引擎，模型权重需单独下载。
3. 打开 **对话**，写下问题并发送。客户端会按需启动模型。点 **附件** 可以带上文本或 PDF，点 **指令** 可以设定本次会话持续使用的写作或回答要求。

## 视频创作与游戏汉化

| 视频创作 | 游戏汉化 |
| --- | --- |
| [![视频工作区，可选择生成方式、画幅和时长](docs/screenshots/video.png)](docs/screenshots/video.png) | [![汉化工作区，可选择游戏目录、任务类型与翻译引擎](docs/screenshots/hanhua.png)](docs/screenshots/hanhua.png) |
| 写下画面和镜头描述，调整画幅、时长等参数，在窗口内预览成片。安装包附带 MiniMax H3 工作流，使用前需另行配置 ComfyUI、所需节点和视频模型。 | 选择 RPG Maker 或 Unity 游戏目录，按任务维护术语表，再开始翻译。汉化工具需要 Python。选择云端翻译时，待译文本会发给所选服务。 |

以上为 Windows 安装版 1.0.7 的实际界面，三个工作区均使用「纸墨」风格。点击截图可查看原图。

## 源码与可选集成

- **构建桌面客户端**　查看 [1.0.7 对应源码](https://github.com/luokow/Local-AI-Desktop/tree/v1.0.7) 和[安装包构建说明](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.7/local-chat/docs/windows-installer.md#从源码生成安装包)。从当前分支配置 llama.cpp、模型目录和 WinUI 开发环境，见[源码部署指南](docs/deploy-local-ai.md)。
- **接入 Codex 记忆**　需要跨会话检索和保存记忆时，可选配本地 MemOS，通过 MCP 向 Codex 提供记忆工具。[MemOS 配置与启动](docs/deploy-local-ai.md#8-可选功能)
- **许可**　项目源码采用 [MIT 许可](LICENSE)。另行下载的模型和工具遵循各自的许可。
