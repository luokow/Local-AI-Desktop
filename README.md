# Local AI

**简体中文** · [English](README.en.md)

Local AI 是一款开源 Windows 桌面应用。你可以用本机的 GGUF 模型读 PDF、接着追问，用 ComfyUI 把分镜描述做成短片，也可以翻译游戏对白和漫画图片。日常对话在本机运行，汉化可以单独选择本机或云端翻译引擎。

**[下载 Windows 安装包](https://github.com/luokow/Local-AI-Desktop/releases/latest)** · [开发版新功能](#开发版新功能) · [首次对话](#开始第一次对话) · [笔记本设置](#在笔记本上使用) · [自定义工作区](#自定义工作区) · [游戏汉化](#汉化时如何减少返工) · [源码与测试](#源码与测试)

## 开发版新功能

以下功能已进入[开发分支](https://github.com/luokow/Local-AI-Desktop/tree/feat/settings-gallery-column)，尚未包含在 [1.0.12 安装包](https://github.com/luokow/Local-AI-Desktop/releases/tag/v1.0.12)中。使用安装包可直接从[第一次对话](#开始第一次对话)开始。

| 想做的事 | 在开发版里怎么做 |
| --- | --- |
| [接着上次的讨论写通知](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#一条问题引用多段材料) | 试试「时间按周五评审的结论，语气参考上次的邀请函」。自动查找只看当前项目。也可以从「更多 → 引用旧对话」手选原句，分别指定哪段提供事实、哪段只借写法。 |
| [把几轮回答整理成一篇稿子](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#把几轮回答合成当前稿) | 在不同回答里选取开头、表格和结尾，加入「当前稿」，调整顺序、回看原句、只改其中一段，再导出 Markdown。用「会话进度」记下下一步，隔天回来继续。 |
| [核对连带修改](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#更正前面的安排) | 会议改到 16:30，之前约好提前 15 分钟提醒。可以逐项核对会议时间和 16:15 的提醒，保留另有安排的事项。修改默认只对本次生效。 |
| [就一张截图提问](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/chat-edit-and-reuse.md#改问题和附件) | 选用已配置视觉组件的本机模型，添加 PNG 或 JPG。图片只供本轮使用。若要再看原图，需重新选择。 |
| [用两张图拍一个镜头](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/README.md#使用方式) | 拖入两张图，MiniMax H3 默认按顺序用作首尾帧。自动档会选择画幅和步数。可以先快速试拍，检查实际工作流，把常用连线存成模板。 |
| [截取片段或静音](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/tests/WorkspaceWindowProbe/video_natural.py) | 选中成片，输入「只保留前三秒」或「这版静音」，点「另存新版」。剪辑使用 ComfyUI 环境中的 Python 和 PyAV，无需重新生成，原片保留。也可以从暂停处准备接拍。 |
| [翻译更多游戏格式](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/game-text-formats-20261211.md) | 新增部分 Electron、TyranoScript、Ren’Py、Godot 和 Unreal 游戏的文本读写，以及 WOLF RPG Editor 的 MTool 译表补译。支持范围取决于资源格式和打包方式，详见[发行包实测](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/game-release-validation-20261212.md)。 |
| [复核译文和图片](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/hanhua/README.md#本地翻译后的复核) | 在 RPG Maker MV/MZ 中文副本中检查选项、占位符和术语。图片漏了一句时，可以手动补框、取回旧译、预览排版，再单独写入这一页。 |

## 开始第一次对话

[![Local AI 对话窗口，可添加文件、设置会话指令和发送消息](docs/screenshots/chat.png)](docs/screenshots/chat.png)

要使用英文界面，请在 1.0.9 或更高版本打开 **设置 → 通用 → 界面语言**，选择 **English**，然后关闭并重新打开 Local AI。

1. 在 **Windows 11 24H2 或更高版本的 x64 电脑**上，从发行页下载 `LocalAI-Setup-*.exe`。运行安装程序后，从开始菜单打开 **Local AI**。
2. 准备一个与 llama.cpp 兼容的 GGUF 模型文件，在 **设置 → 文本模型** 中选择它。安装包自带 CPU 推理引擎，模型权重需单独下载。
3. 打开 **对话**，写下问题并发送。客户端会按需启动模型。点 **附件** 可以带上文本或 PDF，点 **指令** 可以设定本次会话持续使用的写作或回答要求。

## 在笔记本上使用

- **查历史时不用加载模型。** 全新安装后，默认在第一次发送消息时才加载聊天模型。用完可在「设置 → 文本模型」点「释放模型」，把内存留给其他应用，聊天窗口可以继续开着。
- **按机器的显存调整对话。** 没有独显的笔记本可以用安装包自带的 CPU 引擎运行能装进内存的 GGUF。使用 GPU 后端时，可在「设置 → 文本模型」调低「GPU 层」，让 CPU 承担更多计算，也可以缩小「上下文窗口」以减少缓存占用。保存后重启模型生效。
- **让聊天和视频轮流用显存。** 开始生成视频时，客户端默认先释放空闲的聊天模型。这个开关在「设置 → 通用 → 启动与驻留」。如果由客户端启动 ComfyUI，它还会启用低显存模式，并请求为其他程序预留 1 GB 显存。
- **分屏时给正文留出空间。** 把 Local AI 和 PDF 并排放置，窗口变窄时侧栏会自动收成图标，点历史按钮仍能找回最近的会话。想在一屏里多看几行，可在「设置 → 阅读与布局」开启「紧凑密度」。

## 自定义工作区

- **把常用提示词固定在对话首页。** 比如在「设置 → 快捷模块」新建一个「读论文」按钮，把提示词写成「列出研究问题、方法和局限」，再把它置顶。希望模型在每次追问时都遵守的要求，可以存为会话指令预设。
- **给每个工作区选外观。** 喜欢截图里的「纸墨」配色，可以保留它，只给视频页换题图、改标题。暂时用不到的工作区可以隐藏，再打开时任务和历史都还在。
- **复用一套视频参数。** 把画幅、时长、步数和种子存成预设，同一视频模型下的其他会话就能调用。

[![纸墨主题的快捷模块设置，「读论文」已置顶，提示词要求列出研究问题、方法、局限和对应页码](docs/screenshots/custom-shortcut.png)](docs/screenshots/custom-shortcut.png)

[工作区设置与预设](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/README.md#自定义工作区)

## 视频创作与游戏汉化

| 视频创作 | 游戏汉化 |
| --- | --- |
| [![视频工作区，可选择生成方式、画幅和时长](docs/screenshots/video.png)](docs/screenshots/video.png) | [![汉化工作区，可选择游戏目录、任务类型与翻译引擎](docs/screenshots/hanhua.png)](docs/screenshots/hanhua.png) |
| 写下画面和镜头描述，调整画幅、时长等参数，在窗口内预览成片。安装包附带 MiniMax H3 工作流，使用前需另行配置 ComfyUI、所需节点和视频模型。 | 选择游戏目录，为本次任务选用本机或云端翻译引擎。汉化工具需要 Python。选择云端翻译时，待译文本会发给所选服务。 |

对话、视频和汉化工作区概览截自 Windows 版 1.0.7。快捷模块和任务术语表截自 1.0.9。所有截图均使用「纸墨」主题，点击可查看原图。

### 汉化时如何减少返工

- **RPG Maker MV/MZ 可以在中文副本里续翻。** 从原版游戏目录开始，工具会创建中文副本，把译文写入副本。再次处理同一项目时，会按原文匹配已保存的译文，中断后也能接着翻。这个流程适用于文本数据未加密的 MV/MZ 游戏。
- **Unity 优先使用游戏自带的简中译文。** 准备时会预读可识别的场景、剧情包和语言表，按条目 ID 复用能匹配的译文。对于支持的 Naninovel 剧情资源，提取日文台词时会保留富文本标签和换行标记。
- **Unity 游玩中遇到新台词也能补译。** 从应用里点「启动汉化版」，XUnity 能捕获的新台词会交给所选引擎翻译并存入词库。译文何时显示取决于游戏的文字控件。
- **每个任务有自己的术语表。** 在「更多 → 编辑本任务术语表」里，每行填一组「原文 = 固定译名」，也可以导入 TXT、两列 CSV 或 JSON。排队任务会保留提交时的词表，同一个词在不同游戏里可以有不同译名。
- **图片可以按页补译。** 配好 manga-image-translator 后，图片任务会分步识字、翻译和嵌字。追加几页或补漏时，只对缺少识别结果的页面做 OCR，再给译文有变动的页面重新嵌字。

[![纸墨主题的游戏汉化工作区，已展开本任务术语表，示例将「アリス」固定译为「爱丽丝」](docs/screenshots/game-glossary.png)](docs/screenshots/game-glossary.png)

[汉化工具用法与 Unity 兼容说明](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/hanhua/README.md)

## 源码与测试

- **安装与升级**　[安装说明](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md) · [发行记录](https://github.com/luokow/Local-AI-Desktop/releases) · [1.0.12 源码](https://github.com/luokow/Local-AI-Desktop/tree/v1.0.12) · [构建安装包](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md#从源码生成安装包)
- **体验开发版**　首次克隆时使用下方命令，再按[部署指南](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/docs/deploy-local-ai.md#3-克隆并生成配置)进入项目目录并生成配置。直接克隆默认分支会得到较早的客户端源码。

  ```powershell
  git clone --branch feat/settings-gallery-column https://github.com/luokow/Local-AI-Desktop.git
  ```

- **参与维护**　[维护指南](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/local-chat/docs/local-ai-maintenance-sop.md)列出了各工作区的复验步骤。[Windows CI](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/.github/workflows/windows-ci.yml) 检查中英文界面资源、运行[核心测试](https://github.com/luokow/Local-AI-Desktop/tree/feat/settings-gallery-column/local-chat/tests/QwenLocalChat.Tests)并编译 WinUI 客户端。[安装包工作流](https://github.com/luokow/Local-AI-Desktop/blob/feat/settings-gallery-column/.github/workflows/windows-installer.yml)另行检查首次安装、升级和启动。
- **接入 Codex 记忆**　需要跨会话检索和保存记忆时，可选配本地 MemOS，通过 MCP 向 Codex 提供记忆工具。[MemOS 配置与启动](docs/deploy-local-ai.md#8-可选功能)
- **许可**　项目源码采用 [MIT 许可](LICENSE)。另行下载的模型和工具遵循各自的许可。
