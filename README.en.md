# Local AI

[简体中文](README.md) · **English**

Local AI is an open-source Windows app for chatting with local GGUF models, making short videos with ComfyUI, and translating games and comics into Simplified Chinese. Ask questions about a PDF on your own PC. For translation, choose a local model or a cloud service separately for each task.

**[Download for Windows](https://github.com/luokow/Local-AI-Desktop/releases/latest)** · [New in development](#new-in-development) · [First chat](#start-your-first-chat) · [Laptop use](#using-local-ai-on-a-laptop) · [Workspaces](#customize-your-workspaces) · [Game translation](#reuse-translations-and-fill-gaps) · [Source and tests](#source-and-tests)

## New in development

These features are available in the [development branch](https://github.com/luokow/Local-AI-Desktop/tree/feat/settings-gallery-column). The [1.0.12 installer](https://github.com/luokow/Local-AI-Desktop/releases/tag/v1.0.12) predates them. If you installed that release, jump to [your first chat](#start-your-first-chat). The linked guides are in Chinese.

| Task | How it works in the development build |
| --- | --- |
| [Draw on two earlier chats](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#一条问题引用多段材料) | Use the date agreed on in a meeting and the tone of an earlier invitation. Automatic lookup stays within the current project. To choose the exact passages and how to use each one, open **More → Quote another chat**. |
| [Turn replies into a document](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#把几轮回答合成当前稿) | Add an introduction, a table and a conclusion to **Current draft**. Reorder them, check each source, edit a single passage and export Markdown. Save the next step in **Chat progress** to pick up tomorrow. |
| [Review related edits](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#更正前面的安排) | Move a meeting to 4:30 pm. If you agreed on a 15-minute lead time, review the suggested 4:15 pm reminder before accepting it. Edits apply just this once by default. |
| [Ask about a screenshot](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#改问题和附件) | Attach a PNG or JPG with a vision-capable local model configured. The model receives the image for that turn only. Select it again to ask about the original image in a later turn. |
| [Make a shot from two images](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/README.md#使用方式) | Drop in two images. The MiniMax H3 workflow uses them as the first and last frames by default. Let the app choose dimensions and sampling steps, try a quick preview, inspect the workflow and save its connections as a template. |
| [Trim or mute a clip](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/tests/WorkspaceWindowProbe/video_natural.py) | Select a take, type “Keep the first 2 seconds” or “mute” and choose **Save copy**. Python and PyAV in the ComfyUI environment handle the edit locally, keeping the original and skipping generation. You can also set up the next shot from a paused frame. |
| [Translate more game formats](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/game-text-formats-20261211.md) | Read and write text in supported Electron, TyranoScript, Ren’Py, Godot and Unreal games, or fill gaps in WOLF RPG Editor MTool translations. Support depends on the resource layout and packaging. See [tests on packaged games](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/game-release-validation-20261212.md). |
| [Review translations and lettering](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/hanhua/README.md#本地翻译后的复核) | Check choices, placeholders and terminology in translated RPG Maker MV/MZ copies. If OCR misses a line in a comic, draw a box, reuse an earlier translation, preview the lettering and save just that page. |

## Start your first chat

[![Local AI chat window with controls for attachments, conversation instructions, and sending a message](docs/screenshots/en/chat.png)](docs/screenshots/en/chat.png)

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

## Source and tests

- **Install or build a release.** [Installation and upgrades](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md) · [All releases](https://github.com/luokow/Local-AI-Desktop/releases) · [1.0.12 source](https://github.com/luokow/Local-AI-Desktop/tree/v1.0.12) · [Build the installer](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md#从源码生成安装包). The setup guides are in Chinese.
- **Try the development build.** The default branch contains an older client. Clone the development branch with the command below, then follow the [setup guide](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/docs/deploy-local-ai.md#3-克隆并生成配置) from the step that enters the project directory.

  ```powershell
  git clone --branch feat/settings-gallery-column https://github.com/luokow/Local-AI-Desktop.git
  ```

- **Run checks.** The [maintenance guide](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/local-ai-maintenance-sop.md) covers each workspace. [Windows CI](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/.github/workflows/windows-ci.yml) checks English and Chinese UI resources, runs the [core tests](https://github.com/luokow/Local-AI-Desktop/tree/feat/settings-gallery-column/local-chat/tests/QwenLocalChat.Tests) and builds the WinUI app. The [installer workflow](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/.github/workflows/windows-installer.yml) checks fresh installs, upgrades and launch.
- **Use local memory with Codex.** The optional MemOS integration lets Codex save and retrieve memories across conversations through the Model Context Protocol (MCP). [MemOS setup (Chinese)](docs/deploy-local-ai.md#8-可选功能)
- **License.** The source code is available under the [MIT License](LICENSE). Models and tools you download separately have their own licenses.
