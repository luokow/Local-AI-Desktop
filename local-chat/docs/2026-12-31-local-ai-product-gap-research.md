# Local AI 还缺什么

2026 年 12 月 31 日 · Windows 日常版 1.0.14.121 · 产品调研，未排期

后续功能和使用步骤见[按任务查找入口](2026-12-31-local-ai-gap-followup.md)。下文保留调研时的版本和结论。

## 最该先看的地方

**API 已接进四个工作区。选模型时要知道它能做什么，发送时要知道带了哪些资料，发出后要知道花了多少钱、拿回了什么。** 同样的问题也出现在本地创作中。聊天里能找回修改前的分支，换模型后却很难知道上文还剩多少。成片能播放，也未必能在另一个目录把整部作品重新打开接着改。

| 建议顺序 | 用户什么时候会碰到 | 最小有用结果 | 什么会改变次序 |
|---|---|---|---|
| 1 · 模型能力与发送范围 | 选到能回文字的 API，才发现不能看图、不能用当前稿。改过回答或模型参数，追问接不上 | 选模型当场看清可用、未验证和客户端不支持的能力。发送前可看会带哪几轮、缺哪份材料，允许单次明确带入选段。见 A01–A06 | 如果主要用本机，先做 B01、B02 和 C01。普通短问不应多一步确认 |
| 2 · 费用与失败处理 | 生图发多次、汉化分批提交、视频隔天取回。报错时不知该等、该改设置还是查账 | 按本次任务看提交次数、已取回、结果未知、服务回报用量和有效期。能查旧单就只查旧单。见 A07–A11 | 有视频正在等待取回时，先查 A10。没有付费流量时，先保留错误分流和结果找回 |
| 3 · 备份、迁移与隐私 | 换盘、换机器、误删、只想试一段私人稿 | 分开“导出成品”“备份后恢复”“不留聊天记录”。恢复前知道缺哪些原件、要重配哪些连接。见 B03–B07、D01 | 大批量导入或整理磁盘之前，应提到第一位。只在示例库做恢复演练 |
| 4 · 长篇小说和资料 | 前文分在几章，角色只在某章换装。文件太长时，作者不知道哪一段真正进了模型 | 从章节和选定版本出发，能查当次前情与出处，修订后能看影响，按章导出。见 C01–C07 | 若主要写短提示词，先看 C04、D02。已有会话约定足够时不扩充自动记忆 |
| 5 · 只改不满意的部分 | 船名糊了，却连表演和声音都要重做。游戏只改一句，怕别处跟着变 | 视频先验证短段跟踪和分开选声画。汉化先看漏译覆盖及术语冲突。见 D03–D08、E01–E06 | 已有视频返工样本，所以近期做片可把 D03、D04 提前。若主要在翻新版游戏，先查 E01、E02、E04 |

**52 个对照点里，11 项在检查的入口没找到等价操作，31 项已有部分能力，3 项还要看真实现场，2 项按需考虑，5 项已具备主要能力。** 这是对照项目的数量，不能换算成功能完成率或缺陷数。

| 范围 | 缺入口 | 部分 | 待核 | 按需 | 已有 | 合计 |
|---|---:|---:|---:|---:|---:|---:|
| A · API | 2 | 11 | 2 | 1 | 0 | 16 |
| B · 本机与通用 | 6 | 4 | 0 | 1 | 1 | 12 |
| C · 写作与资料 | 2 | 5 | 0 | 0 | 1 | 8 |
| D · 生图和视频 | 0 | 7 | 1 | 0 | 1 | 9 |
| E · 汉化 | 1 | 4 | 0 | 0 | 2 | 7 |
| 全部 | 11 | 31 | 3 | 2 | 5 | 52 |

**直接找缺入口的 11 项**　单次授权 API 读材料、整批请求上限、本机模型准备、可续做作品包、可验证的备份恢复与历史导入、联网查原文、口述与听稿、可选外部工具、长稿按章导入导出、同题多模型比较、独立文档翻译。对照表中列的是一个任务环节，相关选项并为一项。

以上按一次失误可能造成的损失、能否恢复和涉及的任务排序。未读个人聊天内容或统计使用次数，不能据此估算每月省下多少时间或费用。

## 我核对了哪一版

- 从安装登记重查版本和发布清单。主程序、WinUI 和 Core 两个 DLL 的 SHA-256 均匹配，主程序为 `7C9A36DD78AAA41EC6BB69645577A6FC518B7DFFB3A779A7C6BDCCEF8334D0E4`。另抽核 11 个随包汉化脚本，安装文件、清单、工作树三方一致，含翻译记忆、人物、游戏复核、版本迁移、图片复核和 API 请求。用户另选工具目录时须按实际路径另看。
- 本机交付记录<!-- local record: ../../../../artifacts/local-ai-relay-20261228/daily121/更新与验收.md -->、源码比对<!-- local record: ../../../../artifacts/local-ai-relay-20261228/daily121/proof/snapshot-with-verifier.json -->与 Git 对照。功能提交 0db5a60，检查时 HEAD 为 b32bc5c，两者差异是四份测试。另读取 1.0.14.121 源码包<!-- local record: ../../../../artifacts/local-ai-relay-20261228/daily121/final/1.0.14.121-source.zip -->，按包中 Core 和 WinUI 目录的 C#、XAML、Python 及汉化 tools 顶层 Python 逐文件比对，共 597 份与工作树字节一致。未反向断言全部开发文件都随包发布。没有把 12 月上旬的旧清单、隔离候选或外部后期当成日常功能。
- 回读 .121 的本机接收端记录。生图<!-- local record: ../../../../artifacts/local-ai-relay-20261228/daily121/proof/api-image-check/receipt.json -->有目录、生成和编辑，视频<!-- local record: ../../../../artifacts/local-ai-relay-20261228/daily121/proof/api-video-check/receipt.json -->有一次提交、两次查询、下载和首帧事件。生图切换<!-- local record: ../../../../artifacts/local-ai-relay-20261228/daily121/proof/api-image-switch/states.json -->从本机 3 张切到 API 首次 1 张，切回恢复 3 张。视频切换<!-- local record: ../../../../artifacts/local-ai-relay-20261228/daily121/proof/api-video-switch/states.json -->中本机 640 × 384、7 秒与 API 1080P、9:16、30 秒分开保留。它们能证明当时的客户端行为，不能证明真实供应商受理、质量或扣费。
- 本次查官方产品文档、接口说明、项目源码、使用说明与已有回执。未启动日用程序、模型或游戏，未用用户密钥向创作服务发请求，未改配置。下表中，“缺入口”指核过的当前客户端路径中没有同等操作。“部分”指有基础功能，后半程还得手工处理，或有明确限制。“待核”指需要现场或真实样本才能判断。“已有”用于排除重复建设。“按需”保留给需要先确认用途的扩展。除下文标明的离线复核外，表中的改进效果和用户操作均未作本轮现场实测。
- 对照范围按[本机用途](product-direction.md)确定。选同类客户端看日常操作，接口以供应商文档为准，专业工具只借一个具体环节。公开页面按查阅日读取，在线模型、账号、地区和软件版本可能改变支持范围。下文用可点的官方原文和本机文件作索引。

