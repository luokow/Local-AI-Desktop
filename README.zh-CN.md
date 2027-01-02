<p align="center">
  <img src="docs/showcase/app-icon.png" width="124" alt="Local AI">
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong> &nbsp;|&nbsp;
  <a href="docs/workflows.zh-CN.md">图文教程</a> ·
  <a href="https://github.com/luokow/Local-AI-Desktop/releases">版本</a> ·
  <a href="https://github.com/luokow/Local-AI-Desktop/issues">反馈</a>
</p>

<p align="center">
  <a href="https://github.com/luokow/Local-AI-Desktop/releases/tag/v1.0.12"><img src="docs/showcase/release.svg" alt="正式版 v1.0.12"></a>
  <a href="#快速开始"><img src="docs/showcase/platform.svg" alt="Windows 11 24H2+"></a>
  <a href="LICENSE"><img src="docs/showcase/license.svg" alt="MIT 许可"></a>
</p>

# Local AI

在 Windows 上写稿、画图、做视频，或给游戏、漫画和字幕配上中文。四个工作区可以分别选择本机模型或 API 服务。

**[下载正式版 1.0.12][version]** · [安装与入门](#快速开始)<br>
**[开发版图文教程](docs/workflows.zh-CN.md)** · [获取源码](#开发版与源码)

> 下方红帆船示例使用开发版 **1.0.14.193**。公开安装包 1.0.12 尚未包含生图工作区、分工作区的 API 连接和全库备份。

## 把回答里的一句话画成水彩

1. [选中描写灯塔和红帆船的那一句](docs/workflows.zh-CN.md#image)，点 **转为生图草稿**。其余回答和还没发出去的话留在原对话里。
2. 检查提示词、画幅和模型，点 **生成图片**。下图是 Qwen Image 2.1 在本机画出的水彩。

[![生图工作区显示落日下的灯塔与红帆船，右侧可圈选修正、画下一张或将成图用作视频首帧](docs/showcase/lighthouse-watercolor-zh.png)](docs/showcase/lighthouse-watercolor-zh.png)

3. 想改帆的颜色，点 [**圈选修正**](docs/workflows.zh-CN.md#edit)。想让船动起来，点 [**视频首帧**](docs/workflows.zh-CN.md#video)，在新稿里写动作和运镜。要接着写原来的故事，点 [**更多 → 回原对话**](docs/workflows.zh-CN.md#drafts)。

[配置模型与 API](docs/workflows.zh-CN.md#setup) · [组稿与查资料](docs/workflows.zh-CN.md#writing) · [校对译文与字幕](docs/workflows.zh-CN.md#translation) · [打包作品与恢复备份](docs/workflows.zh-CN.md#backup)

<a id="视频创作"></a>

## <img src="docs/showcase/cinema.png" width="25" alt=""> 视频创作

选一张图作为首帧，预览构图，再写下角色的动作和镜头的移动方式。[从画组排分镜，或只重拍一镜](docs/workflows.zh-CN.md#video)

<sub>下方小猫视频稿、资料问答、三套首页主题和漫画复核窗口均截自预览版 1.0.14.81。</sub>

<p align="center">
  <a href="docs/showcase/shot-zh.png"><img src="docs/showcase/shot-zh.png" width="960" alt="放映主题下的视频工作区，左侧预览海边的小猫，右侧设置首帧图生视频并编辑跟拍草稿"></a>
</p>

<p align="center"><strong>小猫去看海</strong> · 30 秒 · MiniMax H3</p>

<p align="center">
  <a href="docs/showcase/cat-courtyard.png"><img src="docs/showcase/cat-courtyard.png" width="32%" alt="小猫走出家门，在院子里的石板路上回头"></a>
  <a href="docs/showcase/cat-crossing.png"><img src="docs/showcase/cat-crossing.png" width="32%" alt="小猫从斑马线上穿过街道"></a>
  <a href="docs/showcase/cat-sunset.png"><img src="docs/showcase/cat-sunset.png" width="32%" alt="小猫走到海边，身后是落日"></a>
</p>

修订短片时，只重拍了小猫出门的镜头，过街和看海的画面沿用原片。上方工作区以最后一张剧照为首帧，展示新镜头的草稿。

<a id="把纸船拍成短片"></a>
<details>
<summary>《红纸船》样片与参数 · 1.0.12</summary>

<p align="center">
  <a href="https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4"><img src="docs/showcase/paper-boat.gif" width="600" alt="一艘红纸船漂过桥下的灯光倒影，点击下载静音 MP4"></a>
</p>

<p align="center"><a href="https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4"><strong>下载静音短片 · MP4</strong></a> · MiniMax H3 · 5.17 秒</p>

> 做个5秒的短片，横屏 16:9，夜晚安静的石桥下，一艘朱红色折纸小船在深蓝色水面上缓缓从左向右漂过。水面有柔和的月光波纹和远处暖金色窗灯倒影，小船始终清晰居中，镜头低机位缓慢平移跟随，纸张折痕与水波细节稳定，只有轻微流水和夜风环境声，无配乐。

样片在本机 ComfyUI 中直接运行 1.0.12 随附的 MiniMax H3 工作流生成。上文为提示词中的中文分镜描述。实际输出为 672 × 384，24 帧/秒，共 124 帧。使用标准 KSampler，10 步，种子 `2026121701`。下载版移除了音轨。[H3 提示词指南][video]

</details>

<a id="用一份-pdf-试试追问"></a>
<a id="写作与资料问答"></a>

## <img src="docs/showcase/folio.png" width="25" alt=""> 写作与资料问答

把[《河畔摄影小记》](docs/showcase/Blue-Hour.pdf)附在对话里，先问晴天和雨天分别在哪儿集合，再追问 18:10 要拍什么。Qwen3.5 9B 从原计划里找到了红纸船和桥下的灯光倒影。

<p align="center">
  <a href="docs/showcase/reading-zh.png"><img src="docs/showcase/reading-zh.png" width="780" alt="纸墨主题下的两轮 PDF 问答。晴天 17:40 在柳桥东侧集合，雨天 18:00 在玻璃温室北门集合，18:10 拍红纸船和灯光倒影"></a>
</p>

写同一场戏时，可以给两段对话附上相同的人物设定，用 **对话 → 指令** 分别指定守桥人和船客的视角。每段对话单独保存写作要求。[挑选段落、编排章节和导出稿件](docs/workflows.zh-CN.md#writing)

<a id="自定义工作区"></a>

**对话首页**　星夜、纸墨与放映主题

<p align="center">
  <a href="docs/showcase/home-orbit-zh.png"><img src="docs/showcase/home-orbit-zh.png" width="32%" alt="星夜主题的对话首页，靛蓝色背景上方是行星"></a>
  <a href="docs/showcase/home-folio-zh.png"><img src="docs/showcase/home-folio-zh.png" width="32%" alt="纸墨主题的对话首页，米色背景上方是手绘书本"></a>
  <a href="docs/showcase/home-cinema-zh.png"><img src="docs/showcase/home-cinema-zh.png" width="32%" alt="放映主题的对话首页，深灰色背景上方是电影放映机"></a>
</p>

<details>
<summary>提示词、续写与导出</summary>

每个工作区可以单独设置标题、题图和背景。在 **设置 → 快捷模块** 保存常用提示词，再从首页点选，发送前仍可修改。回复达到输出上限时可点 **继续**，整段对话可导出为 Markdown。[自定义工作区][custom]

</details>

<a id="汉化时如何减少返工"></a>
<a id="给漫画和游戏配上中文"></a>
<a id="游戏与漫画汉化"></a>

## <img src="docs/showcase/orbit.png" width="25" alt=""> 游戏与漫画汉化

**漫画嵌字**　识别对白、擦除原字，把译文排进气泡。预览版支持点选画面中的文字框，对照原文修改译文，再检查整页效果。[查看逐句校对、文档翻译和整轨字幕操作](docs/workflows.zh-CN.md#translation)

<p align="center">
  <a href="docs/showcase/comic-review.png"><img src="docs/showcase/comic-review.png" width="960" alt="星夜主题的图片复核窗口，左侧漫画中选中第三处对白，右侧显示原文「帰りも明るい」和译文「归途也亮」"></a>
</p>

[《月夜邮局》日文原页](docs/showcase/comic-ja.png) · [简体中文成品](docs/showcase/comic-zh.png)

这页的三处对白由 1.0.13.6 配套工具识别。译文由人工提供，[manga-image-translator][mitool] 负责擦字和嵌字。

**游戏对白**　为每部作品单独设定角色和道具译名。RPG Maker MV/MZ 游戏的文本未加密时，可将译文写入独立副本。Unity 游戏可复用已有的简中条目，在游玩时补译新台词。

| 日文原版 | 中文副本 |
| :---: | :---: |
| [![纸船场景中的日文旁白](docs/showcase/game-ja.png)](docs/showcase/game-ja.png) | [![同一场景在中文副本中的对白，说话人标签保留日文](docs/showcase/game-zh.png)](docs/showcase/game-zh.png) |

上图是 Ren’Py 演示游戏的同一场景。开发版将人工译表写入游戏副本，说话人标签「語り手」仍为日文。

<details>
<summary>术语表与游戏兼容性</summary>

在 **游戏汉化 → 更多 → 编辑本任务术语表** 中填写 `アリス = 爱丽丝`，或导入 TXT、两列 CSV 或 JSON 文件。已排队的任务沿用提交时的术语表。

Unity 实时取词依赖 [XUnity.AutoTranslator][xunity]。插件和部分资源会写入所选目录，建议使用游戏副本。兼容性取决于资源格式和文字控件。[支持的资源格式][formats] · [汉化说明][translation]

</details>

## 为什么选择 Local AI

| 场景 | Local AI 的优势 |
| --- | --- |
| GPU 显存 | 查看历史无需加载模型。从写稿切换到生成视频时，默认释放空闲的聊天模型，腾出显存。 |
| 镜头试拍 | 把画幅、时长和采样参数存为预设。用同一模型拍下一镜时，只换描述或参考图即可。 |
| 译文复核 | 按作品复用术语，把译文写回支持的游戏。校对漫画后，只需给改动过的页面重新嵌字。 |

**工具选择**

- **本地对话**　需要跨平台聊天、下载模型或提供本地 API，可以考虑 [Jan][jan]。已有 GGUF 模型，想在写稿后直接试拍或汉化，可以在 Local AI 的同一窗口切换工作区。
- **视频生成**　搭建和调试节点图用 [ComfyUI][comfy]。工作流配置好以后，Local AI 可以直接提交镜头、复用参数和预览成片。

<a id="开始第一次对话"></a>

## 快速开始

**正式版 1.0.12 · Windows 11 24H2 或更高版本 · x64**

运行 [Local AI 1.0.12 安装程序][setup]，从开始菜单打开应用。模型需另行下载，按需配置以下工作区。

- **对话**　安装包自带 llama.cpp 的 CPU 推理引擎。把兼容模型放在单独的文件夹里，确保其中只有一个 GGUF 文件。在 **设置 → 文本模型** 展开 **档案、模型文件与服务**，点 **选择或更换目录** 导入该文件夹，再回到对话发送消息。
- **视频创作**　安装包包含 MiniMax H3 工作流。另行安装 ComfyUI、所需节点和视频模型。可以从文字开始，也可以指定首尾帧。
- **汉化**　配置 Python，选择本机翻译模型或云端服务。图片另需 [manga-image-translator][mitool]。Unity 首次使用可能需要下载插件，请选择游戏副本。

**数据与隐私**　1.0.12 的对话在本机处理。新安装默认把会话和设置保存在 `%LOCALAPPDATA%\Local AI`，长期记忆和额外聊天日志默认关闭。**使用云端汉化时，待译文本和任务术语会发送给所选服务。**

<a id="在笔记本上使用"></a>
<details>
<summary>内存管理与界面语言</summary>

在 **设置 → 文本模型 → 档案、模型文件与服务** 中点 **释放模型**，无需关闭应用即可腾出内存。使用 GPU 后端时，可降低 GPU 层数或缩小上下文窗口，保存后重启模型。

在 **设置 → 通用 → 界面语言** 选择 English，重新打开应用即可切换语言。[安装与升级][install]

</details>

<a id="开发版新功能"></a>
<a id="源码与测试"></a>

## 开发版与源码

新版客户端在[开发分支][dev]。下列命令获取该分支的最新源码。构建文中版本时，准备项目指定的 .NET 10 SDK、Windows SDK 10.0.26100 和 Inno Setup 6.7 或更高的 6.x 版本。[构建步骤与依赖][devbuild]

```powershell
git clone --branch feat/settings-gallery-column https://github.com/luokow/Local-AI-Desktop.git
cd Local-AI-Desktop
.\local-chat\tools\build-release-installer.ps1
```

安装后按[图文教程](docs/workflows.zh-CN.md#setup)配置所需模型。使用外部服务前，先看[各工作区会发送哪些文字、图片和参考素材][api]。使用本机模型时可以先查看历史，发起生成时再加载模型。

复现正式版请使用 [v1.0.12 源码][tag]和[当时的构建说明][build]。默认分支 `main` 的客户端代码早于该正式版。

[多轮回答组稿][draft] · [单镜头重拍][frames] · [译文复核][review]

[测试与维护][sop] · [反馈问题](https://github.com/luokow/Local-AI-Desktop/issues)

项目源码采用 [MIT 许可](LICENSE)。模型及第三方工具遵循各自的许可。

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
[devbuild]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/windows-installer.md#从源码生成安装包
[api]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-api.md
[sop]: https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/local-ai-maintenance-sop.md
[jan]: https://github.com/janhq/jan#features
[comfy]: https://github.com/Comfy-Org/ComfyUI
[xunity]: https://github.com/bbepis/XUnity.AutoTranslator#text-frameworks
