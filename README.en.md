# Local AI

[简体中文](README.md) · **English**

Local AI is a Windows desktop app for people who want to work with documents on their own computer, make short videos, or translate games into Chinese. You can pin a favorite prompt for reading PDFs with a local model or turn a scene description into a video. When translating RPG Maker and Unity games, you can reuse earlier translations and keep character and item names consistent with a glossary.

**[Download for Windows](https://github.com/luokow/Local-AI-Desktop/releases/latest)** · [Laptop use](#using-local-ai-on-a-laptop) · [Workspace customization](#customize-your-workspaces) · [Game translation](#reuse-translations-and-fill-gaps) · [Installation and upgrades (Chinese)](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md) · [All releases](https://github.com/luokow/Local-AI-Desktop/releases)

[![Local AI chat window with controls for attachments, conversation instructions, and sending a message](docs/screenshots/en/chat.png)](docs/screenshots/en/chat.png)

## Start your first chat

1. On an **x64 PC running Windows 11 24H2 or later**, download `LocalAI-Setup-*.exe` from the release page. Run the installer, then open **Local AI** from the Start menu.
2. To switch the app to English, open **设置 → 通用** (Settings → General). Under **界面语言** (Interface language), select **English**, then close and reopen Local AI.
3. Download a GGUF model compatible with llama.cpp and select it under **Settings → Text models**. The installer includes the CPU inference engine. Model weights are a separate download.
4. Open **Chat** and send a message. Local AI starts the model on demand. Use **Attachments** to add a text file or PDF, or **Instructions** to set preferences for the rest of the conversation.

## Using Local AI on a laptop

- **Browse old chats without loading the model.** On a fresh install, the chat model loads when you first send a message. When you're done, choose **Settings → Text models → Release model** to free memory for other apps while keeping the chat window open.
- **Fit a text model to your hardware.** On a laptop without a dedicated GPU, the bundled CPU engine can run a GGUF model that fits in RAM. With a GPU backend, open **Settings → Text models** and lower **GPU layers** to shift more work to the CPU, or reduce **Context window** to shrink the cache. Save the settings and restart the model to apply them.
- **Share GPU memory between chat and video.** Starting a video releases the idle chat model by default. You can change this under **Settings → General → Startup and model loading**. When Local AI launches ComfyUI, it also enables low-VRAM mode and asks ComfyUI to reserve 1 GB of GPU memory for other apps.
- **Keep room for a document beside your chat.** When you narrow the window to read a PDF alongside Local AI, the sidebar collapses to icons. Use the history button to reopen recent chats. For tighter spacing, turn on **Compact density** under **Settings → Reading & layout**.

## Customize your workspaces

- **Pin a favorite prompt to the chat home screen.** Create a shortcut called “Read a paper,” give it the prompt “List the research question, methods, and limitations,” and pin it. For instructions that should apply to follow-up messages in a chat, save a conversation instruction preset.
- **Give each workspace its own look.** Keep the Paper and Ink palette and change just the video workspace’s artwork and title. You can hide a workspace until you need it again. Its tasks and history are still there when you bring it back.
- **Reuse video settings.** Save the frame size, duration, sampling steps, and seed as a preset, then use it in other sessions with the same video model.

[![Shortcuts settings in the Paper and Ink theme, with “Read a paper” pinned and a prompt asking for the research question, methods, limitations, and page numbers](docs/screenshots/en/custom-shortcut.png)](docs/screenshots/en/custom-shortcut.png)

[Workspace settings and presets (Chinese)](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/README.md#自定义工作区)

## Video creation and game translation

| Video creation | Game translation |
| --- | --- |
| [![Video workspace with generation mode, frame size, and duration controls](docs/screenshots/en/video.png)](docs/screenshots/en/video.png) | [![Game translation workspace with a directory picker and translation engine selector](docs/screenshots/en/hanhua.png)](docs/screenshots/en/hanhua.png) |
| Describe a shot, choose the frame size and duration, then preview the finished video in the app. The installer includes a MiniMax H3 workflow. To run it, set up ComfyUI, the required nodes, and a compatible video model. | Select a game folder and choose a local or cloud translation engine for the task. The localization tools require Python. If you select a cloud translation service, the app sends the text to that service. |

These screenshots show the **Paper and Ink** (纸墨) theme in the Windows 1.0.9 release. Click any screenshot to view it at full size.

### Reuse translations and fill gaps

- **Resume an RPG Maker MV/MZ project.** Start from the original game folder and Local AI creates a Chinese-language copy. It writes translations to that copy and matches saved translations by source text on later runs, so you can pick up after an interruption. This workflow supports MV/MZ games with unencrypted text data.
- **Reuse Chinese dialogue already shipped with a Unity game.** During preparation, Local AI reads supported scenes, story assets, and language tables. It reuses Simplified Chinese entries with matching IDs. For supported Naninovel story assets, it preserves rich-text tags and line-break markers when extracting Japanese dialogue.
- **Translate new Unity dialogue as you play.** Launch the translated game from the app. New lines that XUnity can capture go to your chosen translation engine and are saved for reuse. When a translation appears on screen depends on the game’s text controls.
- **Keep a separate glossary for each task.** Open **More → Edit this task’s glossary** and enter one `source = fixed translation` pair per line, or import a TXT, two-column CSV, or JSON file. Each queued task keeps the glossary it had when you submitted it, so different games can use different translations for the same term.
- **Update translated images page by page.** With manga-image-translator configured, an image task can recognize text, translate it, and typeset the result. When you add pages or fill gaps, it runs OCR only where recognition results are missing and re-typesets pages whose translations changed.

[![The game translation workspace in the Paper and Ink theme, with the task glossary open and the Japanese name アリス mapped to 爱丽丝 in Chinese](docs/screenshots/en/game-glossary.png)](docs/screenshots/en/game-glossary.png)

[Game translation tools and Unity compatibility notes (Chinese)](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/hanhua/README.md)

## Source and optional integrations

For maintenance of this branch, see the [Local AI update and release guide (Chinese)](local-chat/docs/local-ai-maintenance-sop.md) for feature checks, installer builds, upgrades, rollback and the release record template.

- **Build the desktop app.** The [1.0.12 release source](https://github.com/luokow/Local-AI-Desktop/tree/v1.0.12) corresponds to the current installer release. See the [installer build instructions (Chinese)](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md#从源码生成安装包) to package it, or the [source setup guide (Chinese)](docs/deploy-local-ai.md) to configure llama.cpp, model directories, and the WinUI development environment for this branch.
- **Use local memory with Codex.** The optional MemOS integration lets Codex save and retrieve memories across conversations through the Model Context Protocol (MCP). [MemOS setup (Chinese)](docs/deploy-local-ai.md#8-可选功能)
- **License.** The source code is available under the [MIT License](LICENSE). Models and tools you download separately have their own licenses.
