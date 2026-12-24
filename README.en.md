# ![Local AI](docs/showcase/local-ai.svg)

<p align="center">
  <strong>Writing · Video · Localization</strong>
</p>

<p align="center">
  <a href="https://github.com/luokow/Local-AI-Desktop/releases/tag/v1.0.12"><strong>Download v1.0.12</strong></a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="README.md">简体中文</a><br>
  <sub>Windows 11 24H2+ (x64) · Models not included</sub>
</p>

Local AI is an open-source Windows app for writers, filmmakers and translators. Draft fiction and refine prompts with a local model, turn a shot description into a video with ComfyUI, or translate games and comics into Simplified Chinese.

## Why Local AI

- **Free up memory for video.** Browse history without loading a model. When you generate a video, Local AI unloads the idle chat model by default, freeing up VRAM. You can return to the same conversation.
- **Reuse shot settings.** Save frame size, duration and sampling settings as a preset for each video model. Change the prompt or reference image for your next shot without editing ComfyUI nodes.
- **See translations in context.** Keep a glossary for each project. Local AI writes dialogue into supported games and typesets comic bubbles, so you can skip pasting each line by hand.

<details>
<summary>How Local AI fits alongside other tools</summary>

[Jan][jan] offers model downloads, chat and a local API across several operating systems. If you already have a GGUF model and work on Windows, Local AI lets you manage writing, video generation and localization in one window.

Use [ComfyUI][comfy] to build or debug a node graph. Local AI runs the configured workflow, manages shot settings and previews the result. It relies on [XUnity.AutoTranslator][xunity] to capture text during gameplay in Unity and [manga-image-translator][mitool] to remove and typeset text in comics.

</details>

<a id="ask-about-a-pdf"></a>

## Writing and document chat

Each chat keeps its own writing instructions. To draft two versions of a scene, attach the same character notes to two chats. Set **Instructions** in one chat to narrate from the bridge keeper’s perspective and in the other from a passenger’s. If a reply reaches the output limit, choose **Continue**. You can export the conversation as Markdown.

You can also ask follow-up questions about a text file or PDF. In this example, a local model finds two meeting points in a shoot plan and identifies the subject of the next shot.

<p align="center">
  <a href="docs/showcase/pdf-en.png"><img src="docs/showcase/pdf-en.png" width="530" alt="Local AI checks the meeting points for the original plan and the rain plan, then identifies the red paper boat and reflected lights in the 18:10 shot"></a>
</p>

<p align="center"><a href="docs/showcase/Blue-Hour.pdf">Open the Blue Hour sample PDF</a> · Qwen3.5 9B</p>

<a id="customize-your-workspaces"></a>
<details>
<summary>Reuse prompts and customize workspaces</summary>

Save writing instructions as a preset for other chats. For an occasional prompt, use **Settings → Shortcuts**. The “Read a paper” shortcut below asks for the research question, methods, limitations and page numbers. Click it to fill in the message box and edit the prompt before sending.

<p align="center">
  <a href="docs/screenshots/en/custom-shortcut.png"><img src="docs/screenshots/en/custom-shortcut.png" width="640" alt="Shortcut settings in Local AI 1.0.9 with a saved prompt for reading research papers"></a>
</p>

Set the title, artwork and background for each workspace. Hiding a workspace preserves its tasks and history. [Customization guide in Chinese][custom]

</details>

<a id="film-the-paper-boat"></a>

## Video creation

In chat, ask the model to add action and camera directions while keeping the characters and composition intact. Paste the prompt into **Video creation**, generate a clip and preview it in the app. You can also set storyboard images as the first and last frames and describe what happens in between.

The shot below follows the paper boat from the shoot plan at water level.

<p align="center">
  <a href="https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4"><img src="docs/showcase/paper-boat.gif" width="600" alt="A red paper boat drifts through reflected lights beneath a stone bridge at night. Click to download the silent MP4."></a>
</p>

<p align="center"><a href="https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4"><strong>Download silent MP4</strong></a> · MiniMax H3 · 5.17 s</p>

<details>
<summary>Shot description and generation settings</summary>

The original Chinese shot description asks for a low camera tracking a red paper boat across deep blue water, with moonlight and warm window reflections.

> 做个5秒的短片，横屏 16:9，夜晚安静的石桥下，一艘朱红色折纸小船在深蓝色水面上缓缓从左向右漂过。水面有柔和的月光波纹和远处暖金色窗灯倒影，小船始终清晰居中，镜头低机位缓慢平移跟随，纸张折痕与水波细节稳定，只有轻微流水和夜风环境声，无配乐。

The clip was generated directly in a local ComfyUI instance with the MiniMax H3 workflow bundled with 1.0.12. The quoted description is part of the prompt. The output has 124 frames at 672 × 384 and 24 fps. The standard KSampler used 10 steps and seed `2026121701`. The downloadable MP4 has no audio track. [H3 prompt guide in Chinese][video]

</details>

<a id="reuse-translations-and-fill-gaps"></a>

<a id="translate-comics-and-games"></a>

## Game and comic localization

**Game dialogue.** Add `アリス = 爱丽丝` to the task glossary to set a character’s name for this game. Queued tasks keep the glossary they had when submitted.

- **RPG Maker MV/MZ.** For games with unencrypted text data, Local AI extracts Japanese dialogue and writes the translation to a separate Chinese-language copy. Resume an interrupted job with the translations you already have.
- **Unity.** Local AI reuses existing Simplified Chinese entries and translates new lines captured by XUnity as you play. Use a copy of the game because the tools install plugins and may modify resources in the selected folder. Compatibility depends on the resource format and text controls.

<details>
<summary>Game glossary and import options</summary>

