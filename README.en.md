# Local AI

[简体中文](README.md) · **English**

Ask follow-up questions about a PDF on your PC, turn a shot description into a short video with ComfyUI, or translate games and comics into Simplified Chinese. Local AI is an open-source Windows desktop app.

**[Download for Windows · 1.0.12][download]** · [Installation][install] · [PDF chat](#ask-about-a-pdf) · [Video](#film-the-paper-boat) · [Translation](#translate-comics-and-games) · [Development preview](#new-in-development)

Requires **Windows 11 24H2 or later, x64**. The installer includes a CPU inference engine. Download a chat model separately.

## Ask about a PDF

Saturday’s photo shoot has a backup plan for rain. Attach [the bilingual shoot plan](docs/showcase/Blue-Hour.pdf), ask when and where to meet in each case, then follow up with “What are we photographing at 18:10 in the original plan?”

[![Local AI reads Blue-Hour.pdf, lists the two meeting plans, and answers a follow-up about the shot](docs/showcase/pdf-en.png)](docs/showcase/pdf-en.png)

*Captured in a build from the 1.0.12 source using Qwen3.5 9B (Q4_K_M). The reopened chat shows the original meeting at 17:40 and the rain plan at 18:00. In this build, “你” (you) and “附件” (attachment) still appear in Chinese.*

### Start your first chat

1. Run [`LocalAI-Setup-1.0.12.exe`][setup] and open **Local AI** from the Start menu. The installer is in Simplified Chinese.
2. For an English interface, open **设置 → 通用 → 界面语言** (Settings → General → Interface language). Choose **English**, then close and reopen Local AI.
3. In **Settings → Text models**, select a GGUF file compatible with llama.cpp. Chat runs on your PC. The model loads when you send your first message.
4. Open **Chat → Attachments**, select the PDF above and send your question. Use **Instructions** for a preference that applies to the rest of the chat, such as “Give the answer first, then cite the source.”

<a id="customize-your-workspaces"></a>
<details>
<summary>Customize workspaces and save a favorite prompt</summary>

- If you read papers often, create and pin a shortcut called “Read a paper” with the prompt “List the research question, methods, limitations and page numbers.” Attach a file and click the shortcut to fill in the question. [See the shortcut settings](docs/screenshots/en/custom-shortcut.png) (1.0.9, Paper and Ink theme).
- Change the artwork or title of one workspace at a time. Hidden workspaces keep their tasks and history. You can also save conversation instructions as presets. [Workspace settings and presets (Chinese)][custom]

</details>

## Film the paper boat

Turn the red paper boat in the PDF into a shot. In the video workspace, describe the scene and camera movement, choose the frame size and duration, then preview the result in the app.

[![A red paper boat drifts through reflections beneath a stone bridge at night. Click to download the MP4.](docs/showcase/paper-boat.gif)](https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4)

**[Download the silent clip · MP4](https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4)** · MiniMax H3 · 672 × 384 · 24 fps · 5.17 seconds

This clip ran locally in ComfyUI with **the MiniMax H3 workflow bundled with 1.0.12**, using custom dimensions, frame count and sampling settings. [Set up ComfyUI, the required nodes and a compatible video model separately][first].

<details>
<summary>Shot description and generation settings</summary>

A low camera follows a red paper boat under a stone bridge at night. Moonlight ripples across deep blue water, catching the reflections of warm window lights.

The shot description was written in Chinese.

> 做个5秒的短片，横屏 16:9，夜晚安静的石桥下，一艘朱红色折纸小船在深蓝色水面上缓缓从左向右漂过。水面有柔和的月光波纹和远处暖金色窗灯倒影，小船始终清晰居中，镜头低机位缓慢平移跟随，纸张折痕与水波细节稳定，只有轻微流水和夜风环境声，无配乐。

The standard KSampler ran for 10 steps with seed `2026121701` to produce 124 frames. The GIF is a compressed preview. The MP4 keeps the original dimensions and frame rate with the audio removed. Save the frame size, duration, steps and seed as a preset to reuse them with the same video model.

</details>

## Translate comics and games

Translation tools require **Python**. Choose a local model or a cloud service for each task. **Choosing a cloud service sends the text to that provider.**

### Letter a comic page

| Japanese original | Simplified Chinese |
| :---: | :---: |
| [![Original Japanese page of Moonlit Post](docs/showcase/comic-ja.png)](docs/showcase/comic-ja.png) | [![The same page of Moonlit Post with Chinese lettering](docs/showcase/comic-zh.png)](docs/showcase/comic-zh.png) |

We drew *Moonlit Post* for this example. The tools configured with Local AI 1.0.13.6 recognized the three Japanese lines. We supplied the Chinese wording, then ran LaMa inpainting and automatic lettering.

Image translation requires a separate [manga-image-translator][mitool] installation. When adding pages, reuse existing OCR results and typeset only the pages whose translations have changed.

<a id="reuse-translations-and-fill-gaps"></a>

### Keep game terminology consistent

Under **More → Edit this task’s glossary**, enter `アリス = 爱丽丝`. Another game can use a different name. Queued jobs keep the glossary they had at submission. You can import TXT, two-column CSV or JSON files. [See the glossary example](docs/screenshots/en/game-glossary.png) (1.0.9).

- **RPG Maker MV/MZ** · For games with unencrypted text, start with the original folder. Local AI writes to a separate Chinese-language copy and matches saved translations by source text when you resume.
- **Unity** · Local AI reuses Simplified Chinese entries with matching IDs and preserves rich-text tags and line breaks in supported Naninovel scripts. Launch the translated game from the app to translate and save new lines captured by XUnity. First use may download plugins. Capture and display timing depend on the game’s text controls.

[1.0.12 translation tools and compatibility (Chinese)][translation] · [See a game running in both languages](#new-in-development)

## Using Local AI on a laptop

- **Browse history** without loading a model. Choose **Settings → Text models → Release model** to free memory while keeping the app open.
- **Fit a model to your hardware.** The CPU engine can run a GGUF that fits in RAM. With a GPU backend, lower **GPU layers** or reduce the **Context window**. Save and restart the model.
- **Share GPU memory with video.** Starting a video releases the idle chat model by default. Change this under **Settings → General → Startup and model loading**. When the app launches ComfyUI, it enables low-VRAM mode and asks ComfyUI to reserve 1 GB of VRAM for other apps.
- **Read side by side.** Narrowing the window collapses the sidebar to icons. The history button still opens recent chats. For tighter spacing, enable **Settings → Reading & layout → Compact density**.

## New in development

**The following features are on the [development branch][dev]. The 1.0.12 installer does not include them.**

### See the translation in a running game

| Japanese original | Chinese copy |
| :---: | :---: |
| [![Japanese dialogue in an original Ren’Py scene](docs/showcase/game-ja.png)](docs/showcase/game-ja.png) | [![Chinese dialogue in the same scene after write-back](docs/showcase/game-zh.png)](docs/showcase/game-zh.png) |

The line about placing a red paper boat on the water appears in Chinese in the second screenshot. The narrator label “語り手” stays in Japanese. For this original Ren’Py scene, Local AI wrote nine manually supplied translations into a separate copy. Both screenshots come from the running games.

In a separate [test of *The Question*][results], a local model translated a batch and the tool wrote 119 of 140 candidate entries to a copy. That count measures entries written. It says nothing about translation accuracy.

<details>
<summary>More in development · Writing, video editing and translation review</summary>

- **[Quote earlier chats][reference].** Use Friday’s review for the dates and last year’s invitation for the tone. Automatic lookup stays within the current project. You can also select passages yourself.
- **[Combine answers into a draft][draft].** Collect paragraphs and tables, reorder them, check the original wording, edit a section and export Markdown. Record your next step to pick up tomorrow.
- **[Check related changes][reminder].** If a meeting moves to 16:30, check whether its 15-minute reminder should move to 16:15. Select the changes that apply. By default, they affect this instance only.
- **[Ask about a screenshot][vision].** Add a PNG or JPG with a vision-enabled local model. The image is available for one turn. Attach it again to revisit it.
- **[Use two images for one shot][frames].** MiniMax H3 uses them as the first and last frames in the order added. Try automatic sizing and sampling steps, preview the result, then inspect and save the workflow connections as a template.
- **[Trim or mute a clip][edit].** Select the result and request just the first three seconds or a silent copy. Save a new version with Python and PyAV in the ComfyUI environment. The original stays intact and no new generation is needed. You can also prepare a continuation from a paused frame.
- **[Work with more game formats][formats].** Read and write text in some Electron, TyranoScript, Ren’Py, Godot and Unreal games, or fill gaps in WOLF RPG Editor MTool tables. Support varies with resource format and packaging.
- **[Review translations and lettering][review].** Check choices, placeholders and terminology in RPG Maker MV/MZ copies. For missed text in images, add a box, retrieve a saved translation, preview the lettering and update just that page.

</details>

## Source and tests

For the installer version, use the [v1.0.12 source][tag]. [Build the installer][build] · [All releases][releases]

The default branch contains an older client. To try the development build, clone the branch below, then follow the [setup guide][guide] to enter the project directory and generate the configuration. The setup and maintenance guides are in Chinese.

```powershell
git clone --branch feat/settings-gallery-column https://github.com/luokow/Local-AI-Desktop.git
```

- The [maintenance guide][sop] covers each workspace. [Windows CI][ci] checks both UI languages, runs the [core tests][tests] and builds the WinUI client. The [installer workflow][installer] checks fresh installs, upgrades and launch.
- Optionally connect [local MemOS](docs/deploy-local-ai.md#8-可选功能) to give Codex tools for saving and retrieving memories across conversations via MCP.
- The source code is available under the [MIT License](LICENSE). Separately downloaded models and tools have their own licenses.

[download]: https://github.com/luokow/Local-AI-Desktop/releases/tag/v1.0.12
[install]: https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md
[setup]: https://github.com/luokow/Local-AI-Desktop/releases/download/v1.0.12/LocalAI-Setup-1.0.12.exe
[custom]: https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/README.md#自定义工作区
[first]: https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md#第一次使用
[mitool]: https://github.com/zyddnys/manga-image-translator
[translation]: https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/hanhua/README.md
[dev]: https://github.com/luokow/Local-AI-Desktop/tree/feat/settings-gallery-column
[results]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/game-release-validation-20261212.md
[reference]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#一条问题引用多段材料
[draft]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#把几轮回答合成当前稿
[reminder]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#更正前面的安排
[vision]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#改问题和附件
[frames]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/README.md#使用方式
[edit]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/tests/WorkspaceWindowProbe/video_natural.py
[formats]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/game-text-formats-20261211.md
[review]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/hanhua/README.md#本地翻译后的复核
[tag]: https://github.com/luokow/Local-AI-Desktop/tree/v1.0.12
[build]: https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md#从源码生成安装包
[releases]: https://github.com/luokow/Local-AI-Desktop/releases
[guide]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/docs/deploy-local-ai.md#3-克隆并生成配置
[sop]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/local-ai-maintenance-sop.md
[ci]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/.github/workflows/windows-ci.yml
[tests]: https://github.com/luokow/Local-AI-Desktop/tree/feat/settings-gallery-column/local-chat/tests/QwenLocalChat.Tests
[installer]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/.github/workflows/windows-installer.yml
