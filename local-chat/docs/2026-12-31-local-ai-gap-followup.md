# Local AI 查漏后的使用入口与复验

[最初的 52 项对照](2026-12-31-local-ai-product-gap-research.md)记录的是查漏时的版本。下表给出改动后的用法和边界。最后一列链接到直接相关的测试或实现，便于下次复查。本机的初轮记录<!-- local record: ../../../../artifacts/local-ai-gap-20261231/更新记录.md -->、按用途复查<!-- local record: ../../../../artifacts/local-ai-fit-20270101/更新记录.md -->记录了同版实测范围，两份记录均未随仓库发布。

日常从[维护 SOP](local-ai-maintenance-sop.md#对照成熟产品查漏)进入。云端使用先看[连接与发送范围](chat-api.md)。普通对话默认在本机，新建草稿、切换模型和导入副本都不代替发送确认。

## A　API 从选模型到取回结果

| 操作 | 当前入口与做法 | 复验时容易漏掉的条件 | 对照与复查 |
|---|---|---|---|
| A01 模型目录 | 把服务声明、当前客户端能提交的内容和这条连接最近试过的格式分开列。目录缺字段保留未知。 | 重新取目录后手填值不丢。对照图文与纯文字输入、输入上限和总量。只改显示名称保留记录，改密钥、协议或地址不沿用旧回执。 | [百炼](https://help.aliyun.com/zh/model-studio/list-models) · [Claude](https://platform.claude.com/docs/en/api/models/list) · [测试](../tests/WorkspaceWindowProbe/api_evidence.py) |
| A02 试发 | 本机组包、取目录和发送样例分别操作。文字、带图、生成、编辑、译文列表和视频分开验。 | 取消试发应为零请求。2 秒视频取得文件头只证明链路，画质、可播放性和真实费用另核。 | [万相视频](https://help.aliyun.com/zh/model-studio/wan3-video-generation-api-reference) · [测试](../tests/WorkspaceWindowProbe/api_evidence.py) |
| A03 接续与停止 | 在「查看 API 发送范围」核对断点。停止、断流或达到上限后保留未完成标记。普通追问不自动引用半截回复，上下文已满时先缩短前文。 | 用「下次不带旧问答」隔开两个结局，分别核对普通追问、明确续写和对比另存实际带的消息。撤回 A 的改稿，切到同名 B 并重开。普通发送不能带出改稿，回 A 主动取回后仍可编辑。 | [Claude 停止原因](https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons) · [对话状态](https://docs.openwebui.com/features/chat/) · [测试](../tests/WorkspaceWindowProbe/chat_api_interruptions.py) |
| A04 改温度 | 修改模型参数时显示影响。只改请求参数，可核对后临时接续一次，重开不默认同意。 | 改服务名、只改温度、换密钥逐一对照。核准后追问“重写之前的结尾”，预览和实收应一致。换密钥不能沿用旧范围。 | [参数预设](https://lmstudio.ai/docs/app/presets) · [测试](../tests/WorkspaceWindowProbe/chat_api_history_choices.py) |
| A05 指定资料 | 确认引用、当前稿或一份附件中的选段。PDF 先选页。支持图片的连接可确认单图。发送章节选段时，可以再选一张固定卡。 | 确认页核全文、版本和连接。整章要手动全选。重开后编辑或撤回不带旧材料。本机记忆和自动检索不随请求发送。 | [OpenAI 图片输入](https://developers.openai.com/api/docs/guides/images-vision?api-mode=responses) · [测试](../tests/WorkspaceWindowProbe/chat_api_context_probe.py) |
| A06 长文 | 发送前展示文字估算、可比较的模型上限和输出预留。区分输入上限与上下文总量。 | 没有可比上限时显示未知。图片和消息结构未计入估算，不能当作服务端精确词元数。 | [模型可用上限](https://platform.claude.com/docs/en/api/models/list) · [实现](../src/QwenLocalChat.Core/ApiContextBudget.cs) |
| A07 回执与费用 | 从模型菜单查「API 用量与请求记录」。试发与已存模型的连接、协议、密钥和参数一致时可按模型查询。视频查单与提交分列。 | 查单重复回报的时长和费用只计入对应的唯一提交，无法归属的在查单明细另看。已收到回答，输出或费用也可能只有中途值。两项分别标明，输出只有中途值时不估全程。缺报也可能计费。 | [OpenAI 流式规范](https://developers.openai.com/api/reference/resources/chat/subresources/completions/streaming-events/) · [OpenRouter 用量尾条](https://www.openrouter.ai/docs/api_reference/streaming) · [结束原因与编号](../tests/QwenLocalChat.Tests/ChatApiUsageChoiceTests.cs) · [测试](../tests/WorkspaceWindowProbe/api_evidence.py) |
| A08 整批上限 | 生图按张，翻译按任务累计请求次数。发出前先占用名额，恢复时继续计数。 | 预算耗尽保留已完成项。先核账，另行确认提高次数。次数不保证实际扣款金额。 | [服务端限额与应用提醒](https://openrouter.ai/blog/tutorials/llm-cost-per-customer/) · [测试](../tests/WorkspaceWindowProbe/hanhua_api_guard_probe.py) |
| A09 限流 | 单次 429 可在用量记录里复查过快、余额、项目等原因和当时的等待建议。未说明的标为原因未明。汉化批次按类别计数。 | 四种 429 后成功，换语言重开。混合批次另含 401。核对总数、时间、未分类旧记录和原接收端。保留可用的请求编号，不存原始错误体，不自动重投。 | [官方错误码](https://developers.openai.com/api/docs/guides/error-codes) · [百炼](https://help.aliyun.com/zh/model-studio/error-code) · [实现](../src/QwenLocalChat.Core/ApiLimitNotice.cs) |
| A10 原单取片 | 有编号从原稿或任务入口查单，任务时限和下载时限分别显示。旧成片、待查任务同时可见。保存作品后可打包带走。 | 核对生成、查询、下载次数。恢复后仍用当时的首帧和成片，不在新副本续跑旧单。无编号先核对，不能推测未受理。 | [万相 3.0](https://help.aliyun.com/zh/model-studio/wan3-video-generation-api-reference) · [测试](../tests/WorkspaceWindowProbe/api_recovery_return.py) |
| A11 中途失败 | 在「核对 API 内容」看原连接、文件位置和上下句。已收未存的译文有暂存时可核对后填回。RPG 单一位置的多条空译文可合并核对，保存失败时分开看已存和未确认项。多处同文按角色逐个补译。最后一次请求丢回包时，批次与原位置都可确认才允许逐处补译。手填保存受阻时可以重新核对，文件已变则保留草稿供复制。 | 按图 3/4、翻译 7/10 打断。图分已存、已收未存、未知和未发，切回本机再重开。补完第四张后回看第三张，核账提示仍在，不能再补一次。分别验锁表和断线，核对手改后只续未发的三批。撤掉同文一处手改，再开另一稿，同一句不能重投。单独重译失联，核同表另一稿只点其他项、主译同一项、核清后重开。菜单未换行却改跳转时，核实际传送指令、旧副本和接收次数。混合语种验后续语种未发。暂存不随作品和全库迁移。 | [HTTP 重试规则](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2) · [API 复核](../tests/WorkspaceWindowProbe/api_recovery_review.py) · [旧单](../../hanhua/tools/test_api_legacy_reply.py) · [菜单](../../hanhua/tools/test_rm_upgrade_relay.py) |
| A12 编辑连接 | 未保存的表单在切目标前可先处理。选用与编辑连接分开，等待中的草稿可选另一条已存服务。 | 试已有项、新服务、新模型和关闭。临时密钥不串地址。排队期间草稿选 B，管理打开 B，未更新仍按原单 A。保存成功但选用失败，回填后提示仍需可见，重试不得多出同名连接。 | [Windows 对话框](https://learn.microsoft.com/en-us/windows/apps/develop/ui/controls/dialogs-and-flyouts/dialogs) · [测试](../tests/WorkspaceWindowProbe/hanhua_queue.py) |
| A13 生图与局部修改 | 选尺寸、质量和参考图。局部修改发送原图与透明蒙版，收到后本机合成受保护区域。 | 在图角和中央各框同样大小的矩形，反选后按输入位置逐像素核保护区。网关还须兼容相应请求及 PNG 返回格式。服务回报模型名时，分别核别名对应的已公布快照、明确指定版本和其他模型。 | [图像模型快照](https://developers.openai.com/api/docs/models/gpt-image-2) · [Images 官方指南](https://developers.openai.com/api/docs/guides/image-generation) · [实现](../src/QwenLocalChat.Core/ImageProtectedEdit.cs) · [边界测试](../tests/QwenLocalChat.Tests/ImageApiMaskTests.cs) |
| A14 视频参考 | 单镜头可选首尾帧或参考图。支持的万相文字模式可填获准访问的 HTTPS 音视频链接。 | 验证发出的画幅、时长、链接的适用组合及重开后清空。不会代为上传电脑里的录音。 | [万相参考](https://help.aliyun.com/zh/model-studio/wan3-video-generation-api-reference) · [实现](../src/QwenLocalChat.WinUI/VideoGenerationPanel.ApiReference.cs) |
| A15 翻译语境 | Qwen-MT 可加本次明确填写的英文领域提示和双语例句。两种翻译协议只取本批命中的普通术语。本机旧页推断名和角色备注不外发。 | 用同词不同角色和控制符核对收件。空例句不得自动补入本机译库。 | [Qwen-MT](https://help.aliyun.com/zh/model-studio/qwen-mt-api) · [测试](../tests/WorkspaceWindowProbe/hanhua_api_batch_probe.py) |
| A16 供应商特例 | 保留各工作区的独立连接、模型和凭据。可核对协议与受影响的稿件。 | 按需保留。出现真实服务必须使用的认证、路由或留存限制再单独接入，未提供任意请求头和通用代理。 | [OpenRouter 路由](https://openrouter.ai/docs/guides/routing/provider-selection) · [实现](../src/QwenLocalChat.Core/ChatApiProtocolInfo.cs) |

## B　本机准备、资料与恢复

| 操作 | 当前入口与做法 | 复验时容易漏掉的条件 | 对照与复查 |
|---|---|---|---|
| B01 首次准备 | 从设置按任务核对已就绪的部件、缺件、来源与验证方式，已有 GGUF 沿用手选和分片检查。汉化在「脚本来源」选「随应用」时，游戏、图片和复核都跟随安装包更新。工作目录、解释器、词典和插件保留。用[旧入口对照](local-ai-maintenance-sop.md#汉化脚本与旧入口)检查同名异版。 | 文件存在与模型实跑分开报告。没有接入后台模型商店或自动下载。 | [LM Studio](https://lmstudio.ai/docs/app/basics/download-model) · [测试](../tests/WorkspaceWindowProbe/local_setup.py) |
| B02 预估占用 | 在「推理后端与启动」按当前上下文和并发估算，刷新时查内存、显存和磁盘。 | 改两项草稿再对比。采样含其他应用。估算不保证可运行，不能自动关闭已有服务。 | [LM Studio 估算](https://lmstudio.ai/docs/cli/local-models/load) · [实现](../src/QwenLocalChat.Core/LocalSetupResources.cs) |
| B03 带走作品 | 从「我的作品」选作品打包。核对原件、选区、版本和缺件。恢复后在新目录续改。 | 移走原件改第二镜。同名图按内容核对。队列里或提交前另改的草稿不应夹带。缺原件或校对资料时按实际可用范围处理。 | [Kdenlive](https://docs.kdenlive.org/en/project_and_asset_management/file_management/archiving.html) · [测试](../tests/WorkspaceWindowProbe/portable_commit_scope.py) |
| B04 全库与历史 | 空白首页从会话操作进「作品与往返 → 我的作品 → 备份与导入」。可备份四区记录、归档、回收站，或单独导入对话历史。先验证和预览，再恢复副本。 | 核对同名作品、冲突编号、旧包、手改与缺件。文件校正可能带进整份原件。保留原库，连接密钥、运行中任务和模型不迁移。 | [Cherry Studio](https://github.com/cherryhq/cherry-studio) · [测试](../tests/WorkspaceWindowProbe/portable_shelf.py) |
| B05 临时试聊 | 对话「更多 → 会话与连接 → 新建临时对话」。丢弃后不进入常规历史。主动转存时保存对话。从临时稿直接引用，或从当前稿的回答再次引用到新稿时，保留选段，来源用「临时对话」，不借第一问起标题。 | 重开查会话、输入记录和日志。服务方留存、已经复制或主动另存的内容不能随临时稿撤销。 | [ChatGPT 临时聊天](https://help.openai.com/en/articles/8914046-temporary-chat-in-chatgpt) · [测试](../tests/WorkspaceWindowProbe/privacy_history.py) |
| B06 记忆来源 | 「本次回答依据 → 管理记忆与约定」可核对、停用和恢复来源。「本次忽略」只管下一条，跳过旧问答、自动记忆和从旧问答推断的进度，保留手选材料、手动确认的进度和本次更正。如果这次补填了待定的下一步，没展示的历史更正仍留到下次核对。 | 来源混合或无法核准时按整组跳过。MemOS 原记录、当前聊天里已有的文字和在途请求不会被删除。 | [ChatGPT 记忆管理](https://help.openai.com/en/articles/8590148-memory-in-chatgpt) · [实现](../src/QwenLocalChat.WinUI/MainPage.MemorySources.cs) |
| B07 误删与空间 | 在对应区按 Ctrl+K 进入「归档与找回」，查看共享文件、归档和回收站。 | 核对稿件编号、共用文件和恢复后原文。换首帧后还要看旧版本、可切回草稿、分镜和待查原单是否占用同一文件。移除历史不承诺释放原图、导出或缓存占用。 | [Open WebUI](https://docs.openwebui.com/features/chat/chat-export-format/) · [测试](../tests/WorkspaceWindowProbe/privacy_history.py) |
| B08 读取网页 | 在「更多 → 引用资料 → 读取公开网页」填入网址。读取后手选段落，或用「粘贴摘录」离线整理。读取受阻也能改用粘贴。 | 手动来源标为未联网核验。取消或切稿不带走内容。改文与原选段分开，确认发送时核对正文和去参数的网址。网页内容不授予工具权限。开放式搜索按需保留。 | [Open WebUI](https://docs.openwebui.com/features/web-search/) · [Obsidian](https://help.obsidian.md/web-clipper/variables) · [测试](../tests/WorkspaceWindowProbe/chat_webread_probe.py) |
| B09 听稿与口述 | 选中正文、手改段落或输入内容，选已装声音，按 0.8 至 1.5 倍速朗读。也可配合系统听写，核对后手动追加。 | 换选段保留语速，重启后默认 1 倍。停止、关闭和切稿释放播放，原输入和选文保留。没有后台监听。 | [Cherry Studio](https://github.com/cherryhq/cherry-studio) · [测试](../tests/WorkspaceWindowProbe/chat_voice.py) |
| B10 外部工具 | 保留专用的记忆服务、用户指定的网页及本机资料入口。 | 按需保留。确有还缺的来源，再为单一只读服务核参数、权限和收件，未开放通用 MCP 服务器配置。 | [Open WebUI MCP](https://docs.openwebui.com/features/tools/mcp/) · [实现](../src/QwenLocalChat.Core/MemosStdioClient.cs) |
| B11 本机文本服务 | 提供已有回环服务的只读检查，查看配置和当前服务是否匹配。 | 不借检查自动启动模型。需要共享多个服务、独立权限和限额时再评估网关。 | [Cherry Studio](https://github.com/cherryhq/cherry-studio) · [实现](../src/QwenLocalChat.Core/LocalSetupProbe.cs) |
| B12 找回任务 | 沿用任务抽屉、历史搜索和汉化排队入口，补待查原单、当前状态和稿件区分。 | 带旧成片同时挂一笔新单。回去时应能查原单，不能把旧成片当作本次结果。 | [Open WebUI](https://docs.openwebui.com/features/chat/) · [实现](../src/QwenLocalChat.WinUI/MainPage.Activity.cs) |

## C　写作和查资料

| 操作 | 当前入口与做法 | 复验时容易漏掉的条件 | 对照与复查 |
|---|---|---|---|
| C01 章节与前情 | 在「章节与组稿」留试稿、定稿和指定前情。本机写作与发送到 API 分开。选中 API 后，手动选段并核对，编辑同一提问会回到原版章节。 | 换定稿后检查关联后章，倒写不引后文。API 只收手选文字、指定卡、本次要求。拒绝后可取回要求，重新选段、选卡再确认。另开本机分支时，自动进度和角色设定也跳过这一次的选段要求。普通对话中已确认的设定仍可沿用。 | [Sudowrite](https://docs.sudowrite.com/using-sudowrite/1ow1qkGqof9rtcyGnrWUBS/chapter-continuity/4KL8gFeLZQ6GSBjDWtSbV6) · [测试](../tests/WorkspaceWindowProbe/chapter_api_selection.py) |
| C02 长稿进出 | 导入 TXT 或 Markdown 按标题分章，确认后入库。按需选稿重排，另存 UTF-8 副本。 | 第三章移到第一章前再导出。原文、未选章节、旧文件和原会话均保留，不承诺原编码。 | [Sudowrite 导入](https://docs.sudowrite.com/using-sudowrite/1ow1qkGqof9rtcyGnrWUBS/importing-files/rbGUgrZM6tNuXFG1hjDFyS) · [实现](../src/QwenLocalChat.Core/ChapterImport.cs) |
| C03 作品设定 | 从章节或消息选段保存有出处的设定，限定适用范围并追到旧版。章节 API 可在该章的固定资料里单选一张。 | 同名作品与同号结局各放不同细节。卡片已更新时同时核固定版本和最新版，用接收内容证明只带选定版本。 | [Novelcrafter](https://www.novelcrafter.com/help/docs/organization/the-extract-feature) · [实现](../src/QwenLocalChat.WinUI/MainPage.ChapterApiSelection.cs) |
| C04 提示词模板 | 从草稿或已有快捷模块试填显式字段，核对差异再填回。原有普通花括号仍按文字处理。 | 只换背景，人物与构图不变。取消后草稿不变，既有模板、四区独立选项和撤销继续可用。 | [Open WebUI 提示词](https://docs.openwebui.com/features/prompts/) · [测试](../tests/WorkspaceWindowProbe/prompt_fields.py) |
| C05 同题对比 | 从模型菜单选两个已存 API 模型，分别核准同一问题和引用，先 A 再 B。可看差异和用量，选一份沿用。 | 只发 A 不得触达 B。A 的回答不能加入 B 请求。未提供同时加载两套本机大模型。 | [Cherry Studio](https://github.com/cherryhq/cherry-studio) · [测试](../tests/WorkspaceWindowProbe/chat_api_comparison.py) |
| C06 反复查资料 | 「更多 → 引用资料 → 本机资料夹」选文件或资料夹，查命中位置和原文，加入选段或可容纳的全文。 | 在同名文件间筛选或更新时，所选位置仍匹配且原件版本未变就保留该处。换源或切稿后核对。摘录是当时的副本，局部命中不能证明全文已经校改。 | [LM Studio](https://lmstudio.ai/docs/app/basics/rag) · [测试](../tests/WorkspaceWindowProbe/chat_library.py) |
| C07 识别校正 | 按页段、表格或幻灯片核对可提取正文。扫描图片另选并用本机识别，可改提取副本。 | 来源、位置和原文匹配才复用手改。更新章节标题后核对正文里的位置，加入全文时连回长段。原件变化时保留旧校正供核，空白页或超限不能冒充全文。 | [Cherry Studio](https://github.com/cherryhq/cherry-studio) · [实现](../src/QwenLocalChat.Core/DocumentLibrary.cs) |
| C08 保稿和分支 | 继续用原来的局部改写、另存和撤销，章节另存试稿，另有同题对比。 | 改到一半取消、占用时重读，再查原稿。没有另造一套分支树。 | [Open WebUI](https://docs.openwebui.com/features/chat/) · [实现](../src/QwenLocalChat.WinUI/MainPage.Revisions.cs) |

## D　生图、视频与交付

| 操作 | 当前入口与做法 | 复验时容易漏掉的条件 | 对照与复查 |
|---|---|---|---|
| D01 复用旧图做法 | 「图片与做法」包把成图、制作记录和可收集的引用一起带走。普通分享路径保留。 | 移走原图，打开恢复副本核对参数和缺件。重新选服务后按[原批次可继续的张数](chat-api.md#继续停止和恢复)检查，不用副本里少了几张来推断。普通分享不附带整部作品。同种子不保证同图。 | [ComfyUI](https://docs.comfy.org/get_started/first_generation) · [实现](../src/QwenLocalChat.Core/PortableArchive.Assets.cs) |
| D02 人物与服装 | 沿用分人选衣、参考图、分支和对照。机位示意提供文字描述。 | 保留现有路径。只有两人换位、遮挡等实拍样本反复串人，再试分区或姿态约束。本轮未做真实双人出图评价。 | [Krita AI Diffusion 区域](https://github.com/Acly/krita-ai-diffusion/blob/main/docs/src/content/docs/regions.mdx) · [实现](../src/QwenLocalChat.WinUI/MainPage.ImageDirection.cs) |
| D03 片中改字或标志 | 从成片选时段、位置、关键帧和遮挡，用文字或 PNG 另存。能核准来源时，后续移动标志会从干净底片重做。 | 换朗读、重开再移位，核对旧标志、遮挡和音频。中途裁剪或变速等无法继承的改动需回到可确定的旧版。 | [Kdenlive 运动跟踪](https://docs.kdenlive.org/en/effects_and_filters/video_effects/alpha_mask_keying/motion_tracker.html) · [测试](../tests/WorkspaceWindowProbe/video_precision.py) |
| D04 跨版本换朗读 | 保留所选画面，另取有独立录音的一版，核对时长、分镜切点和对应语句后另存。 | 仅有混音、同总长不同切点分别核对。另测带独立录音和移动标志的作品搬家，移走原图、成片和录音再改位置。不能从混音里还原干声。 | [Kdenlive 音轨](https://docs.kdenlive.org/en/cutting_and_assembling/right_click_menu.html) · [测试](../tests/test_video_sign_voice.py) |
| D05 同一处对看 | 两版按共同时间定位、同步放大，可单选音源。先核对来源文件，失配时保留旧对照。 | 同名替换后核对原播放器、所选版与草稿。用于人工对照，不承诺两个播放器逐帧硬同步。 | [Premiere 对照](https://helpx.adobe.com/premiere/desktop/edit-projects/compare-edits-to-source-clips/compare-edits-to-clips-in-the-program-monitor.html) · [测试](../tests/WorkspaceWindowProbe/video_precision.py) |
| D06 整轨字幕 | 在作品的「译稿与字幕」导入 SRT。按选段在本机起译，逐句采用、手改锁定和另存。 | 重复句分开处理。核时码、行数、锁定、取消与重开。烧在画面里的字需要另行修正。 | [Kdenlive](https://docs.kdenlive.org/en/effects_and_filters/subtitles.html) · [测试](../tests/WorkspaceWindowProbe/subtitle_track.py) |
| D07 批量找回素材 | 在打包预览中选本机文件夹，按内容摘要核对下属目录里的缺件，确认后生成新包。 | 错图与原图同名会跳过，改名但内容没变可找回。没有可靠摘要时仍报缺失，保留原工程。重开后只改第二镜，核对首镜和原件。 | [Premiere](https://helpx.adobe.com/premiere/desktop/organize-media/ingest-proxy-workflow/relink-offline-clips.html) · [测试](../tests/WorkspaceWindowProbe/portable_archive.py) |
| D08 声音检查 | 在原成片检查里看采样峰值与出现位置，跳转后可对比两个版本的音轨。 | 静音、过载、切换音源分别核。采样峰值不能代表感知响度，口型与台词仍需看实际镜头。 | [Premiere](https://helpx.adobe.com/premiere/desktop/add-audio-effects/adjust-volume-and-levels/monitor-volume-levels.html) · [实现](../src/QwenLocalChat.WinUI/VideoReviewDialog.cs) |
| D09 跨区选材 | 手选原回复送到插图草稿。生图选第三张作首帧，对照图不参加提交。取回后存入作品，再从恢复副本打开影片。 | 换连接和重开后按原回复编号、首帧及成片摘要核对。缺工作流依赖时明确提示，不自动安装。 | [ComfyUI](https://docs.comfy.org/manager/pack-management) · [测试](../tests/WorkspaceWindowProbe/api_recovery_return.py) |

## E　游戏、漫画和文档翻译

| 操作 | 当前入口与做法 | 复验时容易漏掉的条件 | 对照与复查 |
|---|---|---|---|
| E01 游戏翻译覆盖 | 从汉化任务看本次提取、旧译和实际写入。记录与任务、运行和统计单位一致才采用，缺证显示未知。 | 将另一轮报告放进同一目录，另测任务离开最近列表、负数和非整数。写入次数不能换算成整部游戏覆盖率，未走分支和图片按钮另验。 | [Ren’Py](https://www.renpy.org/doc/html/translation.html) · [测试](../tests/WorkspaceWindowProbe/game_ready.py) |
| E02 同词异义 | 在任务术语编辑器写角色、场景、备注和是否保留原文。使用本版脚本的本机 RPG 只在原句和限定条件都符合时应用。已有自选目录可在设置 → 汉化模型 → 脚本来源选「随应用」，保存后再用。 | 同名不同角色分开，范围相同但译法不同才提示冲突。同名菜单通向不同地点时，核对各自的写入和重开。保留原文时改备注，取消保留后仍能找到备用译法。其他引擎不接收角色和场景限定。自选旧脚本能否应用规则要另验。 | [Weblate](https://docs.weblate.org/en/latest/user/glossary.html) · [脚本选择](https://www.jetbrains.com/help/idea/typescript-support.html) · [术语](../tests/WorkspaceWindowProbe/context_glossary.py) · [切换与重开](../tests/WorkspaceWindowProbe/hanhua_tool_source.py) |
| E03 旧译可否借用 | 在「本作记忆」核对确认时的角色和出处。游戏里查原段，漫画按页和气泡查原图。旧译由人选择。 | 让另一角色说同一句，再替换原件或更换说话人。缺失的出处不能用当前版本补猜，参考项不能覆盖手改。 | [OmegaT](https://omegat.sourceforge.io/manual-snapshot/en/chapter.panes.html) · [测试](../tests/WorkspaceWindowProbe/example_origin.py) |
| E04 游戏升级 | 在 RPG 正文复核中对比旧版。查看可沿用的手改、候选、冲突和未找到位置，确认所选项目后再写回副本。 | 旧工具用副本名前 80 个字符命名工作目录。核对来源相符和同前缀的另一作。同句不同角色、改过分支目标、原有锁、移位和新增项分别核对。删掉手改过的一句，或在前面插一段让另一句占据旧位置，都不能凭位置沿用。先核原位，再核双方都能唯一对应的移位。旧记录中有一条位置损坏，另有证据的旁句仍要能单独核对。原目录换过游戏版本时，按正文、说话人、头像和动作核对改译与角色资料。旧改译未能核对时保留副本，为新版另建任务再对比。文字先入复核记录，贴图确认后直接写副本。合成用例不代表实际游戏显示。 | [Unity 词条编号](https://docs.unity3d.com/ja/Packages/com.unity.localization%401.4/api/UnityEditor.Localization.Plugins.CSV.Columns.KeyIdColumns.html) · [实现](../../hanhua/tools/test_rm_upgrade_relay.py) |
| E05 漫画交接 | 在「图片复核 → 校对表」导出 CSV，勾选采用回稿。需要接着改图时打包作品或备份全库，预览里区分带校对稿和只带结果的项目。 | 移走原目录，用副本改第二页同句再重开。旧工具目录缺校对脚本时，可在汉化设置改选随应用脚本，工作目录沿用原位置。核对角色、气泡、样式、锁定、原图与成品。区分当前词表、已出图的字和未写草稿。改回成品用字后重开，核对同页、邻页的待写状态及实际字形。分开核原页没译、旧用字查不清和新稿待写。旧页上缺用字记录、换底图或移过气泡时，不能只看当前词表就报已写。保留现译后也要看待核原因和确认写回的字形。 | [manga-image-translator](https://github.com/zyddnys/manga-image-translator/blob/main/README.md) · [测试](../tests/WorkspaceWindowProbe/portable_comic_window.py) |
| E06 文档翻译 | 在汉化的「文档翻译」导入 DOCX、TXT、Markdown。按原段或表格位置对照，可本机翻译或手改，确认后另存。 | 重复句只选第二处，重开核对样式、未确认处和原件。Markdown 完整、折叠和快捷引用链接改显示文字后，核对目标地址和标题中的变量、转义括号。旧稿与备份按原分段复核末处手改，留意方括号里的待填项。复杂格式按实际可译片段处理。 | [Cherry Studio](https://github.com/cherryhq/cherry-studio) · [测试](../tests/WorkspaceWindowProbe/document_translation.py) |
| E07 实际显示 | 保留规则复核和截图入口。先查漏句、称谓、数字和控制符，再按实际分支看按钮、换行和选择结果。 | 现有能力。报告写入和自动复核不能代表实机通过。不同游戏与画面尺寸须分别取证。 | [Unity 显示检查](https://docs.unity3d.com/ja/Packages/com.unity.localization%401.4/api/UnityEngine.Localization.Pseudo.PseudoLocale.html) · [实现](../../hanhua/tools/rm_text_window.py) |
