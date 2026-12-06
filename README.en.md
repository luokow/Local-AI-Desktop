# Local AI

[简体中文](README.md) · **English**

Local AI is a Windows desktop app for people who want to work with documents on their own computer, make short videos, or translate games into Chinese. You can ask a local model to summarize a PDF and follow up on a passage, turn a scene description into a video, or keep character and item names consistent with a glossary when translating an RPG Maker or Unity game.

**[Download for Windows](https://github.com/luokow/Local-AI-Desktop/releases/latest)** · [Installation, upgrades, and data locations (Chinese)](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.7/local-chat/docs/windows-installer.md) · [All releases](https://github.com/luokow/Local-AI-Desktop/releases)

[![Local AI chat window with controls for attachments, conversation instructions, and sending a message](docs/screenshots/chat.png)](docs/screenshots/chat.png)

## Start your first chat

1. On an **x64 PC running Windows 11 24H2 or later**, download `LocalAI-Setup-*.exe` from the release page. Run the installer, then open **Local AI** from the Start menu.
2. Download a GGUF model compatible with llama.cpp and select it under **设置 → 文本模型** (Settings → Text models). The installer includes the CPU inference engine. Model weights are a separate download.
3. Open **对话** (Chat) and send a message. Local AI starts the model on demand. Use **附件** (Attachments) to add a text file or PDF, or **指令** (Instructions) to set preferences for the rest of the conversation.

## Video creation and game localization

| Video creation | Game localization |
| --- | --- |
| [![Video workspace with generation mode, frame size, and duration controls](docs/screenshots/video.png)](docs/screenshots/video.png) | [![Game localization workspace with a directory picker and translation engine selector](docs/screenshots/hanhua.png)](docs/screenshots/hanhua.png) |
| Describe a shot, choose the frame size and duration, then preview the finished video in the app. The installer includes a MiniMax H3 workflow. To run it, set up ComfyUI, the required nodes, and a compatible video model. | Choose an RPG Maker or Unity game folder and add recurring terms to the project's glossary. The localization tools require Python. If you select a cloud translation service, the app sends the text to that service. |

These screenshots show the **Paper and Ink** (纸墨) theme in the Windows 1.0.7 release. Click any screenshot to view it at full size.

## Source and optional integrations

- **Build the desktop app.** The [1.0.7 source](https://github.com/luokow/Local-AI-Desktop/tree/v1.0.7) corresponds to the version shown above. See the [installer build instructions (Chinese)](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.7/local-chat/docs/windows-installer.md#从源码生成安装包) to package it, or the [source setup guide (Chinese)](docs/deploy-local-ai.md) to configure llama.cpp, model directories, and the WinUI development environment for this branch.
- **Use local memory with Codex.** The optional MemOS integration lets Codex save and retrieve memories across conversations through the Model Context Protocol (MCP). [MemOS setup (Chinese)](docs/deploy-local-ai.md#8-可选功能)
- **License.** The source code is available under the [MIT License](LICENSE). Models and tools you download separately have their own licenses.
