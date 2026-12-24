# ![Local AI](docs/showcase/local-ai.svg)

<p align="center">
  <strong>写作与资料问答 · 视频生成 · 游戏与漫画汉化</strong>
</p>

<p align="center">
  <a href="https://github.com/luokow/Local-AI-Desktop/releases/tag/v1.0.12"><strong>下载 Windows 版 1.0.12</strong></a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="README.en.md">English</a><br>
  <sub>Windows 11 24H2 及以上 · x64 · 模型需另行下载</sub>
</p>

Local AI 是一款面向创作者的开源 Windows 桌面应用。你可以用本机模型续写小说、打磨提示词，调用 ComfyUI 把分镜做成短片，也可以为游戏和漫画制作简体中文版。

## 为什么选择 Local AI

- **按需加载和释放模型**　查看历史无需加载模型。从写分镜切换到生成视频时，Local AI 默认会释放空闲的聊天模型，腾出显存。回到对话就能接着写。
- **复用镜头设置**　把画幅、时长和采样参数存成预设。用同一模型试拍下一镜时，只需改描述或换参考图，无需逐个调整 ComfyUI 节点。
- **把译文写回作品**　为每部作品单独指定人物和道具的译名。Local AI 可将对白写入支持的游戏，或排进漫画气泡，省去逐句复制和手工排版。

<details>
<summary>如何在 Local AI 和其他工具之间选择</summary>

如果主要需求是跨平台聊天、下载模型或为其他应用提供本地 API，可以考虑 [Jan][jan]。如果已有 GGUF 模型，想在 Windows 上兼顾写作、试拍和汉化，Local AI 把三类任务放在同一个窗口中。

需要搭建或调试节点图时，直接使用 [ComfyUI][comfy]。Local AI 调用配置好的工作流，负责提交镜头、管理参数和预览成片。Unity 游戏中的实时取词依赖 [XUnity.AutoTranslator][xunity]，漫画擦字和排版依赖 [manga-image-translator][mitool]。

</details>

<a id="用一份-pdf-试试追问"></a>

## 写作与资料问答

试写同一场戏时，可以在两段对话中附上同一份人物设定，再通过 **对话 → 指令** 分别指定守桥人和船客的视角。每段对话都保存自己的写作要求，续写时无需重复交代。回复达到输出上限后可点 **继续**，也可以将完整对话导出为 Markdown。

通过 **附件** 加入文本或 PDF 后，可以围绕同一份资料追问。下图中，本机模型先区分晴雨两套集合方案，再从原计划里找到 18:10 要拍的镜头。

<p align="center">
  <a href="docs/showcase/pdf-zh.png"><img src="docs/showcase/pdf-zh.png" width="720" alt="Local AI 读取拍摄计划，分别列出晴天和雨天的集合时间与地点，再回答 18:10 拍红纸船和桥下的灯光倒影"></a>
</p>

<p align="center"><a href="docs/showcase/Blue-Hour.pdf">查看示例 PDF《河畔摄影小记》</a> · Qwen3.5 9B</p>

<a id="自定义工作区"></a>
<details>
<summary>复用提示词与自定义工作区</summary>

把写作要求保存为 **指令预设**，就能在其他会话中沿用。只想在提问时插入一段文字，可以在 **设置 → 快捷模块** 中保存常用提示词。比如下图的「读论文」，点击后会把研究问题、方法、局限和页码的提问填入输入框，发送前仍可编辑。

<p align="center">
  <a href="docs/screenshots/custom-shortcut.png"><img src="docs/screenshots/custom-shortcut.png" width="640" alt="Local AI 1.0.9 的快捷模块设置，读论文模块保存了提取研究问题、方法、局限和页码的提示词"></a>
</p>

每个工作区可单独设置标题、题图和背景。隐藏工作区仍会保留任务与历史。[自定义指南][custom]

</details>

<a id="把纸船拍成短片"></a>

## 视频创作

在对话中打磨视频提示词时，可以要求模型保留人物和构图，只补充动作与运镜。将描述填入 **视频创作**，生成后即可预览。已有分镜图时，也可以指定首帧和尾帧，描述两帧之间的动作。

下面的镜头取材于拍摄计划中的红纸船，采用低机位跟拍。

<p align="center">
  <a href="https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4"><img src="docs/showcase/paper-boat.gif" width="600" alt="夜色中，一艘红纸船漂过石桥下的灯光倒影。点击下载静音 MP4"></a>
</p>

<p align="center"><a href="https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4"><strong>下载静音短片 · MP4</strong></a> · MiniMax H3 · 5.17 秒</p>

<details>
<summary>查看分镜描述与生成参数</summary>

> 做个5秒的短片，横屏 16:9，夜晚安静的石桥下，一艘朱红色折纸小船在深蓝色水面上缓缓从左向右漂过。水面有柔和的月光波纹和远处暖金色窗灯倒影，小船始终清晰居中，镜头低机位缓慢平移跟随，纸张折痕与水波细节稳定，只有轻微流水和夜风环境声，无配乐。

样片在本机 ComfyUI 中直接运行 1.0.12 随附的 MiniMax H3 工作流生成。上文为提示词中的中文分镜描述。实际输出为 672 × 384，24 帧/秒，共 124 帧。使用标准 KSampler，10 步，种子 `2026121701`。下载版移除了音轨。[H3 提示词指南][video]

