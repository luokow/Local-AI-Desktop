<p align="center">
  <img src="docs/showcase/app-icon.png" width="124" alt="Local AI">
</p>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> &nbsp;|&nbsp;
  <a href="https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/README.md">Docs</a> ·
  <a href="https://github.com/luokow/Local-AI-Desktop/releases">Releases</a> ·
  <a href="https://github.com/luokow/Local-AI-Desktop/issues">Issues</a>
</p>

<p align="center">
  <a href="https://github.com/luokow/Local-AI-Desktop/releases/tag/v1.0.12"><img src="docs/showcase/release.svg" alt="Release v1.0.12"></a>
  <a href="#quick-start"><img src="docs/showcase/platform.svg" alt="Windows 11 24H2+"></a>
  <a href="LICENSE"><img src="docs/showcase/license.svg" alt="MIT license"></a>
</p>

# Local AI

Local AI is an open-source Windows app. Use local models to write, read documents, make short films and translate games and comics into Simplified Chinese.

**[Download][version]** · **[Quick start](#quick-start)** · [Why Local AI](#why-local-ai)<br>
<sub>Installer v1.0.12 · <a href="#development">Preview screenshots v1.0.14.81</a></sub>

<a id="视频创作"></a>
<a id="video-creation"></a>

## <img src="docs/showcase/cinema.png" width="25" alt=""> Video creation

Pick a first frame, then describe the action and camera movement.

<p align="center">
  <a href="docs/showcase/shot-en.png"><img src="docs/showcase/shot-en.png" width="960" alt="Video workspace in English showing a cat at sunset as the first frame, with a new tracking shot drafted alongside it"></a>
</p>

<p align="center"><strong>A Cat by the Sea</strong> · 30 seconds · MiniMax H3</p>

<p align="center">
  <a href="docs/showcase/cat-courtyard.png"><img src="docs/showcase/cat-courtyard.png" width="32%" alt="A tabby pauses on a path outside the house"></a>
  <a href="docs/showcase/cat-crossing.png"><img src="docs/showcase/cat-crossing.png" width="32%" alt="The cat crosses the street"></a>
  <a href="docs/showcase/cat-sunset.png"><img src="docs/showcase/cat-sunset.png" width="32%" alt="The cat reaches the sea at sunset"></a>
</p>

The revised film replaces the opening shot and keeps the street crossing and sunset. The draft above uses the last still as the starting frame for a new tracking shot.

<a id="把纸船拍成短片"></a>
<a id="film-the-paper-boat"></a>
<details>
<summary>Paper Boat · Clip and settings for 1.0.12</summary>

<p align="center">
  <a href="https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4"><img src="docs/showcase/paper-boat.gif" width="600" alt="A red paper boat drifts through reflections beneath a bridge. Click to download the silent MP4."></a>
</p>

<p align="center"><a href="https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4"><strong>Download silent MP4</strong></a> · MiniMax H3 · 5.17 s</p>

The Chinese shot description calls for a low camera tracking the boat across deep blue water.

> 做个5秒的短片，横屏 16:9，夜晚安静的石桥下，一艘朱红色折纸小船在深蓝色水面上缓缓从左向右漂过。水面有柔和的月光波纹和远处暖金色窗灯倒影，小船始终清晰居中，镜头低机位缓慢平移跟随，纸张折痕与水波细节稳定，只有轻微流水和夜风环境声，无配乐。

The clip was generated directly in a local ComfyUI instance with the MiniMax H3 workflow bundled with 1.0.12. The quoted description is part of the prompt. The output has 124 frames at 672 × 384 and 24 fps. The standard KSampler used 10 steps and seed `2026121701`. The downloadable MP4 has no audio track. [H3 prompt guide in Chinese][video]

</details>

<a id="用一份-pdf-试试追问"></a>
<a id="ask-about-a-pdf"></a>
<a id="写作与资料问答"></a>
<a id="writing-and-document-chat"></a>

## <img src="docs/showcase/folio.png" width="25" alt=""> Writing and Q&A

Attach [Blue Hour](docs/showcase/Blue-Hour.pdf) and ask where to meet on Saturday if it rains. Ask what to photograph at 18:10 in the original plan. Qwen3.5 9B finds the red paper boat and the lights reflected under the bridge.

<p align="center">
  <a href="docs/showcase/reading-en.png"><img src="docs/showcase/reading-en.png" width="780" alt="Two questions about the same PDF. The first answer distinguishes the original and rainy-day plans. The follow-up identifies the red paper boat."></a>
</p>

To write the same scene from two perspectives, attach the character notes to two chats. Set **Instructions** for the bridge keeper in one and the passenger in the other. Each chat keeps its own instructions.

<a id="自定义工作区"></a>
<a id="customize-your-workspaces"></a>

**Chat home.** Select a screenshot to see each theme at full size.

<p align="center">
  <a href="docs/showcase/home-orbit-en.png"><img src="docs/showcase/home-orbit-en.png" width="32%" alt="Chat home with a planet illustration and an indigo theme"></a>
  <a href="docs/showcase/home-folio-en.png"><img src="docs/showcase/home-folio-en.png" width="32%" alt="Chat home with an open sketchbook on ivory paper"></a>
  <a href="docs/showcase/home-cinema-en.png"><img src="docs/showcase/home-cinema-en.png" width="32%" alt="Chat home with a film projector on a charcoal background"></a>
</p>

<details>
<summary>Prompts, continuations and export</summary>

Choose a title, illustration and background for each workspace. Save prompts under **Settings → Shortcuts** and pick one from the home screen to edit before sending. If a reply reaches the output limit, choose **Continue**. Export the conversation as Markdown when you finish. [Customization guide in Chinese][custom]

</details>

<a id="汉化时如何减少返工"></a>
<a id="reuse-translations-and-fill-gaps"></a>
<a id="给漫画和游戏配上中文"></a>
<a id="translate-comics-and-games"></a>
<a id="游戏与漫画汉化"></a>
<a id="game-and-comic-localization"></a>

## <img src="docs/showcase/orbit.png" width="25" alt=""> Game & comic translation

**Comic lettering.** Detect dialogue, erase the original text and fit translations into speech bubbles. In the preview build, select a bubble to check the original line and edit its translation in context.

<p align="center">
  <a href="docs/showcase/comic-review.png"><img src="docs/showcase/comic-review.png" width="960" alt="Image review in Chinese. The third bubble in Moonlit Post is selected, with its Japanese text and Chinese translation shown side by side."></a>
</p>

[Moonlit Post in Japanese](docs/showcase/comic-ja.png) · [Chinese edition](docs/showcase/comic-zh.png)

The tools configured for 1.0.13.6 detected three lines of dialogue. A human supplied the translations. [manga-image-translator][mitool] erased the Japanese text and typeset the Chinese lines.

**Game dialogue.** Keep character and item names consistent with a glossary for each game. For RPG Maker MV/MZ games with unencrypted text, write the translation to a separate copy. Unity games can reuse existing Chinese entries and translate new lines during play.

| Japanese original | Chinese copy |
| :---: | :---: |
| [![Japanese narration in an original paper boat scene](docs/showcase/game-ja.png)](docs/showcase/game-ja.png) | [![Chinese dialogue in the same scene. The narrator label remains in Japanese.](docs/showcase/game-zh.png)](docs/showcase/game-zh.png) |

Both screenshots come from an original Ren’Py demo. The development build wrote a human translation into a copy of the game. The narrator label “語り手” remains in Japanese.

<details>
<summary>Task glossary and game compatibility</summary>

In **Game translation → More → Edit this task’s glossary**, enter a line such as `アリス = 爱丽丝` or import TXT, two-column CSV or JSON. Queued tasks keep the glossary they had when submitted.

Unity text capture uses [XUnity.AutoTranslator][xunity]. Work on a copy of the game because the tools install plugins and may modify resources in the selected folder. Compatibility depends on the resource format and text controls. [Supported resource formats][formats] · [Localization guide in Chinese][translation]

</details>

<a id="为什么选择-local-ai"></a>

## Why Local AI

| Use case | How Local AI helps |
| --- | --- |
| GPU memory | Browse history without loading a model. Starting video generation unloads the idle chat model by default to free VRAM. |
| Test shots | Save dimensions, duration and sampling settings per model. Change only the description or reference image for the next shot. |
| Translation | Reuse a glossary, write dialogue back to supported games and repeat lettering only on the comic pages you changed. |

**Choosing a tool**

- **Local chat.** Consider [Jan][jan] for cross-platform chat, model downloads or serving a local API. If you have a GGUF model and want to move from writing to filming or localization, you can switch workspaces in the same Local AI window.
- **Video.** Use [ComfyUI][comfy] to build and debug node graphs. Once the workflow is ready, submit shots, reuse settings and preview clips in Local AI.

<a id="开始第一次对话"></a>
<a id="start-your-first-chat"></a>

<a id="快速开始"></a>

## Quick start

**Windows 11 24H2 or later · x64**

Run the [Local AI 1.0.12 installer][setup] and open the app from the Start menu. The installer is in Simplified Chinese. For English, open **设置 → 通用 → 界面语言**, choose **English** and restart the app. Some labels and the image review window still appear in Chinese.

Download models separately for the workspaces you need.

- **Chat.** The installer includes the llama.cpp CPU engine. Put a compatible model in a folder containing just one GGUF file. Under **Settings → Text models**, expand **Profiles, model files & service**, click **Choose or change folder** and select that folder. Return to chat and send your first message.
- **Video creation.** The MiniMax H3 workflow is included. Install ComfyUI, the required nodes and a compatible video model separately. Start with text or specify the first and last frames.
- **Localization.** Configure Python and choose a local translation model or cloud provider. Images require [manga-image-translator][mitool]. Unity jobs may download plugins on first use. Select a copy of the game.

**Data and privacy.** Chat runs on your PC. A fresh installation stores conversations and settings in `%LOCALAPPDATA%\Local AI`. Long-term memory and additional chat logs are off by default. **Cloud translation sends the source text and task glossary to the provider you select.**

<a id="在笔记本上使用"></a>
<a id="using-local-ai-on-a-laptop"></a>
<details>
<summary>Free memory and adjust GPU usage</summary>

Under **Settings → Text models**, expand **Profiles, model files & service** and choose **Release model** to free memory without closing the app. With a GPU backend, reduce the GPU layers or context window, save and restart the model.

[Installation and upgrades in Chinese][install]

</details>

<a id="开发版新功能"></a>
<a id="new-in-development"></a>
<a id="源码与测试"></a>
<a id="source-and-tests"></a>

<a id="开发版与源码"></a>

## Development

On the [development branch][dev], you can [assemble a draft from multiple replies][draft], [retake one shot of a film][frames] or [review game and comic translations line by line][review]. **The 1.0.12 installer does not include these features.** The linked guides are in Chinese.

Development build 1.0.14.113 lets you [add API connections](local-chat/docs/chat-api.md#给不同工作区添加连接) separately for chat, images, video and translation. You can still use local models. Continue from the home page to open a new draft and keep the original. Opening a draft sends no generation request. The instructions above cover the public 1.0.12 installer.

To build the public release, use the [v1.0.12 source][tag] and [build instructions][build]. The default branch contains older client code. For development, clone the branch below, then continue from `cd Local-AI-Desktop` in [section 3 of the setup guide][guide].

```powershell
git clone --branch feat/settings-gallery-column https://github.com/luokow/Local-AI-Desktop.git
```

[Testing and maintenance][sop] · [Report an issue](https://github.com/luokow/Local-AI-Desktop/issues)

The source code is available under the [MIT license](LICENSE). Models and third-party tools have their own licenses.

[version]: https://github.com/luokow/Local-AI-Desktop/releases/tag/v1.0.12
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
[jan]: https://github.com/janhq/jan#features
[comfy]: https://github.com/Comfy-Org/ComfyUI
[xunity]: https://github.com/bbepis/XUnity.AutoTranslator#text-frameworks