In **Game translation → More → Edit this task’s glossary**, enter one `source = translation` pair per line or import a TXT, two-column CSV or JSON file.

<p align="center">
  <a href="docs/screenshots/en/game-glossary.png"><img src="docs/screenshots/en/game-glossary.png" width="480" alt="A task glossary in Local AI 1.0.9 with Chinese translations for a character, an item and a place"></a>
</p>

</details>

**Comic lettering.** Detect dialogue, erase the original text and typeset the translation. After an edit, you can typeset just the pages with changed translations.

| Japanese original | Simplified Chinese |
| :---: | :---: |
| [![Original Japanese page from Moonlit Post](docs/showcase/comic-ja.png)](docs/showcase/comic-ja.png) | [![The same three speech bubbles with Simplified Chinese lettering](docs/showcase/comic-zh.png)](docs/showcase/comic-zh.png) |

*Moonlit Post* illustrates recognition and lettering. The tools configured for 1.0.13.6 detected three lines of dialogue. A human supplied the Chinese translations, and manga-image-translator removed the Japanese text and typeset the new lines.

<a id="start-your-first-chat"></a>

## Quick start

Run the [Local AI 1.0.12 installer][setup] and open the app from the Start menu. The installer is in Simplified Chinese. For an English interface, open **设置 → 通用 → 界面语言** (Settings → General → Interface language), select **English**, then restart the app. Some labels in 1.0.12 still appear in Chinese.

Set up the workspaces you need.

- **Chat.** The installer includes the llama.cpp CPU engine. Download a compatible model and put it in a folder containing just one GGUF file. Under **Settings → Text models**, expand **Profiles, model files & service**, click **Choose or change folder** and select that folder. Return to chat and send your first message.
- **Video creation.** The MiniMax H3 workflow is included. Install ComfyUI, the required nodes and a compatible video model separately.
- **Localization.** Configure Python and choose a local translation model or a cloud provider. Images require [manga-image-translator][mitool]. Unity jobs may download plugins on first use.

**Data and privacy.** Chat runs on your PC. A fresh installation stores conversations and settings in `%LOCALAPPDATA%\Local AI`. Long-term memory and additional chat logs are off by default. **Cloud translation sends the source text and task glossary to the provider you select.**

[Installation and upgrades (Chinese)][install] · [Translation tools and compatibility (Chinese)][translation] · [Releases][releases]

<a id="using-local-ai-on-a-laptop"></a>
<details>
<summary>Memory and display settings for laptops</summary>

Under **Settings → Text models**, expand **Profiles, model files & service** and choose **Release model** to free memory without closing the app. With a GPU backend, you can reduce **GPU layers** or the **Context window**, save and restart the model.

In a narrow window, the sidebar collapses to icons. Use the history button to reopen recent chats.

</details>

<a id="new-in-development"></a>

<a id="source-and-tests"></a>

## Development

These features are on the [development branch][dev]. **The 1.0.12 installer does not include them.** The linked guides are in Chinese.

- [Assemble a draft][draft] from multiple replies, rearrange passages, edit a single section and export just the manuscript.
- [Revise a multi-shot video][frames] by locating the moment that needs work and requesting a retake of that shot.
- [Review game and comic translations][review] by checking choices and terminology, adding missed text regions and previewing a page before writing it back.

<details>
<summary>Development preview · Ren’Py dialogue</summary>

| Japanese original | Chinese copy |
| :---: | :---: |
| [![Japanese narration in an original paper boat scene](docs/showcase/game-ja.png)](docs/showcase/game-ja.png) | [![Chinese dialogue in the same scene. The narrator label remains in Japanese.](docs/showcase/game-zh.png)](docs/showcase/game-zh.png) |

Local AI wrote a manually translated script into a copy of this original demo scene. Both screenshots come from the running games. The narrator label “語り手” remains in Japanese. [Supported resource formats][formats]

</details>

To reproduce the installer, use the [v1.0.12 source][tag] and [build instructions][build]. The default branch contains older client code. For development, clone the branch below, then continue from `cd Local-AI-Desktop` in [section 3 of the setup guide][guide].

```powershell
git clone --branch feat/settings-gallery-column https://github.com/luokow/Local-AI-Desktop.git
```

[Testing and maintenance][sop] · [Report an issue][issues]

The source code is available under the [MIT license](LICENSE). Models and third-party tools have their own licenses.

[setup]: https://github.com/luokow/Local-AI-Desktop/releases/download/v1.0.12/LocalAI-Setup-1.0.12.exe
[install]: https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md
[custom]: https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/README.md#自定义工作区
[video]: https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/minimax-h3-prompt-guide.md
[translation]: https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/hanhua/README.md
[mitool]: https://github.com/zyddnys/manga-image-translator
[dev]: https://github.com/luokow/Local-AI-Desktop/tree/feat/settings-gallery-column
[draft]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#把几轮回答合成当前稿
[frames]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/README.md#使用方式
[review]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/hanhua/README.md#本地翻译后的复核
[formats]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/game-text-formats-20261211.md
[tag]: https://github.com/luokow/Local-AI-Desktop/tree/v1.0.12
[build]: https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md#从源码生成安装包
[guide]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/docs/deploy-local-ai.md#3-克隆并生成配置
[sop]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/local-ai-maintenance-sop.md
[issues]: https://github.com/luokow/Local-AI-Desktop/issues
[releases]: https://github.com/luokow/Local-AI-Desktop/releases
[jan]: https://github.com/janhq/jan#features
[comfy]: https://github.com/Comfy-Org/ComfyUI
[xunity]: https://github.com/bbepis/XUnity.AutoTranslator#text-frameworks