## A　API 从配置到取回结果

四区连接分开保存，服务内可共用一把密钥添加多个模型。对话有 Chat Completions、Responses、Claude Messages、Gemini 等适配，生图为 OpenAI Images，视频为百炼万相 3.0，汉化为 Qwen-MT 或兼容聊天协议。[协议范围](../src/QwenLocalChat.Core/ChatApiStore.cs#L31) · [各区使用说明](chat-api.md) · [聊天预设](../src/QwenLocalChat.WinUI/ChatApiPresets.cs)。这里的 API 指客户端调用服务商。向其他软件提供统一接口另见 B11。

| 编号与判断 | 本机实际做到哪一步 | 成熟做法与值得补的最后一步 |
|---|---|---|
| A01 部分 · 目录能否指导选型 | [模型目录](../src/QwenLocalChat.Core/ChatApiDirectoryPage.cs#L28)做了能力初筛，最后保留 ID 列表。没有字段时仍可列出。视频[隐藏取列表按钮](../src/QwenLocalChat.WinUI/MainPage.WorkspaceApiEditor.cs#L161)，需手填 ID | [Claude](https://platform.claude.com/docs/en/api/models/list)可返回能力与输入上限，[OpenRouter](https://www.openrouter.ai/docs/guides/overview/models)有输入输出类型、上下文、参数和价格。把“服务声明”“客户端能用”“本账号试过”分三列。未知留空，不能把缺字段当不支持 |
| A02 部分 · 试发能证明什么 | [聊天测试](../src/QwenLocalChat.Core/ChatApiClient.TestModel.cs#L5)请求固定短句，输出上限最多 128，收到合法文字即可成功，不要求逐字等于 OK。[另外三区](../src/QwenLocalChat.WinUI/MainPage.WorkspaceApiEditor.cs#L93)有保存与选用，生图和汉化能取目录，均未见同等的按任务试发 | 明确标注文字、带图、改图、译文列表、视频提交与下载分别验证到哪步。先做不收费的格式检查，收费小样另选，不能仅凭目录或短句给全套打勾 |
| A03 部分 · 上文何时断开 | [组装请求](../src/QwenLocalChat.Core/ChatApiHistory.cs#L13)只取同一连接、连续、完整的纯文字问答，遇到手改回答、其他连接或不完整轮次即停止。[回答依据](../src/QwenLocalChat.WinUI/MainPage.AnswerEvidence.cs#L39)可事后看，最多列四条相关提问 | 借[对话状态](https://docs.openwebui.com/features/chat/)，发送前就提示“本次只带新问题，上轮在本机改过”。允许选中确需发送的修订段，保留当次来源。切回 A 不得自动捎走 B 的内容 |
| A04 部分 · 调一个参数后接不上 | [保存连接](../src/QwenLocalChat.Core/ChatApiStore.cs#L162)中模型选项变化会更新该模型的范围标识。单改流式、温度或输出上限也会断开旧范围。改服务名保留范围，换地址、协议或密钥影响整个服务 | 先列出哪些对话要重选、哪些历史不再自动带入。按[参数预设](https://lmstudio.ai/docs/app/presets)区分生成偏好与服务身份。就算同一账号，也让用户核准是否接续原文 |
| A05 缺入口 · 让 API 读所选资料 | [发送入口](../src/QwenLocalChat.WinUI/MainPage.ChatApi.cs#L273)遇到附件、引用、要求用当前稿等会拒发。项目约定、会话指令和本机记忆均不自动送。现在要手贴文字或切本机 | [OpenAI 图片输入](https://developers.openai.com/api/docs/guides/images-vision?api-mode=responses)、[文件输入](https://developers.openai.com/api/docs/guides/file-inputs)均有明确的接口条件。先允许单次发送勾选的文字摘录，再按能力提供单图或 PDF 指定页。确认时显示目标和实际副本，取消后不发送，下一轮不永久开放资料库 |
| A06 部分 · 长文能否装下 | [API 提交](../src/QwenLocalChat.WinUI/MainPage.ChatApi.cs#L290)按历史轮数取上文，和[本机上下文预算](../src/QwenLocalChat.Core/ConversationContext.cs#L79)路径不同。没有看到逐云模型核对输入与输出余量 | 按[模型可用上限](https://platform.claude.com/docs/en/api/models/list)显示预计占用、保留的输出和受影响的完整轮次。用户可只带选段。缺准确分词器时标估计，不用本机模型数值冒充云端实值 |
| A07 部分 · 实际用量与费用 | [响应解析](../src/QwenLocalChat.Core/ChatApiClient.cs#L178)已经能读部分词元计数。[云端 Chat 请求](../src/QwenLocalChat.Core/ChatCompletionsAdapter.cs#L15)没有显式请求流式用量，[完成提示](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L3552)主要看耗时和长度，没找到按服务、模型和稿件累计的账单入口 | [OpenAI 流式规范](https://developers.openai.com/api/reference/resources/chat/subresources/completions/streaming-events/)说明需要请求用量，中断可能缺尾包。[Open WebUI](https://docs.openwebui.com/features/analytics/)按回答汇总，[OpenRouter](https://openrouter.ai/blog/tutorials/llm-cost-per-customer/)可回报费用。分列回报、估算、未返回。中断后显示未知，不能记成 0 |
| A08 缺入口 · 整批花费上限 | [生图](../src/QwenLocalChat.WinUI/MainPage.ImageApi.cs#L30)提示共几次请求。[汉化](../src/QwenLocalChat.WinUI/HanhuaPanel.Api.cs#L43)可能在运行中陆续发现和发送新文字。没有看到按任务设最多请求次数、花费或到线暂停 | 参考[服务端限额与应用提醒](https://openrouter.ai/blog/tutorials/llm-cost-per-customer/)。先给每批请求数、已完成与剩余量。价格未知时可按次数约束，明确已经发出的请求仍可能计费。只暂停新提交，保留已完成成果及查询 |
| A09 部分 · 同一个 429 要做不同事 | [聊天](../src/QwenLocalChat.Core/ChatApiClient.cs#L224)将 429 统一归为额度或限流，[媒体](../src/QwenLocalChat.Core/MediaApiClient.cs#L23)类似，[汉化](../../hanhua/tools/workspace_api.py#L98)按 HTTP 状态提示。原始错误体被隔离 | [官方错误码](https://developers.openai.com/api/docs/guides/error-codes)把请求过快、余额用尽、项目上限分开。仅识别可信的枚举、重试时间和可安全展示的请求号。能辨认才给具体动作，其余保留通用提示。不要直接显示错误原文或自动切到另一家 |
| A10 部分 · 视频隔天还能否取回 | [待查询记录](../src/QwenLocalChat.Core/MediaApiClient.Video.cs#L54)在提交前保留，有编号只查原单，无编号先核对。[窗口处理](../src/QwenLocalChat.WinUI/VideoGenerationPanel.Api.cs#L285)能辨认失效，未见到期前提示 | [万相 3.0](https://help.aliyun.com/zh/model-studio/wan3-video-generation-api-reference)分别给任务编号和成功返回的视频链接 24 小时有效期。显示提交时间、最后查询、结果是否落盘和预计失效时间。两种时限分开记，老记录时间不明时直说。关窗重开应可只取回，不重投 |
| A11 待核 · 多张图或长批汉化中断 | [生图任务](../src/QwenLocalChat.WinUI/MainPage.Images.cs#L818)会保留已完成图片，[汉化队列](../src/QwenLocalChat.WinUI/HanhuaPanel.Queue.cs)能逐任务管理，视频有独立任务编号。未证实各路径能准确辨认“已受理但本机没拿到”的批次 | 用四张图的第 3 张断网、十批翻译的第 7 批写入失败做对照。分别标已落盘、已受理、状态不明、未提交。只对确定未发的部分继续。同步接口没有远端查询能力时提供核账信息 |
| A12 待核 · 切服务时未存表单 | [聊天编辑器](../src/QwenLocalChat.WinUI/RuntimeSettingsPanel.ChatApi.cs#L362)提示先保存或放弃。[另三区编辑器](../src/QwenLocalChat.WinUI/MainPage.WorkspaceApiEditor.cs#L140)切已存项、添加服务和添加模型时直接重新填表，包括清空临时密钥。路径确有差别，未实窗验证每种切法 | 用未存的新地址、模型 ID 和假密钥，分别切已有项、新建、关闭。核对能否保留非秘密字段或明确放弃，密钥绝不能跟去另一地址。这里未发现已保存的密钥被删除的证据 |
| A13 部分 · 云端生图的真实能力 | [参数页](../src/QwenLocalChat.WinUI/MainPage.ImageParameters.cs)提示选服务商支持的尺寸。[发包及回收](../src/QwenLocalChat.Core/MediaApiClient.cs#L70)每次 1 张，最多 4 张参考图、合计 50 MB，只收单个 base64 PNG。[有局部选区时](../src/QwenLocalChat.WinUI/MainPage.ImageApi.cs#L26)要求切本机或整图重画 | [Images 官方指南](https://developers.openai.com/api/docs/guides/image-generation)按模型有质量、透明背景、格式和蒙版等能力。先让用户选有效尺寸、草图或成品质量。蒙版只能引导，若承诺选区外不变，仍要本机合成与逐像素复核 |
| A14 部分 · 云端视频能吃哪些素材 | [万相请求](../src/QwenLocalChat.Core/MediaApiClient.Video.cs#L10)固定 2–30 秒，支持文字、首帧、首尾帧或最多 10 张参考图。音视频参考被拒，提示词智能改写关闭。打开发声不等于把用户录音送进去 | [万相参考](https://help.aliyun.com/zh/model-studio/wan3-video-generation-api-reference)还支持受组合规则约束的视频、音频、智能时长和比例。音视频需要可访问地址或临时上传，带来新的外发动作。若常做接拍或对口型才试，先保留单镜与本机分镜的区分 |
| A15 部分 · 云译只带术语还是带语境 | [Qwen-MT 组包](../../hanhua/tools/local_qwen.py#L1272)设置源语言、目标语言和匹配术语，[连接转发](../../hanhua/tools/workspace_api.py#L76)只传指定字段。兼容聊天翻译另走消息格式。本机角色记忆不能据此推断已交给云译 | [Qwen-MT](https://help.aliyun.com/zh/model-studio/qwen-mt-api)还定义了译例和领域提示。按本作确认的两组短句测试同词异义、角色称呼和控制符。只发用户选定的例句，别把整本译库自动带走 |
| A16 按需 · 多供应商高级选项 | [聊天参数](../src/QwenLocalChat.Core/ChatApiContracts.cs#L23)主要是输出上限、温度、流式。[现有限制](chat-api.md#L79)还包括 OAuth、任意请求头和工具调用。不同工作区独立存连接，能在同服务中加模型 | [OpenRouter 路由](https://openrouter.ai/docs/guides/routing/provider-selection)可约束参数与供应商数据政策。只有遇到明确服务限制再补对应选项。可以集中列出连接用途和受影响的稿，保留各工作区独立密钥。网关地址相同也不能推定后端和留存政策相同 |

### 直接用日常版核心组件做了哪些检查

只在独立 PowerShell 进程载入经清单核对的 `QwenLocalChat.Core.dll`，使用虚构数据调用内存函数。核心文件 SHA-256 为 `e15c67f61d44f6b489a093d8db2e93073877b6feaea3fb76af93e6e998dbba4d`。没有初始化应用、读账号、打开个人会话或发起网络请求。这里的“消息数”把用户提问和助手回复各算一条。

| 检查 | 实际输入与观察 | 能判断什么 |
|---|---|---|
| 目录筛选 | 伪造三条目录记录。甲能输入图片和文字、输出文字，还附窗口、价格与参数。乙只输出图片。丙只有 ID。聊天返回甲、丙，生图返回乙、丙。返回列表是 ID，另有翻页与完整性字段 | 丙两边都能选。保留未知项有利于兼容，界面仍需要标明未知。甲的丰富字段没有完整传给选择器 |
| 历史截取 | 同一连接的上一轮为“给两个结局”和“一、上船。二、留下。”，随后追问“把第二个再写长一点”。正常 3 条，标记上一答被编辑 1 条，夹入 B 一轮后回 A 为 1 条，改成新范围 1 条，设为 0 轮 1 条，撤掉编辑标记 3 条。另加一轮新话题，仅较早一答有改动时为 3 条，只有新话题和追问 | 7 个用例按顺序核对了组装后的文本。手改只截断到该轮，后来的完整问答仍可进入。未操作真实编辑窗口 |
| 长输入 | 在历史里放一条由 42,000 个“甲”组成的提问和一条短答，历史轮数设为 40。再追问时组出 3 条，首条仍有 42,000 字符 | 该组包步骤按轮数取，不按目标模型窗口缩减。字符数不是词元数，未据此认定哪家必然报错 |
| 错误分流 | 直接传给聊天状态处理函数 401、413、429、500。依次提示认证失败、请求过长、额度或限流、服务不可用。另核[非成功响应入口](../src/QwenLocalChat.Core/ChatApiClient.cs#L39)只把数字传进该函数 | 确认 429 在此路径没有进一步分类。没有模拟服务商扣款、实际重试或网络超时 |

### 一次追问能暴露的四种差异

以下结合离线复核、[历史筛选条件](../src/QwenLocalChat.Core/ChatApiHistory.cs#L13)和[连接保存条件](../src/QwenLocalChat.Core/ChatApiStore.cs#L162)推演。只看普通纯文字轮次，历史轮数充足，未主动忽略历史。假设 A 先给了两种结局，随后用户发“把第二个再写长一点”。

| 发送前做了什么 | 下一次请求会带什么 | 最省事的现有做法 |
|---|---|---|
| 仍用 A，未改稿，或只改服务显示名 | 上一轮完整问答和本次问题 | 可直接追问 |
| 手改 A 刚才的回答 | 只剩本次问题，手改轮及更早问答不送 | 若要继续改手稿，粘贴选中的第二段并说明要求 |
| 切到 B 并完成一轮，再切回 A | 中间遇到 B 便停，不能越过去找 A 的两种结局 | 回看 A 后自行挑段，避免把 B 的材料一并贴走 |
| 把 A 的流式从开改成关并保存选用 | 该模型产生新的范围，旧问答不进新请求。同服务其他未改模型不随之变 | 调参前先留好要沿用的段落。仅切换显示名无需这样做 |

**聊天记录和模型收到的内容要分开看。** 这个区别也适用于作品卡里的参考图、视频的本机参数、汉化中的角色记忆。建议优先复用现有“本次回答依据”和发送确认页，把会改变选择的信息提前显示，普通文本问答保持原来的操作步数。

## B　安装、本机模型和通用客户端

| 编号与判断 | 本机实际做到哪一步 | 对照与采用条件 |
|---|---|---|
| B01 缺入口 · 从零准备本机模型 | [安装版](windows-installer.md#L14)随带 CPU 引擎，用户先自行下载 GGUF，可从任一分片导入，视频、图片汉化和记忆各有外部依赖 | [LM Studio](https://lmstudio.ai/docs/app/basics/download-model)从检索到选择量化版本再下载。先补“我要做什么 → 已就绪、缺什么、去哪取得、如何验证”。保留手选已有模型。若常换模型，再考虑下载、续传、校验和存放位置 |
| B02 部分 · 装得下、跑得动吗 | [本机设置](../src/QwenLocalChat.WinUI/RuntimeSettingsPanel.xaml#L139)有预启动、互斥、并发槽位，[模型生命周期](../README.md#L72)有按需启停、复用和退出选择。未见随上下文长度和并发变化的内存估算 | [LM Studio 估算](https://lmstudio.ai/docs/cli/local-models/load)可以只估不加载，[空闲卸载](https://lmstudio.ai/docs/developer/core/ttl-and-auto-evict)另选。先展示 RAM、显存、磁盘、其他任务占用和可选减载项。估算与实测分开，不能默认关闭用户已有服务 |
| B03 缺入口 · 整部作品迁走继续改 | [安装与重定位](windows-installer.md#L19)能复用数据目录和找回旧路径。[画组导出](../src/QwenLocalChat.WinUI/MainPage.ImageBoardExport.cs#L12)支持画册、联系表和 PNG ZIP，不带草稿和生成参数。[聊天导出](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L4480)是 Markdown | [Kdenlive](https://docs.kdenlive.org/en/project_and_asset_management/file_management/archiving.html)归集素材并调整引用，[Invoke](https://invoke-ai.github.io/InvokeAI-7/development/front-end/canvas-projects/)保存画布工程。建议单独提供“打包可续做副本”，带版本、原件、选区、译稿、关联和缺失清单。默认不带密钥、日志、整套模型。换目录重开后能改第二镜才算成功 |
| B04 缺入口 · 备份恢复和历史导入 | [工作区找回](../src/QwenLocalChat.WinUI/WorkspaceRecoveryView.xaml.cs#L57)、损坏保护和维护者的升级备份各有用途。没有找到普通用户可验证并选择恢复某日记录或导入一批历史的入口 | [Cherry Studio](https://github.com/cherryhq/cherry-studio)提供本地和 WebDAV 备份，[Open WebUI](https://docs.openwebui.com/features/chat/files-import-export/)分开聊天导入与导出。先做本机备份、预览差异、恢复到副本，检查同名异号、外链、附件、旧版兼容。异机同步等有需求再说 |
| B05 部分 · 试聊、留痕和删除 | 可[本次忽略旧对话和自动记忆](../src/QwenLocalChat.WinUI/MainPage.AnswerEvidence.cs#L127)，也能关日志。[保存逻辑](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L3511)仍区分会话、输入历史和日志。[删除会话](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L3845)不会一并删除原附件、已导出文件 | [ChatGPT 临时聊天](https://help.openai.com/en/articles/8914046-temporary-chat-in-chatgpt)及[Open WebUI 的限制](https://docs.openwebui.com/security/chat-data-privacy-and-encryption/)把历史保存与服务处理分开。增加“临时对话”时应列清草稿、最近输入、日志、记忆和附件分别怎样处理，可主动转为保存。不能承诺远端不留存 |
| B06 部分 · 记忆能否逐条整理 | [回答依据](../src/QwenLocalChat.WinUI/MainPage.AnswerEvidence.cs#L103)可核来源、纠正、忽略一次，[项目约定](../src/QwenLocalChat.WinUI/MainPage.Rules.cs#L145)能改、停、撤回。[关记忆](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L4554)处理待写队列和客户端，不等于删除历史 | 参考[ChatGPT 记忆管理](https://help.openai.com/en/articles/8590148-memory-in-chatgpt)。先分清“本次不用”“以后别用”“删除存储记录”。从某条依据回到所属项目或记忆源，标明哪些可以撤回。底层无法逐条删就不提供虚假成功提示 |
| B07 部分 · 归档、误删与空间 | [搜索](../src/QwenLocalChat.WinUI/MainPage.Search.cs#L35)能搜正文和任务，[生图删除](../src/QwenLocalChat.WinUI/MainPage.Images.cs#L253)保留原图，[汉化删除](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L4376)保留源文件和导出物。未见统一的归档、回收和按作品查占用入口 | [Open WebUI](https://docs.openwebui.com/features/chat/chat-export-format/)区分文件夹和归档状态，[文件管理](https://docs.openwebui.com/features/chat/files-import-export/)说明删除依赖。先提供归档、撤销误删、占用和引用位置。共享原件、导出物与可清缓存分开，不能按记录消失推断磁盘已释放 |
| B08 缺入口 · 联网查资料和读取网页 | 在[聊天材料](../src/QwenLocalChat.WinUI/MainPage.ChatFiles.cs#L48)及[API 范围](chat-api.md#L79)中未见内置搜索引擎、指定网址取正文并带出处。粘贴网址和已经读取页面是两回事 | [Open WebUI](https://docs.openwebui.com/features/web-search/)可选择搜索服务，[Cherry Studio](https://github.com/cherryhq/cherry-studio)可读网页。先做用户点名的公开网址，显示来源、时间、摘录和读取失败。确认有常用场景再做开放搜索，默认离线 |
| B09 缺入口 · 口述、听稿与外部选文 | [附件识别](../src/QwenLocalChat.Core/ChatAttachments.cs#L128)列了音视频扩展名，但当前聊天可读判断是文字或图片。[视频配音](../src/QwenLocalChat.WinUI/VideoGenerationPanel.Finishing.cs#L40)另有用途。未见聊天内听写、朗读和系统划词助手 | [Cherry Studio](https://github.com/cherryhq/cherry-studio)有选文、听写和朗读，[Open WebUI](https://docs.openwebui.com/features/voice/voice-mode/)支持语音聊天。小说先看选段朗读校稿、口述进入可改草稿能否省事。高频跨软件摘录再看快捷浮窗，避免自动读取剪贴板 |
| B10 缺入口 · 工具和外部知识源 | [MemOS 客户端](../src/QwenLocalChat.Core/MemosStdioClient.cs#L59)确实使用 MCP，但用途是已有记忆服务。未见用户给某个聊天勾选工具服务器、检查参数再运行的通用入口 | [Open WebUI MCP](https://docs.openwebui.com/features/tools/mcp/)可按聊天启用。只有确有专用来源或操作才接，先限定一个只读来源，显示发给工具什么、产生了什么。日常工作交给 Codex 的分工不变 |
| B11 按需 · 让其他软件调用现有模型 | [本地服务](../README.md#L72)已有可复用端口、模型档案和匹配检查。未见统一代理四区模型、给其他客户端分配权限和用量的网关 | [Cherry Studio](https://github.com/cherryhq/cherry-studio)另有统一网关。若只是别的软件要用本地文本模型，先验证已有回环接口。只有确实要跨应用共享多服务、控制权限和限额时再评估独立网关 |
| B12 已有 · 任务与历史找回 | [任务抽屉](../src/QwenLocalChat.WinUI/MainPage.Activity.cs#L290)能看排队与失败，[全文搜索](../src/QwenLocalChat.WinUI/MainPage.Search.cs#L35)保留原状态并定位消息，[汉化](../src/QwenLocalChat.WinUI/HanhuaPanel.Queue.cs#L34)有队列。早期报告曾把部分能力列为候选 | 保留原入口，在那里补 A10 和 A11 的取回时限、未知状态和批次进度。暂不再建另一套任务中心 |

## C　写小说、写提示词和查资料

| 编号与判断 | 本机实际做到哪一步 | 对照与采用条件 |
|---|---|---|
| C01 部分 · 章节、前情与定稿 | [创作上下文](../src/QwenLocalChat.Core/CreativeInput.cs#L13)会按作品、章号、时效取当前会话的设定，过滤未来章节。[当前稿](chat-edit-and-reuse.md#L89)按会话保存，[作品卡](2026-12-27-workspace-transfers.md#L9)可选角色和造型版本 | [Sudowrite](https://docs.sudowrite.com/using-sudowrite/1ow1qkGqof9rtcyGnrWUBS/chapter-continuity/4KL8gFeLZQ6GSBjDWtSbV6)可显式连接前章和大纲。补“这章接哪一稿、当前用哪版设定、哪些是试稿”的选择。把第 2 章限定的造型带到第 3 章应能发现，倒写第 1 章时不能提前泄露情节 |
| C02 缺入口 · 已有长稿进出 | [稿件编辑器](../src/QwenLocalChat.WinUI/MainPage.Manuscript.cs#L272)可选段排序、改稿、导出纯正文，不导出修改史。未见按章导入、指定几章组稿和重新编排整书 | [Sudowrite 导入](https://docs.sudowrite.com/using-sudowrite/1ow1qkGqof9rtcyGnrWUBS/importing-files/rbGUgrZM6tNuXFG1hjDFyS)区分原样大纲与智能提取。先用一份已有稿按标题拆章、保留原文，能重排并导出所选章。模型推测须与定稿分开 |
| C03 部分 · 让认可的设定跨会话生效 | 已有[本轮与项目约定](../src/QwenLocalChat.WinUI/MainPage.Rules.cs#L86)、会话进度和作品资料。三者作用范围不同。作者遇到改名时已有核对使用位置的办法 | [Novelcrafter](https://www.novelcrafter.com/help/docs/organization/the-extract-feature)能从聊天提取人物或情节点，[ChatGPT 项目](https://help.openai.com/en/articles/10169521-projects-in-chatgpt)可保存回答为项目来源。可在选中段落时显示它将存到哪、哪几处仍引用旧版。人物卡手改优先，不自动覆盖其他作品 |
| C04 部分 · 可填字段的提示词库 | [四区快捷模块](../src/QwenLocalChat.WinUI/StarterSettingsView.xaml#L13)、聊天指令预设、[视频模板和占位符](../src/QwenLocalChat.WinUI/RuntimeSettingsPanel.xaml#L604)均已有。未见四区通用的变量类型、必填、试填预览及修订比较 | [Open WebUI 提示词](https://docs.openwebui.com/features/prompts/)可填写变量、比较文本，[LM Studio](https://lmstudio.ai/docs/app/presets)分离推理偏好。先让同一提示词只换背景、保留人物与构图，显示实际替换差异。取消不动原稿，不强制四区共用默认值 |
| C05 缺入口 · 同题比较两种模型 | 能切换模型、另开对话和手动比较。[API 只延续当前连接](../src/QwenLocalChat.Core/ChatApiHistory.cs#L15)，切换后不一定收到同样的前情，不能视作同题实验 | [Cherry Studio](https://github.com/cherryhq/cherry-studio)、[Open WebUI](https://docs.openwebui.com/features/chat/)可并排对比。最小方案是冻结一份获准材料、列出差异和费用、按需串行跑两次、选一条继续。不得自动把另一家答案交叉发送 |
| C06 部分 · 长资料反复问 | [本地附件](../src/QwenLocalChat.Core/ChatAttachmentContextFitter.cs#L29)按词元预算裁入，能区分单文件截短、上下文截短和整份省略。会话记忆与已选文件作用不同 | [LM Studio](https://lmstudio.ai/docs/app/basics/rag)按长度选择全文或相关片段，[Open WebUI](https://docs.openwebui.com/features/knowledge/)可控制全文与检索。若反复查同一作品资料，先支持限定文件夹、更新状态、命中页段和回看原文。整篇校改仍需覆盖全文 |
| C07 部分 · Office、扫描件与识别修正 | [文件类型](../src/QwenLocalChat.Core/ChatAttachments.cs#L120)含 TXT、Markdown、CSV、PDF 等，未列 DOCX、XLSX、PPTX。[扫描件](../src/QwenLocalChat.Core/ChatAttachments.cs#L427)抽不出文字会报错。[附件预览](../src/QwenLocalChat.WinUI/MainPage.ChatFiles.cs#L48)已有只读文本及节选提示 | [Cherry Studio](https://github.com/cherryhq/cherry-studio)支持 Office 和 OCR，[Open WebUI](https://docs.openwebui.com/features/knowledge/knowledge-bases/)可比对原件和提取文本。先补常用的 DOCX 小说和表格术语，保留章、页、表名定位。改识别文字不改原件，重建前提示人工校正会否失效 |
| C08 已有 · 局部修改、另开路线 | [逐处核对与撤销](../src/QwenLocalChat.WinUI/MainPage.ManuscriptReview.cs#L43)、[引用到新对话](chat-edit-and-reuse.md#L35)、[重写成功保留修改前路线](chat-edit-and-reuse.md#L62)及[整段续聊](../src/QwenLocalChat.WinUI/MainPage.Continuation.cs#L70)都在 | [Open WebUI](https://docs.openwebui.com/features/chat/)可从任一回复处分叉。本机若常要同时写两个结局，可补“从此轮另开并排看”。现有保稿、引用用途和失败回退继续保留，不再建议从头做分支系统 |

## D　生图、视频与作品往返

| 编号与判断 | 本机实际做到哪一步 | 对照与采用条件 |
|---|---|---|
| D01 部分 · 从一张旧图找回做法 | [本地成图](../src/QwenLocalChat.WinUI/MainPage.ImageResults.cs#L116)能沿用参数，API 可沿用原稿而不虚构种子。[普通导出不附参数](../src/QwenLocalChat.WinUI/MainPage.ImageExport.cs#L200)。离开原库后，仅拿一张图不一定能继续编辑 | [ComfyUI](https://docs.comfy.org/get_started/first_generation)可从携带工作流的图片恢复，[Invoke](https://invoke-ai.github.io/InvokeAI-7/development/front-end/canvas-projects/)有独立工程。保留干净分享版，另选导出参数、模型标识、参考关系和选区。缺模型时列清，不保证同种子必得同图 |
| D02 部分 · 两个人别穿错衣服 | [作品及衣橱](2026-12-27-workspace-transfers.md#L13)能分别选人、衣、参考图，也能[按人对照和另开分支](../src/QwenLocalChat.WinUI/MainPage.ImageBoard.cs#L43)。[机位示意](../src/QwenLocalChat.WinUI/MainPage.ImageDirection.cs#L92)会转成文字，不是实际姿态约束 | [Krita AI Diffusion 区域](https://github.com/Acly/krita-ai-diffusion/blob/main/docs/src/content/docs/regions.mdx)限制提示词作用范围，[姿态与线稿控制](https://github.com/Acly/krita-ai-diffusion/blob/main/docs/src/content/docs/control-layers.mdx)解决空间关系。用两人互换左右、保留衣服和一次遮挡对照。只有现有参考图经常串人，才值得增加分区或姿态控制 |
| D03 部分 · 片中只修一处字 | 可取帧、[局部圈修](../src/QwenLocalChat.WinUI/MainPage.ImageSelections.cs#L117)、带回重拍指定镜头。[《末班渡船》记录](2026-12-27-workspace-transfers.md#L66)中首帧字对了，重拍后仍模糊，终版跟随船身和遮挡由外部后期完成 | [Kdenlive 运动跟踪](https://docs.kdenlive.org/en/effects_and_filters/video_effects/alpha_mask_keying/motion_tracker.html)可选区、跟踪、导出关键帧。先限定文字和简单标志，允许校正关键帧、时段和遮挡。再拿另一段路牌测试，比较校准总耗时、未改区域、原声和表演，不能只看首帧 |
| D04 部分 · 选中某版的画面、另一版的声音 | [本机后期](../src/QwenLocalChat.WinUI/VideoGenerationPanel.Finishing.cs#L24)有原声增益、字幕、仅换配音和另存。[实片复盘](product-direction.md#L44)记录旧配音中还混着重拍脚步声 | 从选定画面出发，分别列出环境声、独立朗读、字幕的版本和时间。只开放确有独立素材的替换。只有已混音文件时明确限制。验收可沿用初拍画面，换朗读后仍是初拍脚步 |
| D05 部分 · 版本同一处对看 | 已有[暂停对时和版本对照](2026-12-27-workspace-transfers.md#L66)、[生图对比](../src/QwenLocalChat.WinUI/MainPage.ImageResults.cs#L289)。旧作三版同步放大和独立放映是在软件之外完成 | 对容易返工的区域共用播放位置和放大框，先试两版。快切到片尾仍要选中屏幕上看到的版本，撤回可还原。离线放映仅在经常交片时考虑 |
| D06 部分 · 整段字幕翻译和导入 | [译稿与字幕](../src/QwenLocalChat.WinUI/MainPage.StudioTranslation.cs#L220)能按时段预览、另存 SRT、符合条件时重建整轨替换一句，也可接着翻下一句。尚未见外部字幕整轨导入、按段起译和逐句批审的一体入口 | [Kdenlive](https://docs.kdenlive.org/en/effects_and_filters/subtitles.html)可导入 ASS、SRT、VTT 等并在时间线上改。先支持 SRT 往返，同一段给上下文和称谓，逐句采用。检查时间重叠、越界、遮挡、手改锁与原声，烧录旧字不能靠再盖一行解决 |
| D07 部分 · 素材搬家后一次找齐 | [单片预览](../src/QwenLocalChat.WinUI/VideoGenerationPanel.Versions.cs#L146)能重选原文件，[作品目录](../src/QwenLocalChat.WinUI/MainPage.WorkIndex.cs#L197)和[参考素材](../src/QwenLocalChat.WinUI/MainPage.ImageMaterials.cs#L333)会报告缺失或发生变化 | [Premiere](https://helpx.adobe.com/premiere/desktop/organize-media/ingest-proxy-workflow/relink-offline-clips.html)可按属性找回其他素材。按作品列出所有缺件，选一次新目录，按内容摘要复核后再连接。两个同名不同图必须让人确认，不能按文件名直接替换 |
| D08 待核 · 轻重音和交付检查 | [成片检查](../src/QwenLocalChat.WinUI/VideoReviewDialog.cs#L133)已提示几乎无声、音轨错位、缺音和画面疑点。未见可按镜横向比较的电平表，不能说完全没有音频诊断 | [Premiere](https://helpx.adobe.com/premiere/desktop/add-audio-effects/adjust-volume-and-levels/monitor-volume-levels.html)回放可看电平。真实素材出现忽大忽小、过载或过轻时才增补峰值位置与原声对照。仪表不能判断台词和动作是否对上 |
| D09 已有 · 工作流缺件和跨区复用 | [导入工作流](../src/QwenLocalChat.WinUI/VideoGenerationPanel.Workflows.cs#L592)能分别报告离线检查、实时节点核查、缺节点、缺模型和不兼容连线。[画组排分镜](2026-12-27-workspace-transfers.md#L25)和[回原位](../src/QwenLocalChat.WinUI/MainPage.StudioReview.cs#L230)已有 | [ComfyUI](https://docs.comfy.org/manager/pack-management)可查缺少的节点。这里保留已有检查，不引入自动安装。真正值得查的是[跨页选材](../src/QwenLocalChat.WinUI/MainPage.StudioSend.cs#L156)中仅作对照的图片能否一路和实际提交的图片区分开 |

## E　游戏、漫画与文本汉化

| 编号与判断 | 本机实际做到哪一步 | 对照与采用条件 |
|---|---|---|
| E01 部分 · 做完多少、还有哪里看不懂 | 已有[按格式识别和写回](game-text-formats-20261211.md#L3)、[截图查漏译、检查插件、补翻译](../src/QwenLocalChat.WinUI/HanhuaPanel.Game.cs#L77)。不同引擎覆盖范围不同，某个游戏的去重文本数无法代表所有画面 | [Ren’Py](https://www.renpy.org/doc/html/translation.html)区分对白、界面字符串、图片文件和样式。汇总时分别列发现、提取、翻译、写回、启动显示和未覆盖项。图片按钮、运行时生成内容、未走分支要单列未知，不把全表填完写作全游戏完成 |
| E02 部分 · 术语有不同含义 | [术语编辑器](../src/QwenLocalChat.WinUI/HanhuaPanel.GlossaryEditor.cs#L118)提示原文重复。[本机词表解析](../../hanhua/tools/local_qwen.py#L1221)按原词保存，另有角色和位置规则。不能推断所有引擎都能按语境区分重复词 | [Weblate](https://docs.weblate.org/en/latest/user/glossary.html)区分禁用译法、不翻译和解释。先加适用角色、场景、备注、冲突预览与明确保留原词。用同字人名与普通名词验证，不能全局误替换 |
| E03 部分 · 旧译能否可靠借来 | [翻译记忆](../../hanhua/tools/translation_memory.py#L194)已能查本作决定和可选的相近例句，部分仅供参考。[复核窗口](../../hanhua/tools/rm_text_window.py#L61)有同句多处、锁定、候选、术语不一致等筛选 | [OmegaT](https://omegat.sourceforge.io/manual-snapshot/en/chapter.panes.html)显示相似译段，[Weblate](https://docs.weblate.org/en/latest/user/translating.html)可绑定截图。优先显示差异词、说话人、原图位置和来源版。若确需多项目交换，再考察标准译库导入导出。相似句不能自动覆盖人工决定 |
| E04 已有 · 游戏升级后沿用旧版 | [RPG 版本窗口](../../hanhua/tools/rm_version_window.py#L243)默认沿用人工决定，可另选普通旧译。[剧情版本窗口](../../hanhua/tools/story_edition_window.py#L153)有角色和手改、已保护、需复核、未找到等状态 | 不再建议重做迁移。从真实更新包核对新增、移位、删句、同句变分支及锁定译文。曾有模拟迁移和旧作实测，不能据此承诺所有新版本通用 |
| E05 部分 · 漫画交给外部校对再收回 | [点气泡改译](../src/QwenLocalChat.WinUI/HanhuaPanel.VisualReview.cs#L78)、[角色记忆、局部改与重绘](../../hanhua/tools/image_text_window.py#L323)、另存 PNG 已有。未见普通用户可按页和气泡稳定编号导出、回收整批原译对照的入口 | [manga-image-translator](https://github.com/zyddnys/manga-image-translator/blob/main/README.md)已有文字保存和读取选项。优先查现有工具能否无损来回。故意打乱行序、改一处气泡、换掉一页原图，确认不会按行号错写，既有排版和锁定仍在 |
| E06 缺入口 · 独立文档翻译 | [汉化页](../src/QwenLocalChat.WinUI/HanhuaPanel.xaml#L257)主要接游戏和图片，片内译稿另走作品入口。能在聊天翻文字，未见直接导入普通文件并保持段落、表格、样式的批量译后文件入口 | [Cherry Studio](https://github.com/cherryhq/cherry-studio)把文档翻译作为独立任务。若常译攻略或说明书，先试双语对照、段落对齐和原格式回写。若只是零星几句，现有聊天足够 |
| E07 已有 · 自动复核和实际显示要分开 | [规则检查](../../hanhua/tools/translation_memory.py#L46)有残留假名、数字变化、疑似漏否定等。[复核界面](../../hanhua/tools/rm_text_window.py#L123)有截图入口。随包有[二次复核代码](../../hanhua/tools/rm_second_pass.py)，不能由此断言所有任务默认执行 | [原案例与适用范围](product-direction.md)中出现过格式通过仍需润色、正文过关但按钮残留。复验应用同一原作分支看选择结果、控制符、字号、换行和称谓。先报告人工还得改几处，再决定要不要增加调用 |

## 把几件事连起来看

下面三条是建议以后验收时使用的例子。它们把上表的分项接成一次任务，方便发现每一步看似正常、最后仍需返工的地方。

1. **从一章小说到一张配图。** 作者在本机写了两个结局，手改第二个，另存一个没采用的试稿。只把第二个结局和选定人物卡送给支持相应输入的服务，改完再发回本机生图。逐步核对实际发送的段落、人物卡版本、没选的试稿、模型来源和总请求数。正常对照是直接问一句普通问题，仍然无需选作品或点额外确认。当前在 A03、A05 处就需要手动搬运。
2. **从一组成图到隔天继续剪片。** 选第三张图做首帧，另选一张只作对照。给第二镜换招牌，声音沿用初拍版。服务一旦返回任务编号就中断等待，重开后只查原单。取回结果再把作品副本换目录打开。统计生成、查询、下载各几次，核首尾帧、实际声音、字幕时段和选中版本。未收到编号、同名不同内容的素材分别作反例。当前有查单和单片重定位，缺少完整的时限与作品迁移检查。
3. **从旧版游戏到新版和截图校对。** 同一句分给两个角色，一处手改并锁定，另一处不动。新版把对白移位、新增菜单、保留一张旧图。先核迁移建议，再翻新增内容，故意让一次请求失败。看哪些句子、术语会外发，已成功的批次有没有重复付费，最后进对应分支核对控制符、称谓、选项和图片文字。现有迁移、复核和截图工具先用足，缺口落在覆盖说明、同词异义和失败批次的处理上。

## 取舍与下次核对

**先借做法。** 本机已能保存独立模型、草稿、版本、回答依据和待查询任务。优先让这些记录在用户做决定时可见。只有客户端自己掌握的部分，例如某条手改、哪一稿获准发送、某个外部结果属于哪次生成，应由本机维护。模型支持什么、哪些错误可以细分、有没有实际费用，优先照供应商返回。没有返回就留未知。

**保留独立工具的用途。** 重度多轨剪辑、图层绘画、翻译协作和通用代理可先沿用各自成熟工具。优先改善可编辑文件的进出。只有反复来回仍损失版本、时码或人工修订，才考虑把相关一步搬进客户端。本轮未选择新的运行依赖，也未评估某个整套软件能长期替代 Local AI。

**避免下一次又漏掉一整类。** 每增加一种模型、工作区或外部服务，用同一份样本检查首次准备、选择、实际输入、费用与中断、产物归属、局部修改、搬家重开和删除范围。每步回答三件事。用户眼前选了什么？模型或工具实际收到了什么？第二天还能否从原位置接着做？遇到无法核对的字段就列清限制，别以按钮存在或一次成功结束。此项为调研建议，未改维护流程或加入自动任务。

**顾问意见。** DeepSeek（deepseek-flash）建议按真实任务连查上下文、版本、云端计费和中断恢复，并用断网、切换、额度耗尽做反例。采纳任务串联和风险排序。未采用只深查前三条的范围限制，因为本次要广泛查漏。未把自动降级设为默认，改投服务可能改变资料去向和费用。若后续证实只做单区任务、很少切云，优先级应转向该区素材和交付格式。
