# Local AI

**简体中文** · [English](README.en.md)

Local AI 是一款开源 Windows 桌面应用。用本机模型读 PDF、接着追问，用 ComfyUI 把分镜描述做成短片，也可以把游戏和漫画翻译成简体中文。

**[下载 Windows 版 1.0.12][download]** · [安装与升级][install] · [PDF 问答](#用一份-pdf-试试追问) · [短片](#把纸船拍成短片) · [汉化](#给漫画和游戏配上中文) · [开发版](#开发版新功能)

适用于 **Windows 11 24H2 及以上的 x64 电脑**。安装包自带 CPU 推理引擎，聊天模型需另行下载。

## 用一份 PDF 试试追问

周六去河边拍照，下雨就换地方。把[这份双语拍摄计划](docs/showcase/Blue-Hour.pdf)交给 Local AI，先问两种方案的集合时间和地点，再追问「按原计划，18:10 要拍什么？」

[![Local AI 读取 Blue-Hour.pdf，分别列出柳桥和玻璃温室的集合安排，接着回答拍摄对象](docs/showcase/pdf-zh.png)](docs/showcase/pdf-zh.png)

*在 1.0.12 源码构建的客户端中重新打开这段对话。Qwen3.5 9B（Q4_K_M）区分了两处集合点，也答出了拍摄对象。*

### 开始第一次对话

1. 运行 [`LocalAI-Setup-1.0.12.exe`][setup]，从开始菜单打开 **Local AI**。
2. 在 **设置 → 文本模型** 选择兼容 llama.cpp 的 GGUF 文件。聊天在本机运行，第一次发送消息时才加载模型。
3. 在 **对话 → 附件** 选择上面的 PDF，输入问题并发送。要让每次回答都沿用同一要求，例如「先写结论，再列出处」，可以点 **指令**。

<a id="自定义工作区"></a>
<details>
<summary>自定义工作区、常用提问和界面语言</summary>

- 常读论文的话，在 **设置 → 快捷模块** 新建「读论文」，填入「列出研究问题、方法、局限和对应页码」并置顶。下次选好文件后点一下就能填入问题。[查看快捷模块设置](docs/screenshots/custom-shortcut.png)（1.0.9，纸墨主题）。
- 各工作区可以单独换题图、改标题。隐藏工作区会保留任务和历史，还可以将常用会话指令存成预设。[工作区设置与预设][custom]
- 如需英文界面，在 **设置 → 通用 → 界面语言** 选择 **English**，关闭并重新打开 Local AI。

</details>

## 把纸船拍成短片

把拍摄计划里的红纸船写成一个镜头。在 **视频创作** 里写下画面和镜头运动，选好画幅与时长，生成后即可预览。

[![夜色中的石桥下，红色折纸船漂过水面的灯光倒影。点击下载 MP4](docs/showcase/paper-boat.gif)](https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4)

**[下载静音短片 · MP4](https://raw.githubusercontent.com/luokow/Local-AI-Desktop/refs/heads/main/docs/showcase/paper-boat.mp4)**　MiniMax H3 · 672 × 384 · 24 帧/秒 · 5.17 秒

这段短片用 **1.0.12 随包的 MiniMax H3 工作流**在本机 ComfyUI 中生成，调整了画幅、帧数和采样参数。[首次使用][first]需另配 ComfyUI、所需节点和视频模型。

<details>
<summary>展开分镜描述和生成参数</summary>

> 做个5秒的短片，横屏 16:9，夜晚安静的石桥下，一艘朱红色折纸小船在深蓝色水面上缓缓从左向右漂过。水面有柔和的月光波纹和远处暖金色窗灯倒影，小船始终清晰居中，镜头低机位缓慢平移跟随，纸张折痕与水波细节稳定，只有轻微流水和夜风环境声，无配乐。

这次用标准 KSampler 生成 124 帧，采样 10 步，种子为 `2026121701`。动图是压缩预览，MP4 保留原始画幅和帧率，已移除音轨。画幅、时长、步数和种子可以存为预设，供同一视频模型复用。

</details>

## 给漫画和游戏配上中文

汉化工具需要 **Python**。每个任务都可以选本机或云端引擎。**选择云端时，待译文本会发给所选服务。**

### 漫画嵌字

| 日文原页 | 中文嵌字 |
| :---: | :---: |
| [![原创漫画《月夜邮局》的日文原页](docs/showcase/comic-ja.png)](docs/showcase/comic-ja.png) | [![《月夜邮局》同一页的中文对白和排版](docs/showcase/comic-zh.png)](docs/showcase/comic-zh.png) |

这页《月夜邮局》是为演示绘制的原创样张。用本机 1.0.13.6 配套的工具识别三处日文对白，手工填入中文译文，再由 manga-image-translator 用 LaMa 擦除原字，排入中文。

图片汉化需另配 [manga-image-translator][mitool]。追加页面时可以复用已有的文字识别结果，只给译文有变化的页面重新嵌字。

<a id="汉化时如何减少返工"></a>

### 游戏对白和术语

在 **游戏汉化 → 更多 → 编辑本任务术语表** 填入 `アリス = 爱丽丝`。另一款游戏可以用不同的译名，已排队的任务仍沿用提交时的词表。支持导入 TXT、两列 CSV 或 JSON。[查看术语表示例](docs/screenshots/game-glossary.png)（1.0.9）。

- **RPG Maker MV/MZ**　文本数据未加密时，从原版目录创建中文副本。中断后可以继续，按原文复用已保存的译文。
- **Unity**　优先按条目 ID 复用游戏自带的简中译文。支持的 Naninovel 剧情会保留富文本标签和换行标记。从应用点「启动汉化版」后，XUnity 捕获到的新台词会交给所选引擎并存入词库。首次使用可能需要下载插件，能否捕获和何时显示取决于游戏的文字控件。

[查看 1.0.12 汉化工具与兼容说明][translation] · [看开发版的游戏画面对照](#开发版新功能)

## 在笔记本上使用

- **只查历史**时无需加载模型。用完可在 **设置 → 文本模型 → 释放模型** 腾出内存，保留聊天窗口。
- **内存或显存有限**时，CPU 引擎可以运行能放进内存的 GGUF。使用 GPU 后端时，可调低「GPU 层」或缩小「上下文窗口」，保存后重启模型。
- **生成视频**时，默认先释放空闲的聊天模型，可在 **设置 → 通用 → 启动与驻留** 调整。由客户端启动 ComfyUI 时，还会启用低显存模式并请求预留 1 GB 显存。
- **分屏读文档**时，窄窗口会把侧栏收成图标，仍可从历史按钮回到最近的会话。打开 **设置 → 阅读与布局 → 紧凑密度** 可以多看几行。

## 开发版新功能

**以下功能在[开发分支][dev]，1.0.12 安装包尚未包含。**

### 看译文写回游戏后的样子

| 日文原版 | 中文副本 |
| :---: | :---: |
| [![原创 Ren’Py 场景中的日文对白](docs/showcase/game-ja.png)](docs/showcase/game-ja.png) | [![译文写入副本后，同一画面的中文对白](docs/showcase/game-zh.png)](docs/showcase/game-zh.png) |

「朱紅の紙舟を、そっと水に浮かべる。」变成了「我把一只朱红色纸船轻轻放到水面。」说话人标签「語り手」仍保留日文。这是为演示制作的 Ren’Py 场景。Local AI 按人工译表将 9 条译文写入副本，两张图分别截自运行中的原版和中文副本。

另一次[《The Question》发行包测试][results]用本机模型整批翻译，140 条候选中写入了 119 条。这个数字只统计写入量，不能用来判断翻译准确率。

<details>
<summary>更多开发版用法，包括整理会话、修改视频和复核译文</summary>

- **[引用旧对话][reference]**　写通知时指定「时间按周五评审的结论，语气参考上次的邀请函」。自动查找只看当前项目，也可从「更多 → 引用旧对话」手选原句。
- **[把几轮回答合成一篇稿子][draft]**　挑选段落和表格加入「当前稿」，调整顺序、回看原句、局部修改，再导出 Markdown。用「会话进度」记下下一步。
- **[改时间时一起核对提醒][reminder]**　会议改到 16:30，原先约好提前 15 分钟提醒。核对提醒是否改到 16:15，只勾选需要改的事项。修改默认只对本次生效。
- **[就截图提问][vision]**　给本机模型配好视觉组件，添加 PNG 或 JPG。图片只供本轮使用，再看原图时需重新添加。
- **[用两张图拍一个镜头][frames]**　MiniMax H3 默认把先后拖入的两张图用作首尾帧。可自动选择画幅和步数，先快速试拍，再检查工作流、保存连线模板。
- **[截取片段或静音][edit]**　选中成片，输入「只保留前三秒」或「这版静音」，点「另存新版」。使用 ComfyUI 环境中的 Python 和 PyAV，保留原片，无需重新生成。也可从暂停处准备接拍。
- **[处理更多游戏格式][formats]**　支持部分 Electron、TyranoScript、Ren’Py、Godot 和 Unreal 游戏的文本读写，以及 WOLF RPG Editor 的 MTool 译表补译。适用范围取决于资源格式和打包方式。
- **[复核译文和图片][review]**　检查 RPG Maker MV/MZ 中文副本中的选项、占位符和术语。图片漏识别时可补框、取回旧译、预览排版，再单独写入这一页。

</details>

## 源码与测试

复现安装版请取 [v1.0.12 源码][tag]。[构建安装包][build] · [全部发行记录][releases]

默认分支的客户端源码较早。要体验开发版，请先克隆开发分支，再按[部署指南][guide]进入项目目录、生成配置。

```powershell
git clone --branch feat/settings-gallery-column https://github.com/luokow/Local-AI-Desktop.git
```

- [维护指南][sop]列出了各工作区的复验步骤。[Windows CI][ci] 核对中英文资源、运行[核心测试][tests]并编译 WinUI 客户端。[安装包工作流][installer]另行检查首次安装、升级和启动。
- 需要给 Codex 接入跨会话记忆时，可选配[本地 MemOS](docs/deploy-local-ai.md#8-可选功能)，通过 MCP 提供保存和检索工具。
- 项目源码采用 [MIT 许可](LICENSE)。另行下载的模型和工具遵循各自的许可。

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