</details>

<a id="汉化时如何减少返工"></a>

<a id="给漫画和游戏配上中文"></a>

## 游戏与漫画汉化

**游戏对白**　在任务术语表中填入 `アリス = 爱丽丝`，即可为当前作品指定译名。修改词表不会影响已排队的任务。

- **RPG Maker MV/MZ**　游戏文本未加密时，Local AI 可提取日文对白，将译文写入独立的中文副本。中断后可以继续，复用已有译文。
- **Unity**　优先复用游戏已有的简中条目，游玩时补译 XUnity 捕获的新台词。插件和部分资源会写入所选目录，建议选用游戏副本。实际支持范围取决于资源格式和文字控件。

<details>
<summary>查看游戏术语表与导入方式</summary>

在 **游戏汉化 → 更多 → 编辑本任务术语表** 中，每行填写一组 `原文 = 译名`，或导入 TXT、两列 CSV 或 JSON 文件。

<p align="center">
  <a href="docs/screenshots/game-glossary.png"><img src="docs/screenshots/game-glossary.png" width="480" alt="Local AI 1.0.9 的游戏任务术语表，为角色、道具和地名指定简体中文译名"></a>
</p>

</details>

**漫画嵌字**　识别对白、擦除原字并重新排版。修改译文后，可以只对有变化的页面重新嵌字。

| 日文原页 | 简体中文嵌字 |
| :---: | :---: |
| [![原创漫画《月夜邮局》的日文原页](docs/showcase/comic-ja.png)](docs/showcase/comic-ja.png) | [![同一页的三处对白已替换为简体中文](docs/showcase/comic-zh.png)](docs/showcase/comic-zh.png) |

《月夜邮局》演示的是识别和排版。本机 1.0.13.6 配套工具识别出三处对白，中文译文由人工提供，manga-image-translator 负责擦字和嵌字。

<a id="开始第一次对话"></a>

## 快速开始

运行 [Local AI 1.0.12 安装程序][setup]，从开始菜单打开应用。按需准备以下组件。

- **对话**　安装包自带 llama.cpp 的 CPU 推理引擎。将兼容的 GGUF 模型放入单独的文件夹，确保其中只有一个 GGUF 文件。在 **设置 → 文本模型** 中展开 **档案、模型文件与服务**，点 **选择或更换目录** 导入该文件夹，然后回到对话发送消息。
- **视频创作**　安装包包含 MiniMax H3 工作流。另行安装 ComfyUI、所需节点和视频模型。
- **汉化**　配置 Python，选择本机翻译模型或云端服务。图片另需 [manga-image-translator][mitool]。Unity 首次使用可能需要下载插件。

**数据与隐私**　对话在本机处理。新安装默认将会话和设置保存在 `%LOCALAPPDATA%\Local AI`，长期记忆和额外的聊天日志默认关闭。**选择云端汉化时，待译文本和任务术语会发送给所选服务。**

[安装与升级][install] · [汉化工具与兼容说明][translation] · [发行记录][releases]

<a id="在笔记本上使用"></a>
<details>
<summary>笔记本上的内存管理与界面设置</summary>

在 **设置 → 文本模型 → 档案、模型文件与服务** 中点 **释放模型**，无需关闭应用即可腾出内存。使用 GPU 后端时，可降低 GPU 层数或缩小上下文窗口，保存后重启模型。

窄窗口会把侧栏收成图标，可从历史按钮打开最近的会话。在 **设置 → 通用 → 界面语言** 选择 English，重新打开应用即可切换界面语言。

</details>

<a id="开发版新功能"></a>

<a id="源码与测试"></a>

## 开发版与源码

以下功能位于[开发分支][dev]，**1.0.12 安装包尚未包含**。

- [整理当前稿][draft]。从多轮回答中选段、调序，单独修改一段，最后只导出正文。
- [修改多镜头短片][frames]。在回看时定位需要调整的画面，指定重拍其中一镜。
- [复核游戏与漫画译文][review]。检查选项和术语，补画漏识别的文字框，预览一页的排版再写入。

<details>
<summary>开发版实机画面 · Ren’Py 游戏对白</summary>

| 日文原版 | 中文副本 |
| :---: | :---: |
| [![纸船场景中的日文旁白](docs/showcase/game-ja.png)](docs/showcase/game-ja.png) | [![同一场景在中文副本中的对白，说话人标签保留日文](docs/showcase/game-zh.png)](docs/showcase/game-zh.png) |

这是专为演示制作的场景。Local AI 将人工译表写入副本，两张图截自运行中的游戏。说话人标签「語り手」仍为日文。[支持的资源格式][formats]

</details>

复现安装版请使用 [v1.0.12 源码][tag]和[构建说明][build]。默认分支的客户端代码较早。参与开发时，用以下命令克隆开发分支，再从[部署指南第 3 节][guide]的 `cd Local-AI-Desktop` 继续。

```powershell
git clone --branch feat/settings-gallery-column https://github.com/luokow/Local-AI-Desktop.git
```

[测试与维护][sop] · [反馈问题][issues]

项目源码采用 [MIT 许可](LICENSE)。模型及第三方工具遵循各自的许可。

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
