# Local AI 维护与更新总 SOP

适用于 Local AI Windows 客户端、配套模型服务、视频和汉化工具。**先确定这次要交到哪一步，再按改动选择检查。** 每轮只留一份更新记录，写明实际运行版本、候选版本、验证结果和回退位置。本文保存做法，具体版本号留在当轮记录里。

[确定范围](#确定范围) · [核对现状](#核对现状) · [按改动选择验收](#按改动选择验收) · [构建和验证候选版](#构建和验证候选版) · [安装与回退](#安装与回退) · [公开发布](#公开发布) · [更新记录模板](#更新记录模板)

**常用走法**

- 本机日常更新默认[按改动和关联风险选测](#按改动选择验收)。单项直接验，定版候选用 [`-Scoped`](#候选验收与续测) 合并相关检查。同包且条件相符的本机安装可[复查安装差异](#日常安装)。连续验收和公开发布单列。
- 修一个问题，先填原例、新例和正常对照，按表选相关测试，交付时注明测的是哪个版本。
- 准备下一版，先读上次的更新记录和本机安装状态。若上一份候选尚未装到本机，先查它与当前源码的差异，避免以旧安装为起点遗漏已经交付的修改。
- 只安装之前交付的包，从[日常安装](#日常安装)开始。沿用那次的清单和校验值，不必再编译客户端。

## 确定范围

新增功能和优化已有功能，都先按[可视化操作与编辑](workspace-ui-sop.md#可视化操作与编辑)核对日常入口。在更新记录中交代哪一步可以直接在对象上完成、怎样避免改错对象，或保留集中设置的理由。验收按这次实际改变的操作选择。

推荐功能、增改入口、改变默认行为或扩大自动处理前，按[本机使用定位](product-direction.md#本机使用定位)核实用户在哪个客户端做什么，哪一步值得改。优先级按实际用途和重开条件判断。把举例说明的体验和要开发的功能分开。普通聊天问题另按[普通聊天怎么验](product-direction.md#普通聊天怎么验)处理。

复用以前看过的教程、界面样稿、模型对照或测试输入时，从[本机优化参考素材](../../../../local-ai/参考素材/README.md)按问题找原件和当时的实测。外部示例只提供参考，界面验收仍以[工作区 UI SOP](workspace-ui-sop.md)中选定的样稿和后续决定为准。

先从实际入口或交付结果独立找出受影响对象，再与改动记录核对。方向和长期约定发生变化时，由本次改动者从决定依据追到日常入口、实现、验收、[维护快照](#核对维护快照)与下一次接手的项目指引。按用途逐项判定哪些随动、哪些保留原约定。定位和取舍只在产品方向原文维护，其他入口引用它。若其中一处仍会引导旧做法，先修正并复验，再报告覆盖。纯修复和例行构建按实际影响检查。

| 这轮要做什么 | 从哪里开始 | 做到哪一步可以交付 |
|---|---|---|
| 更新说明、流程或验收文档 | 对照现行代码、参数和实际入口 | 链接可达，示例可解析，安全的只读步骤已实跑。无需发布应用 |
| 更改本机配置、模型或工作流 | 记录原档案、配置路径、进程归属与可恢复副本 | 用所选档案做一次真实任务，重开后选择保留。只换配置时无需重打包 |
| 修缺陷、加功能、改界面 | 复现旧问题，确认共享逻辑、独立选择与保存格式 | 代码与对应测试通过，写清验证用的是源码、暂存版还是安装版 |
| 交安装包 | 在上述基础上冻结输入，选定版本 | 交付可核对的安装包、清单、候选实测和未验项。当前安装状态单列 |
| 替换日常安装 | 确认用户允许升级和关闭客户端，准备上版及数据恢复办法 | 安装前验原问题，安装后静态核对版本、文件、快捷方式、工作区指针和数据 |
| 公开发布 | 使用已确认的提交和对应的 Windows installer 工作流 | 归档一致且获准发布后，再核对公开下载物和更新说明 |

接单时用一句话写下“从哪个入口，拿哪份输入，做什么，最后应当看到什么”。把以下三项填进[更新记录](#更新记录模板)。

1. **原例**。保留旧版能重现的输入、动作和错误结果。遇到等待，分别记录操作反馈、可继续操作和真实完成的时间。
2. **新例**。改变一个会影响判断的条件，例如换同名会话、切换顺序、另一种主题或移动输出文件。先写出预期。
3. **正常对照**。列出不能跟着改变的选择，例如独立背景、其他模型档案、别的任务或已经校对的译文。

## 核对现状

本文 PowerShell 片段从仓库的 `local-chat` 目录执行。首次配置源码环境看[部署指南](../../docs/deploy-local-ai.md)，普通用户安装看[安装版说明](windows-installer.md)。先看 Git 工作树与本地改动，再读取安装记录。下列命令不启动应用。

```powershell
git rev-parse --show-toplevel
git rev-parse HEAD
git status --short -- . ../runtime ../hanhua ../scripts ../.github/workflows
. .\tools\get-installed-release.ps1
$installed = Get-LocalAiInstalledRelease
if ($installed) {
    $installed | Format-List Source, InstallLocation, Executable, Version
    Get-FileHash -LiteralPath $installed.Executable -Algorithm SHA256
} else {
    Write-Output 'No ordinary installation found'
}
Get-Process -Name QwenLocalChat.WinUI -ErrorAction SilentlyContinue |
    Select-Object Id, Path, FileVersion
Get-StartApps | Where-Object { $_.Name -eq 'Local AI' }
Select-String -Path .\tools\build-release-installer.ps1 -Pattern '\[string\]\$Version\s*='
```

- **对三处版本**。运行中进程与开始菜单指向哪里，已安装文件与 `release-manifest.json` 是否一致，本轮目标版本是否已被其他包使用。`DefaultInstallPath` 只是兜底发现，注册来源为 `InnoUninstallKey`。若程序路径不一致，先查明用户实际打开的是哪一份。脚本默认值、上次构建的文件名、仓库 HEAD 均不能单独证明当前版本。
- **确定输入**。看差异和未跟踪资源，列出本次需要的源码、图、脚本、资源模板和依赖。多人改动交叠时，用已验的源快照或独立检出叠加本次所需文件，记录差异和哈希。不要重置别人的更改。历史安装目录只能用来对照已发文件，不能证明当前源码与它一致。
- **保护工作现场**。核对客户端、在途生成、汉化队列、模型服务归属、未保存草稿和用户希望保留的后台服务。可在私有根做的测试优先隔离执行。用户仍在工作时可以先交付候选包，保持日常窗口原样。

### 数据和恢复点

路径以 [AppPaths.cs](../src/QwenLocalChat.Core/AppPaths.cs) 实际解析结果为准。涉及数据格式、迁移、安装位置或降级时，在一致的静止状态下备份受影响文件，确认副本能读、能在隔离根还原。记录来源路径、备份位置和时间，保留升级后新增内容。

| 位置 | 用途与检查 |
|---|---|
| 安装目录 | 程序、`Resources`、`Assets`、依赖许可和 `release-manifest.json`。保存上一个可用安装包、校验值与清单 |
| `%LOCALAPPDATA%\Local AI` | 默认用户根。先查 `workspace.txt`。若指向旧项目的 `local-chat`，会话和设置在该目录，运行配置在其上级的 `runtime`。搬迁后先重连，避免把空目录当成原数据已丢失 |
| 有效 `local-chat\data` 和 `runtime` | 会话、任务、草稿、偏好、上传素材、模型档案和工作流。兼容检查覆盖旧值、缺字段、用户自选、保存重开。安装目录中的运行模板与用户生效配置分开核对 |
| 模型、记忆库、游戏、译本、成片与另存文件 | 按档案或任务记录找实际位置，核对原件和产物。不要随安装目录或临时构建一起清理。日志、截图和回执对外提供前去除私密信息 |
| 测试实例 | `QWEN_LOCAL_CHAT_ROOT` 指向隔离的 `local-chat`，优先于安装路径发现。`LOCAL_AI_USER_ROOT` 用于模拟安装版用户根。仅在测试子进程设置，按用例分别验证首次使用和已有配置 |

## 核对维护快照

原始发布快照和它的验收回执一起保留，用于追溯当时的版本。继续开发从当前项目入口读取规则。使用已验证的旧源码作为起点时，由本次维护者在**当前工作区的 local-chat** 运行以下命令。快照路径与 SHA-256 来自对应的发布记录。输出使用新文件名。

```powershell
& $python -B tools/maintenance_snapshot.py --check $archive
& $python -B tools/maintenance_snapshot.py --refresh $archive --sha256 $recordedHash --output $next
& $python -B tools/maintenance_snapshot.py --check $next
```

第一步列出缺失或落后的维护文件。存在差异才需要第二步，核实是受信的本机源码归档后生成维护副本。最后一步必须通过，并核对报告中的原件摘要、实际替换项和未变文件。维护副本只更新项目指引、方向、SOP 和对应验收工具，保留原版本的产品源码、依赖与界面清单。版本跨度大时还要按原源码运行界面基线，遇到新旧接口不匹配先补适配。不能把维护副本说成当时的发布原件，也不要改写原回执。

安装包构建通过界面基线核对维护入口。工作区的 artifacts 下有隔离副本时自动对照同一工作区的现行项目。其他位置用 `tools/maintenance_snapshot.py --tree <隔离的 local-chat> --authority <现行 local-chat>`。在归档交接前从现行项目重跑 `--check`，旧版本本身的校验成功不足以证明能指导下一次维护。新增维护文件时同步调整脚本的文件范围和回归样例。

## 按改动选择验收

输入或按钮无响应、切页后点空、公共动效和交互层变更，从[三个工作区连续切换](workspace-ui-sop.md#三个工作区连续切换)核对可见位置、第一命中和实际输入。弹窗移动或遮挡问题按[弹窗移动与位置恢复](workspace-ui-sop.md#弹窗移动与位置恢复)验首开、取消、窗口变化和重启。工作区里的 `local-chat/data/popup-positions.json` 是可选的用户位置记录，备份、恢复和安装静态核对时和其它数据一起保留，不能用候选的测试位置替换。

以日常已装版和本次实际交付包的差异确定范围，包括尚未安装的累积改动。由本轮维护者从变更处沿调用方、共享组件、数据读写和资源加载查一遍，再从用户实际入口反查同类操作、异常恢复和独立选择。对照下表合并检查，写明选测理由、关联项、排除依据和缺口。脚本核对范围和证据，无法仅凭文件名判断哪些产品行为受影响。涉及共享首页、主题、会话反馈或布局时，纳入[三个工作区连续切换](workspace-ui-sop.md#三个工作区连续切换)，将同窗跨页关系和提示出现、退出、保留作为放行条件。

- **纯 UI 美化**。颜色、圆角、间距、图标等只改外观时，候选只看受影响页面、主题、窗口状态和直接相关操作。共用样式要覆盖实际使用它的页面。只改设置卡片间距时看排版、裁切和按钮可达，不跑聊天生成、视频、汉化或固定十题。改了遮罩还要试点击和焦点。
- **局部功能**。验原例、条件不同的新例和相邻正常对照。涉及偏好或草稿就补保存和重开。混合改动合并影响范围，例如换默认题图并改了上传图优先级，还需核对已有自选图和无图回退。
- **共享逻辑和数据兼容**。能明确影响范围、各项可独立验证时，选所有受影响的调用方、数据格式和关联操作。新增可选字段要验旧值缺省、新值保存及重开、清除、其他内容保留。改公共组件要从各使用入口确认功能差异。改迁移时用升级前数据的隔离副本核对读写和备份恢复。发现新影响立即扩选，不能解释影响边界时转连续验收。
- **候选全覆盖**。核心架构改变、影响遍及全局、确需所有组或明确要求完整覆盖时，执行全部 26 组，另补组外专项。允许独立分组的任务可按证据续测。
- **连续验收**。影响不明、结果依赖组间顺序、共享进程或并发、用户要求连续通过时，在定版候选上用 `-Continuous` 从头跑完。安装或迁移可能改变运行条件时，在更新日常版前用隔离副本验证这些条件。不可逆迁移先在隔离副本验证恢复，不能恢复则停止升级。公开发布保留 [Windows installer 工作流](#公开发布)的完整要求，不能用本机复查替代。

本机日常更新把实窗、功能、动效和必要的连续验收放在[候选阶段](#候选验收与续测)。兼容或迁移改动还要在安装前用升级前数据的隔离副本核对旧值读取、保存、重开、未改内容和备份恢复，并验证旧版可读性。[安装后](#日常安装)仅静态核对安装结果和数据，不启动客户端、模型或复测任务。

**例如视频草稿新增可选聊天来源，同时快捷库调整旧默认值。** 用 [VideoChatTransferRegressionTests](../tests/QwenLocalChat.Tests/VideoChatTransferRegressionTests.cs) 检查无来源旧稿、新稿和清除。用 `product_transfer` 验整条、选段、当前稿、回到原会话和手动时长。用快捷库读写回归和 `product_starters` 验同名自定义项、仅改过名称的旧项、重开和原文件保留。再独立核对历史、搜索、导出、任务恢复、其他草稿写入方和首页。若搜索归属受影响，加 `product_search`。若改变成片版本来源或回退，另选 `video_versions` 和旧版本专项。聊天来源与成片版本来源用途不同。仅这两项兼容变化不会自动触发 26 组，跑完 26 组也不能代替上述专项。

涉及界面时先按[关联项检查](workspace-ui-sop.md#关联项检查)确定共同属性和独立用途。新增界面同样适用。安装包构建先跑界面基线和入口清单，拦截未核对的变化。清单只证明找到了入口，仍须从变更处打开实窗。用实窗重新发现对照组，和改动记录交叉核对。共享界面或跨状态的改动先验该专项，已有同一构建的窗口组回执可复用。漏掉一组、没有采到相关状态或回执只证明单页正常时，补齐对应关系后再判断。回归例保存在测试中，SOP 只维护这一个入口。

先沿界面或请求找到实际保存和读取逻辑，再反查同用一份数据的页面、导出、重启恢复和安装资源。改动跨域时合并相关行。下表的 Python 文件均在 [WorkspaceWindowProbe](../tests/WorkspaceWindowProbe/) 下，启动和汉化工具另有链接。用例参数以对应文件的 `--help` 为准。

| 改动 | 维护入口与重点用例 | 验收到用户能做的事 |
|---|---|---|
| 启动、窗口、路径、快捷方式 | `AppPaths`、`WorkspaceStartup`、`StartupMark`、`MainWindow`、[启动探针](../tests/StartupWindowProbe/)、`workspace_reconnect.py`、`close_prompt.py` | 按[首屏验收](workspace-ui-sop.md#启动标识与完整首屏)测普通和带历史的启动。分别记录新进程、主题标识、完整主页、首次输入与会话恢复时间。快速重开不重复显示标识，工作区移走后能重连，重启能读回两份草稿 |
| 刚启动就点设置、首次操作卡顿 | `MainPage`、`RuntimeSettingsPanel`、[设置响应探针](../tests/SettingsStartupProbe/)、`settings_layout.py`、`customization.py` | 按[设置首次打开验收](workspace-ui-sop.md#刚启动时打开设置)对照立即点、空闲后点、同进程重开。另测连续输入时界面线程等待、选区和焦点，核对没有改写偏好或拖慢首屏 |
| 聊天、附件、长回复、导出 | `MainPage`、`ConversationSessionStore`、`ChatAttachments`、`ChatOutputReview.cs`。`task_recovery.py`、`edit_regeneration.py`、`chat_stream_reading.py`、`export_roundtrip.py`、`chat_message_copy.py`。选段引用、旧记录差异和改稿约定见[用法与自动处理回归入口](chat-edit-and-reuse.md#回归入口) | 发带附件的问题，试部分文件失效、失败恢复、编辑重生成、停止和重开。读到中段时不被拖走。导出后从磁盘读回，核对重复提问和最新回复的边界 |
| 设置、语言、历史、导航、快捷模块 | `WorkspaceHistoryPolicy`、`WorkspaceLayoutMetrics`。`customization.py`、`conversation_history_management.py`、`settings_layout.py`、`chat_turn_navigation.py` | 用同名不同内容的记录按 Id 恢复，宽窄窗切换、置顶、排序、隐藏后重开。语言往返不改提示词和自定义文案。拖动手感另用独立测试环境验证 |
| 主题、图标、标题栏 | `AppearanceCatalog`、`AppearanceTheme`、`UiStyleNames`。`icons.py`、`theme_sweep.py`、`theme_caption.py`、`text_selection_theme.py`、`toggle_theme.py`、`close_prompt.py`。侧栏变动加验[新建、工作区和历史同帧对齐](workspace-ui-sop.md#侧栏对齐) | 按[主题画风与换款 SOP](workspace-ui-sop.md#内置主题的画风与换款-sop)核对预览、三页、头像、旧搭配和独立图标。切换前后及中途比较同帧原生按钮与邻区，另验启动、失焦和遮罩。只报告实际采到的帧 |
| 模型导入、启动、复用与释放 | `ModelProfileConfiguration`、`QwenServiceManager`、`ModelRestartTransaction`。`first_question.py`、`operations.py`、`model_start_feedback.py` | 取消导入仍有草稿，重试能发出首问。核对档案、进程、端口、共享与独立模型、启动失败和关闭范围。真实推理改动另用本地 GGUF 验证回复 |
| 长期记忆、日志、MCP | `MemosStdioClient`、`MemoryWriteQueue`、[生命周期检查](../../scripts/lifecycle-acceptance.mjs) | 在隔离配置分别验证开关、召回失败仍可聊、成功后写入、关闭时待写项和日志边界。模型本来停着时，健康查询应维持原状。真实读写使用测试库 |
| 视频档案、排队、生成、预览 | `VideoGenerationPanel`、`ComfyUiServiceManager`、`VideoJobQueue`、`MiniMaxH3VideoClient`。`video_first_setup.py`、`video_relocation.py`、`video_versions.py`、`video_real_e2e.py`、`video_versions_real.py` | 首配取消保留提示词，切页不丢任务，取消不误伤其他任务。改生成链路时核实真实工作流、首帧、进度、播放和成片解码。[成片版本与草稿](workspace-ui-sop.md)分别验收。移动成片后先选损坏文件，再从原会话找回正常片。[视频排障](video-generation-checkpoint-and-oom-20260812.md) |
| 视频分镜、重连、回看与后期 | [操作和证据](workspace-ui-sop.md#视频分镜恢复和后期)。`video_runtime_reconnect.py`、`video_recovery_edges.py`、`video_story_probe.py`、`video_story_real.py`、`video_review_ui.py`、`video_studio.py`、`video_texture_review.py`、`video_voice_change.py` | 同名任务恢复期间再退出，原编号、排队顺序、草稿和最终文件归属不变。整片核对每镜真实画面、字幕、配音和时长。单镜重拍保留其他镜头。复用旧缓存时验证持续闪动的定位，只换音色时核对同稿、字幕和声音层。 |
| 可选中文语音 | 独立包旁的 `video-tools/mandarin`。使用视频环境的 Python 执行 [语音包验证](../tests/WorkspaceWindowProbe/video_mandarin.py)，传 `--engine` 语音目录和未使用的 `--out` 目录。 | 离线校验清单、模型和运行文件，逐句合成。缺少语音包时新任务可使用系统语音，已指定的自然音色失败时明确提示。测试损坏、空稿、英文和超长输入，检查退回系统语音与原稿可用。项目随附的分句 H3 录音独立保留，按原文选取，使用前核验每句 WAV 摘要。用 `video_recording_guard.py` 和随片十二版样例复验重开、有效录音另存及错误录音的句序和恢复提示。 |
| 视频工作流、模板与自动画质 | `VideoGenerationPanel.Workflows`、`VideoGenerationPanel.Graph`、`VideoWorkflowImport`、`VideoQuality`。[窗口和纸船复测](workspace-ui-sop.md#视频工作流与自动画质) | `video_workflows.py` 先看旧连线再打开不同草稿，比较实际节点及读回值，验证缺项不改草稿。`video_workflow_real.py --roundtrip` 检查真实成片，`video_water_compare.py` 对照水面异常和船身触边 |
| 游戏、文本与图片汉化 | `HanhuaPanel`、`HanhuaProcessHost`、`HanhuaJobStore`、[汉化工具](../../hanhua/tools/)。`hanhua_queue.py`、`hanhua_submission.py`、`glossary_customization.py`、`image_single_file_export.py`、`image_real_e2e.py`、`hanhua_vision_probe.py` | 对照已提交的目录、引擎和词表，试改草稿、更新、出队、取消、续翻与重开。游戏核对说话人和分支边界，同一句进到对应事件看译文。漫画从原图抽字，逐框查重复句和前后对白，原件与邻图不变。按[格式与样例记录](game-release-validation-20261212.md)区分识别、写回、可启动和实际显示。改复核时从[图片和正文复核入口](../../hanhua/README.md#本地翻译后的复核)重放缺坐标、旧译切换取消、跨页勾选及撤回。用 [test_image_regions](../../hanhua/tools/test_image_regions.py) 和 [test_review_quality](../../hanhua/tools/test_review_quality.py) 再查同名成品、框内选中态、控制码换序、本机词表和缓存。专名要在“是”这类不带术语的选项里另验，检查紧邻的提问、实际分支、填入动作的译名、列表和成品。中性回答和未选事件应保留。测试目录只放测试模块，分别核对打包与日常工具的实际导入位置，检查中文词典与源码一致 |
| 安装器、后端、依赖、打包资源 | [安装定义](../installer/LocalAI.iss)、[资源清单](../tools/stage-release-content.ps1)、[许可整理](../tools/stage-third-party-notices.ps1)、[安装工作流](../../.github/workflows/windows-installer.yml) | 核对固定依赖和校验值、许可、首次安装、原位升级、目录搬迁和重复安装。专项安装或卸载演练放在可丢弃的系统或 CI，不在日常用户环境演练 |

**按影响补验。** 改共享 UI 时同步核对[界面基线](winui-ui-baseline.md)、[数值约定](winui-ui-baseline.json)和[变更记录](ui-change-ledger.json)。先看改变是否符合目标，再更新基线。涉及启动、按钮反馈或滚动过程时，从触发前观察到稳定后。涉及模型、视频、汉化或记忆结果时，模拟服务通过只说明流程可走通。若缺少真实输入、运行条件或外发授权，写明未验证的部分。真实数据、云端请求和模型启停只在本轮授权范围内使用。

**选定原稿的界面改动。** 除上面的受影响专项外，在安装前用定版候选按[界面基线的 v3 原稿对照](winui-ui-baseline.md#v3-原稿对照与放行)完成首页连续切换和原稿交互检查。选测用 `window-layout.landing` 和 `prototype_acceptance`，也可用原入口 `run.py --landing-only` 与 `prototype_acceptance.py`。同包同条件有一份合格证据即可。`design_parity.py` 的原错例、正确样本和正常邻例与页面实窗证据共同构成门禁：旧版结构检查、参数持久化、构建成功、候选截图或只看动效终帧均不能代替。记录原稿版本、后续明确变更、尺寸、DPI、主题、入口、状态、候选身份和未放行偏差。只有对照回执通过、独立复核完成且无未放行偏差，才可进入日常安装；任何一项不满足则保持候选，不将新基线写成已验。

### PDF 表格和新材料被误认成旧对话

型号粘连、漏字或数值串列时，先从附件入口核对服务收到的表头、每行列界和单位。用按列绘字的 PDF 检查阅读顺序，交换两列数值后判据应能报错。另看带三段页眉的双栏正文是否仍按原文阅读。核心回归为 `chat-attachments-pdf-preserves-column-boundaries`。若改动影响真实附件问答，用 Nufern 双型号规格书原件核对。分别从窗口、保存回复和复制文本读回每行，核对完整型号、包层与纤芯直径（含公差和单位）、双折射。两款包层相同，`PLMA-GDF-20/130` 的纤芯公差为 ±2.0 µm，双折射标称 2 × 10⁻⁴，`LMA-GDF-20/130-M` 则为 ±1.5 µm 和 N/A。首字母、后缀或字段归属有误均不能通过。允许 Markdown、行序和换行不同。

粘贴完整材料后出现找旧对话的提示时，核对同一条输入在有无相似旧稿时实际发送了什么。保留用户要求的原顺序，另试点名旧对话后附多句格式要求、找不到来源时的草稿，以及带引文的普通排序。核心回归为 `chat-everyday-control`。区分应用是否送达、是否带错材料和模型生成的内容是否准确。见[原例、独立样本与实窗记录](../../../../artifacts/local-ai-pdf-reference-20261218/更新记录.md#实测与取舍)。

### 角色记忆与贴图质检

从[角色记忆](../../hanhua/README.md#统一角色译名)分别改游戏同一人跨事件的称呼和漫画跨页气泡。加一条双人同句、一个无署名气泡、同一短名的不同人及另一作品。验删除档案、重开、撤回、重译与写回后的实机画面和成图。用 [test_character_memory](../../hanhua/tools/test_character_memory.py) 重放重名、混合文字边界、词表和手改保护。

在同一组有无文字的游戏贴图和漫画原图上分别验找框与认字。给成品预置缺字、残留假名、框外污点和正常的同形词，对比普通检查与开启本机回读的结果。首选、备选、质检优先与阻止采用分别统计。验「原字待核」「质检优先」、报告跳转、停止、重查及撤回。另跑 [test_texture_quality](../../hanhua/tools/test_texture_quality.py) 和 [test_rm_ui_session](../../hanhua/tools/test_rm_ui_session.py)，核对日常目录、打包目录都包含角色窗口、角色记忆和质检模块。

比较漫画翻译模型时，按原页和框号对齐两次结果，分别统计预选复测框和其余可评框的改善与退步，列明无法评价的框。只有预选框的结果就只判断这部分。区分 AI 盲评、人工改稿和最终嵌字效果。

### 游戏汉化的多行对白

本机 Sakura 用换行区分不同译文。测试时在两句单行对白之间放一条带控制码的多行对白，比较耗时，核对每句译文仍属于原来的人和位置。原文中有跨行的条件和结果时，要在游戏里读完整句，例如“降低异常状态概率”和“完全免疫”不能互换。检查重试时是否保留整句、换行、缩进和变量。另用缺行、空回复、断网和结构化模型作对照。模型已回复但行数有误时，不应按网络故障等待重试。

### RPG Maker 的名称和效果

按位置回读可以发现写错字段或旧值残留，译意还要单独核对。用空译表跑一次，再用带有玩家自定名称的旧表复跑。把同系列不同等级放在一起读，区分单体和全体、HP 和 MP 上限、魔法力、概率降低与完全免疫。用名称相同、效果不同或角色重名的例子，核实程序只在游戏数据库类别、名称和对应说明都吻合时填入标准译名。未确认的英文残留、同系列译名不一致和明确的等级错位应能从正文复核找到，另查词表、保留原文、全局和单处改译都能维持。实机观察主菜单、对话、选项与帮助窗口，记录超宽、超行、含控制码而未量的项目。已有复核决定、未经确认的贴图和原版文件分别比较。

## 构建和验证候选版

命令按本轮范围选用，按顺序在同一 PowerShell 会话执行。示例中的 `$python` 和 `$iscc` 使用本机现有路径，其他电脑替换成已验证的路径。用 [global.json](../../global.json) 选 .NET 10 SDK。WinUI 构建需 Windows SDK 10.0.26100，生成安装包还需 Inno Setup 6.7 或更高的 6.x。全新检出先按[部署指南](../../docs/deploy-local-ai.md)准备配置，不要为跑测试覆盖现有用户档案。

### 1. 本地基础检查

涉及聊天回复生成、正文显示、复制或保存逻辑时，先跑[交付回归](../tests/WorkspaceWindowProbe/test_delivery_evidence.py)。它复用旧记录，检查真实错例能否被拦、修正结果与相邻正常例能否通过。只证明判据对这些样本有效。用本轮窗口、保存和复制得到的固定十题原文，另跑 `& $python -B .\tests\WorkspaceWindowProbe\delivery_evidence.py --replies .\replies.json`，把文件名换成本轮回执路径。[输入格式与范围](../tests/WorkspaceWindowProbe/fixtures/delivery/README.md)列出所需字段。其余项目仍按上表测本轮产品。

以下环境变量仅影响当前会话。普通源码更新按 [Windows CI](../../.github/workflows/windows-ci.yml) 检查核心、界面约定与编译。`QwenLocalChat.Tests` 是可执行测试项目，核对输出确有预期的 `PASS` 行和退出码。

```powershell
$ErrorActionPreference = 'Stop'
$env:DOTNET_ROOT = 'D:\codex\scratch\local-ai-dotnet10'
$env:Path = "$env:DOTNET_ROOT;$env:Path"
$python = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
$iscc = 'D:\codex\scratch\local-ai-installer-tools\Inno Setup 6\ISCC.exe'
dotnet --version
if ($LASTEXITCODE) { throw 'SDK check failed' }
& $python -B -c "import win32service, win32process, win32gui, PIL; print(PIL.__version__)"
if ($LASTEXITCODE) { throw 'Python probe dependencies unavailable' }
```

```powershell
& $python -B .\tests\WorkspaceWindowProbe\test_delivery_evidence.py
if ($LASTEXITCODE) { throw 'Delivery evidence regression failed' }
& $python -B .\tests\WorkspaceWindowProbe\test_interface_resources.py
if ($LASTEXITCODE) { throw 'WinUI language resource coverage failed' }
dotnet run --project .\tests\QwenLocalChat.Tests\QwenLocalChat.Tests.csproj -c Release
if ($LASTEXITCODE) { throw 'Core checks failed' }
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\verify-winui-ui-baseline.ps1
if ($LASTEXITCODE) { throw 'UI baseline failed' }
dotnet build .\src\QwenLocalChat.WinUI\QwenLocalChat.WinUI.csproj -c Debug -p:Platform=x64 -p:GenerateAppxPackageOnBuild=false
if ($LASTEXITCODE) { throw 'WinUI build failed' }
```

验证聊天时，先从[普通对话](../tests/WorkspaceWindowProbe/chat_general.py)检查首问、接着追问、长对话、窗口变小和另一段无关历史。分开记录点击到模型请求、首字和完成，核对真正发出的消息、生成次数及保留的原记录。模拟服务只证明客户端行为，模型实答另验。再检查[自动化场景](../tests/WorkspaceWindowProbe/chat_automatic.py)和手动入口。点名的来源和内容明确时，从发送到模型请求之间应当没有弹窗。多个来源中仅一处重名时，只问那一处，其他条件继续保留。改已有提问时，检查模型收到的材料、输入框中另一份草稿和重开后的落盘记录。

反馈“聊久了忘记我说过什么”或“改过又用回旧值”时，先跑核心测试 `chat-general-recall` 和普通窗口的 `general_recall`。让中间一轮回答独自占满输入预算，比较发给模型的早期原话、后续更正、最后整轮和保存记录。另用同一档案在长对话开头放入独有信息，问开头、中间改口和最近一次回答。这三处分别计分。模拟计数要能区分长短消息，否则无法检验省略长回答的效果。

再从同一会话直接要求按更正办，不能只问“我说过什么”。用 `chat-general-apply-correction`、`chat-general-carry-chain`、`chat-general-carry-reversal`、`chat-general-carry-boundaries` 和窗口的 `general_apply_correction`、`general_carry_choice` 验两次改口、保持旧条件、只追问数量和明确取消。再跑 `general_decision_format`，分别把指令、地点名称、输出分隔符放进引号。区分转述别人的要求和用户实际改口。

普通文字超出预算时才尝试保留更正前后的整轮。如果用户没有设置系统指令，且请求没有其他系统前缀，可以随本次请求说明如何使用更正。用户原话仍用原角色，检查保存记录里没有加入说明。问助手原答、附件、引用、超出历史轮数或选择后仍超限时核对原有边界。`chat-general-natural-switch` 和 `general_switch` 对照独立新题、仍有回指的新题和回到原话题。

遇到“只答数字”时，分别检查算对和能否原样使用。重放长聊中改过条件的追问、取消更正和换题，逐字比对窗口、复制和保存的文本，再直接传给严格整数输入，不先去句号或空白。另验负数、小数尾零、引述该要求的普通问题和要求完整句子的对照。更改首轮指令还要核对旧更正是否仍传入、有没有增加重试。见[原题和复测](../../../../artifacts/local-ai-close-20261216/实施与验收.md)。

有时最终答对却多等一轮。除实答外，再固定首稿重放“21件。”“−5”“007 本”，核对计数单位与提问相符时只调用一次，单位不同、多值仍修订，普通问法保留单位。长材料连续追问同时看实际发送的前文、服务新算词元和点击至窗口出现答复的时间。切换会话、改问完整解释或预算不足时确认原文保留。见[长材料验收记录](../../../../artifacts/local-ai-latency-upgrade-20261218/更新记录.md)。

实窗偶发完成后历史为空时，先排除测试本身对保存的干扰。请求期间只观察窗口与服务事件，等这一轮完成再打开隔离的 sessions.json 回读。即使允许共享删除，频繁打开文件也可能妨碍替换。用[临时文件对照](../../../../artifacts/local-ai-latency-upgrade-20261218/observer_check.py)核对。若仍缺失，保留该轮的文件替换异常、历史条数、正文和滚动位置，再查保存链路。

验证“取消导出后另存最新回复”时，等保存框出现建议文件名，写入完整目标路径，跨两次轮询读回无误再提交。在清理前同时核对提示、实际路径、文件正文与对话框关闭。异常时保留这四项，避免只从等候时间推断原因。

后台导出时若听到系统提示音，先看私有桌面上资源管理器是否报“位置不可用”。“导出对话”写完文件还会定位它。复用 [export_conversation](../tests/WorkspaceWindowProbe/export_roundtrip.py) 核实本轮窗口、目标目录和唯一选中的文件，等窗口关闭后再清理。打开日志目录和视频输出目录也要检查新窗口及其关闭情况。取消导出、另存最新回复和稿件导出不要求定位文件。用 [test_explorer_probe.py](../tests/WorkspaceWindowProbe/test_explorer_probe.py) 离线复核错选和保留现场，再用安装版跑实际入口。排查声音时同步核对系统声音通道，私有桌面不会隔离系统音。

反馈长聊变慢时，同一档案分别测普通长历史、长回答、连续追问和切换后返回。用 `chat-general-count-text`、`chat-general-fit-large`、`general_long` 检查输入计数次数与最终保留轮次。本机文字请求可用 `/v1/chat/completions/input_tokens`，沿用同一聊天模板。旧服务不支持时回到模板和分词两步计数。先估算从哪一轮试起，最终发送必须按实际计数核准。核对额外历史缓存时，只在隔离档案里对照同一模型和同一组题，区分进程峰值提交量、物理内存、显存和客户端分配。同步用户档案和启动配置前先确认变更范围并备份读回。

长聊第一次处理时明显卡顿、内存升高，或更改追问的识别规则时，从新进程单独运行 `dotnet run --project .\tests\QwenLocalChat.Tests\QwenLocalChat.Tests.csproj -c Release -- chat-general-fit-patterns`。整套测试可能已初始化匹配器。另验长串重复前缀却没有结尾的样本，以及“以新通知为准”等有用的匹配。对照变更前后真正保留的问答，分别测首次分配、重复处理和窗口进程峰值，避免把一次初始化当成持续泄漏。

遇到推理题答错或写作不守字数时，用同一档案先按原话提问。对照[自动思考测试](../tests/QwenLocalChat.Tests/ChatThinkingPolicyTests.cs)和普通对话中的 `general_effort`，检查日期推算、计数和比例题，以及翻译、写作和明确要求直接回答的对照。分开记录模型卡开关、请求实际档位、模型实际推理量和答案。对[字数及句数检查](../tests/QwenLocalChat.Tests/ChatOutputContractTests.cs)重放原答、刚好合规和越界的样本，区分整篇、每段、引用原文和仅计汉字。核对合规时只发一次，格式不符时最多补写一次，补写失败仍能读到首稿。

在“修改回答”里，将会议时间改到下午，核对提前提醒和手工调整两个选项。默认联动的方框要能看见勾，手工核对框应为空。取消联动后检查空框、保存结果和撤销。设置页复选框也要一起验收。`chat_automatic.py` 的 `local_links` 用 `capture-element` 核对实际指示符像素。私有桌面的原生截图可能只含边框或上一帧，验收弹窗时可用 `capture-dialog` 直接读取当前 XAML 弹窗，核对标题、内容与按钮。空白、重复或与当前动作无关的截图不能证明外观通过。

Debug 编译只检验构建。用原生窗口验收时，优先使用本轮发布目录。若临时使用 Release 自包含构建，先核对输出中的 `resources.pri`、`Assets\AppIcon.ico`、`Assets\AppIconMark.png` 和运行依赖均来自同一版。应用起不来先看启动日志，缺资产时先补同版产物，再走原入口。不要把缺少打包步骤的目录当作安装候选。

使用独立源码副本跑完整核心测试时，在副本根保留 `llama` 目录标记（可为空）和原始工作流 `runtime/workflows/minimax-h3-api.json`。仅在空白隔离目录里，把 `runtime` 下的 `model-service`、`model-profiles`、`video-model-profiles` 三份 `.example.json` 各复制为对应的 `.json`。不要复制或覆盖日常配置。按上面的 `dotnet run --project` 启动，部分用例会以当前可执行文件重新启动测试助手，直接用 `dotnet` 加 DLL 路径会改变子进程入口。

涉及 MemOS 的 Node 实现时，在仓库根运行 `npm test`。需要验证工具生命周期时，先读[脚本](../../scripts/lifecycle-acceptance.mjs)和 [package.json](../../package.json)。`npm run accept:lifecycle:read-only` 需要模型起初已停止。`recall` 和 `remember` 会触发真实调用，后者使用隔离库。不能为通过用例擅自中断日常服务。

遇到“刚聊完，另开会话就想不起来”时，用定版候选的私有测试根、日常设置和真实本地模型。首轮正常带入随机事实，不要求记住。上一条回答保存进会话后立即点新建并追问，不等后台记忆写完。记录两个会话 ID、间隔、发出问题时上一条是否已入库、实际显示的首答和最后入库结果。另换题材并加未知对象对照。若新问题发出前已写完，只能验证正常召回。用[同连接读写测试](../../scripts/pending-chat-memory.test.mjs)检查等到记录可检索就放行，写入失败和超时也能继续。

改动客户端身份、工作区指针或记忆路径时，运行[跨客户端读写检查](../../scripts/memory-isolation.mjs) `npm run accept:memory:isolation`。在安装前另从定版候选的 `AppPaths`、`SettingsStore` 和 `MemosStdioClient` 读回生效设置及 `memos_health` 的数据库路径，对照 Codex 实际连接的返回值。检查主库文件不是同一文件的两个路径。跨库查询可能找到同主题的本方记录，应核对返回的标记及模型实际收到的内容，不能只比命中条数。

遇到“改口后仍按旧约定回答”时，先分清同一会话的上下文和跨会话的 MemOS。后者用 [`npm run accept:lifecycle:correction`](../../docs/deploy-local-ai.md#8-可选功能) 在隔离库重开验证。先核对更正有没有命中，再核对客户端收到的 `context`，最后看模型实答。把同一分钟内连续两次更正、临时例外和原约定放在一起，故意让相关度顺序不同于实际先后。分别问最初、平时、例外和恢复后的安排，再换对象核对。回归见[聊天记忆用例](../../scripts/chat-memory-context.test.mjs)。

另测上一轮还在后台整理时立即更正，随即换会话换说法提问。检查[用户原话选择](../../scripts/chat-user-evidence.test.mjs)、入库时间和整条可见首答。只要主答错误，即使备注里出现正确值也判失败。只要求一个值的题另查是否多答，未知项目不得套用其他项目的约定。重开服务后同时核对模型能否响应。记录实际加载的脚本和客户端版本，区分模型生成和客户端直接引用。

### 2. 生成普通安装包

在已核对的构建目录操作。显式给出本轮版本，避免沿用脚本默认值。脚本会重建同版本暂存目录，重试前把有价值的旧候选和证据单独归档。`-SkipInstaller` 只生成程序目录，`-SkipPublish` 复用现有输出，均不能代替对最终输入的完整构建。

```powershell
$version = Read-Host 'Target version (three or four numbers separated by dots)'
if ($version -notmatch '^\d+\.\d+\.\d+(\.\d+)?$') { throw 'Check target version' }
$stage = [IO.Path]::GetFullPath((Join-Path $PWD "artifacts\release\LocalAI-$version-win-x64"))
$setup = [IO.Path]::GetFullPath((Join-Path $PWD "..\artifacts\releases\LocalAI-Setup-$version.exe"))
if ((Test-Path -LiteralPath $stage) -or (Test-Path -LiteralPath $setup)) {
    throw 'Existing build found. Check its identity and preserve it before rebuilding.'
}
& .\tools\build-release-installer.ps1 -Version $version -Iscc $iscc
if ($LASTEXITCODE) { throw 'Packaging failed' }
Get-FileHash -LiteralPath $setup -Algorithm SHA256
```

如需离线复用后端，按[安装版构建说明](windows-installer.md#从源码生成安装包)指定 `-BackendDirectory`。检查打包脚本与[资源准备脚本](../tools/stage-release-content.ps1)是否包含本次新资源、翻译和许可证。核对本机路径、用户配置、密钥、模型权重、真实对话和测试素材没有混入。暂存区在 `local-chat\artifacts\release`，安装包在**仓库根**的 `artifacts\releases`。

在干净副本打包时，[许可整理脚本](../tools/stage-third-party-notices.ps1)会读取源码和测试项目中已经存在的 `project.assets.json`。比较上版和候选版的许可项目与版本。如有增减，先核实依赖是否变动，或两轮构建前还原的项目是否不同。若要沿用包含窗口探针的清单，先构建探针再打包。

汉化的测试脚本与产品模块分目录。使用隔离的 Python，按本轮已核对的完整路径加载测试文件。从一键、贴图、正文、图片与视觉复核入口实际导入产品模块，分别核对测试和产品的导入路径及内容摘要。一键脚本可能把自己的目录移到搜索路径首位，导致同名旧测试参与验收。分别用安装包和日常选中的外部目录跑同一组测试，保留外部目录已有文件和自定义差异。实测漫画要么从原图抽字，要么连同实际生成的坐标记录重放，先核对页数及定位框数，再验译文和嵌字回执。

游戏直启先用 [game_ready.py](../tests/WorkspaceWindowProbe/game_ready.py) 的 `--exe` 和 `--out` 验证按钮、停止扫描、重开、中英文、自定义标题及未通过回读的结果。此脚本用模拟任务，不启动游戏。另从同一实际入口用空译表和已有译表各跑一次本机模型。记录正文写入、可点启动、游戏出窗和扫描结束的时间。到地图核对窗口标题、对话和分支，把保留原文的数量从实译数中分开。

检查进度文件被占用时，短暂读取和持续读取各验一次。按钮会随计时器刷新，不能靠它判断记录是否已写入。短暂读取在发现待替换文件后释放，要求发送第一张贴图的进度之前已写入可玩状态。持续读取时等到保存尝试之后的专用消息，核对旧文件完整再释放，要求第一条贴图进度补存可玩状态。两次都要等到最后一张进度已经显示，再核对保存次数和重开结果。

在游戏中停止扫描、重开客户端，检查不能重复启动或改写同一副本。切回原游戏，先确认窗口可见、画面继续刷新、原有选项未变，再连续操作并读回选中项。另测一直留在游戏中操作的情况。窗口被完全遮住时，程序有焦点且收到按键也可能暂停绘制。只检查进程、焦点或按键发送结果都不够。

### 3. 核对文件和实际窗口

下面的只读函数把目标目录与**同一构建留存的清单**逐项比对。构建后先将清单存入本轮证据目录。安装后沿用这份清单，不能改用安装目录里的文件给自己作证。它只核对清单内文件。新增文件、菜单入口和清理范围另行检查。

```powershell
function Test-LocalAiReleaseFiles {
    param(
        [Parameter(Mandatory)][string]$Directory,
        [Parameter(Mandatory)][string]$ReferenceManifest,
        [Parameter(Mandatory)][string]$ExpectedVersion
    )
    $base = (Get-Item -LiteralPath $Directory -ErrorAction Stop).FullName.TrimEnd('\') + '\'
    $local = Join-Path $base 'release-manifest.json'
    $hash = (Get-FileHash -LiteralPath $ReferenceManifest -Algorithm SHA256 -ErrorAction Stop).Hash
    if ((Get-FileHash -LiteralPath $local -Algorithm SHA256 -ErrorAction Stop).Hash -ne $hash) {
        throw 'Manifest does not match the retained build'
    }
    $m = Get-Content -LiteralPath $ReferenceManifest -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($m.Version -ne $ExpectedVersion -or !$m.Files -or $m.Executable -ne 'QwenLocalChat.WinUI.exe') {
        throw 'Unexpected version or incomplete manifest'
    }
    $seen = @{}
    foreach ($f in $m.Files) {
        $path = [IO.Path]::GetFullPath((Join-Path $base $f.Path))
        if (!$path.StartsWith($base, [StringComparison]::OrdinalIgnoreCase) -or $seen.ContainsKey($path)) {
            throw "Invalid or duplicate entry $path"
        }
        $file = Get-Item -LiteralPath $path -ErrorAction Stop
        $digest = (Get-FileHash -LiteralPath $path -Algorithm SHA256 -ErrorAction Stop).Hash
        if ($file.Length -ne $f.Length -or $digest -ne $f.Sha256) { throw "Mismatch $path" }
        $seen[$path] = $digest
    }
    $main = Join-Path $base $m.Executable
    if (!$seen[$main] -or $seen[$main] -ne $m.ExecutableSha256) { throw 'Executable mismatch' }
    $expectedFileVersion = [version]$ExpectedVersion
    if ($expectedFileVersion.Revision -lt 0) { $expectedFileVersion = [version]"$ExpectedVersion.0" }
    $foundFileVersion = (Get-Item -LiteralPath $main).VersionInfo.FileVersion
    if ([version]$foundFileVersion -ne $expectedFileVersion) { throw "File version mismatch $foundFileVersion" }
    [pscustomobject]@{ Version = $m.Version; Files = $seen.Count; ManifestSHA256 = $hash; Path = $base }
}
```

#### 候选验收与续测

**准备。** 每个候选在暂存区外新建一份 `$run`。旧版文字说明式 Scope 与已归档结果不能当成 READY 计划续跑。新计划单独留证。同一候选的所有续测沿用该目录，每次调用自动新建独立的 installed-… 子目录。协作者共用同一份记录。保留分项回执与日志，不挪动、覆盖或拼接旧目录。

复制到隔离目录时保留 [PowerShell 入口](../tests/verify-installed-release.ps1)、[用例顺序和续测逻辑](../tests/installed_release_suite.py)、完整的 tests、对应源码资源及工作流的相对位置，bin、obj 与缓存可重建。入口会先检查程序文件、桌面可用性、公共配置和样片、选中用例及依赖，再做资源与回复文件检查、编译探针。桌面可用仍须用实际窗口检查截图和交互。发现缺项先区分测试依赖和安装内容。

```powershell
$run = Join-Path (Resolve-Path ..).Path ("artifacts\checks\" + $version + '-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $run | Out-Null
$reference = Join-Path $run 'release-manifest.json'
Copy-Item -LiteralPath (Join-Path $stage 'release-manifest.json') -Destination $reference
Test-LocalAiReleaseFiles -Directory $stage -ReferenceManifest $reference -ExpectedVersion $version
$checks = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', '.\tests\verify-installed-release.ps1',
            '-ReleaseDirectory', $stage, '-OutputDirectory', $run, '-Python', $python, '-SkipShellRegistration')
```

**定版前。** 先测原例、新例和正常对照。纯 UI 美化可在一次走查中核对改动点、另一种相关状态和应保留的相邻表现。优先沿用同构建已有的有效证据。只排查环境可用 `-PreflightOnly`，从 preflight.json 查 `Groups`（26 组）、`Sections`（可选子项）与 `Specialists`（另选专项）。每次运行都自动预检，无需固定多跑一次。未纳入的专项仍按下文和工作区 SOP 执行。

**本机专项。** 例如设置页布局只需测该组时，使用下列命令。其他例子有 `theme_caption`（标题栏）、`theme-icons`（主题图标）和 `window-layout`（窗口布局）。一次指定一个名称。组内选测用 `-Group 组名.子项`，例如 `-Group customization.visual_homes`。保留整组名就会跑完整组。还可直接用[工作区专项](workspace-ui-sop.md#正式安装包)或对目标程序做局部实窗核对。已有同一候选的有效结果就复用。

```powershell
powershell.exe @checks -Group settings-layout
if ($LASTEXITCODE) { throw 'Settings layout check failed' }
```

核对 `focused.json` 的 `FOCUSED_PASS`、`Executed` 和 `GroupReceipt` 或对应专项记录，另看实际效果。记录候选版本、清单摘要、已验范围和未验项。单项已足够时直接转[日常安装](#日常安装)，用 `-ShellOnly` 核对入口注册。独立单项不会自动建立可供 `-LocalUpdate` 引用的定版汇总。不要为取得汇总而重跑同一检查。

##### 组内按风险选测

先看改了哪条操作，再沿共用状态、其他入口和出错后恢复查漏。选中一个子项就从头完成这条操作，不能只摘最后一步。下表左列是组名，右列是可接在点号后的子项。跨组取并集，保留相关专项。涉及多数子项、难以划清组内影响或要求同一窗口连续动作时直接选整组。跨组影响不明或有顺序要求时按[连续验收](#按改动选择验收)执行。

| 组名 | 按实际影响选择子项 |
| --- | --- |
| `customization` | 导航、历史和设置归属用 `navigation`，阅读重置用 `reading_scope`，聊天设置、视频预设和任务词表分别用 `chat_customization`、`media_customization`、`glossary_customization`。三页文案、题图、开关配色和语言重开分别用 `workspace_copy`、`artwork_picker`、`toggle_theme`、`interface_language`。直接编辑按快捷项、写作、翻译、首页、阅读、分镜选 `visual_shortcuts`、`visual_writing`、`visual_translation`、`visual_homes`、`visual_reading`、`visual_video`。例如改共用题图选择还要查工作区覆盖、隐藏再恢复和重新打开 |
| `window-layout` | `responsive` 验首启居中、快捷行和五档三页首页。`restore` 保留移动、正常退出、重开、22 号字、最大化重开、还原和窄窗操作整条链。`landing` 验四向导航、三档窗口、新建、切走返回、第一命中和反馈状态。`related` 对照当前 `docs/ui-change-ledger.json`，从实窗另找同类控件、弹层、独立状态。几何、命中、实际动作分别判读，详见[界面选测](workspace-ui-sop.md#组内选测与基础交互) |
| `hanhua_submission` | 草稿与已入队内容隔离用 `draft`，重新提交用 `update`，类型切换用 `kind`，恢复与撤销用 `restore`、`cancel`，反向切换引擎用 `reverse`。改队列共用提交或落盘时保留全组和对应 `hanhua_queue` |
| `chat_continuity` | 旧会话、停止重开与不同问题用 `legacy`、`cancel`、`different`，文件版本、早先提问编辑、排队关闭用 `files`、`earlier`、`queue` |
| `chat_reference` | 引用入口用 `direct`、`edit_quote`、`title`、`rich`、`expanded`，关联变化、缺失、停止和重试用 `change`、`missing`、`stop`、`retry`。改共用传递逻辑要查实际请求和旧草稿保留 |
| `chat_sources` | 按来源组合、冲突、更正与原文保留选择 `mixed`、`combined`、`conflict`、`correction`、`retained`。改合并逻辑同时选正常组合和冲突例 |

例如，首页编辑弹窗的位置保存涉及 `customization.visual_homes`，另查同一弹窗机制的独立位置与遮挡。若还改了切页动效、输入层或公共卡片，合并 `window-layout.landing`、`prototype_acceptance`，有同类按钮或弹层再纳入 `window-layout.related`。检查首开、切回、旧会话、动效开关、文字与退格、选择目录后取消。位置命中和按控件名调用各自只能证明一部分。改工作台时进入创作或成功选目录后再查工作态，保留原稿对照。

`settings-layout` 的普通窗口、缩放、重开、跨页和大字，`theme-icons` 的同窗主题搭配与图标仍按各自整组验。只查保存回复可用 `task_recovery.py --save-reply-only`，其他聊天专项可按脚本 `--help` 使用已有 `--case`。组外记录只认实际用例。退出可靠性仍按[工作区 SOP](workspace-ui-sop.md)保留规定的重复次数。

**定版后选测。** 需要合并多项、支持续测或安装后复用时，先从更新记录填写 `$originalResult`、`$variantResult`、`$controlResult`（实测结果和证据位置）。同一证据可覆盖多项。执行者负责判读结果，候选换版或仍在改动时不要写 READY。先准备共同记录。

```powershell
$ready = Join-Path $run 'candidate.json'
if (!$originalResult -or !$variantResult -or !$controlResult) { throw 'Record the three focused results first' }
$candidate = [ordered]@{
    Status = 'READY'
    ManifestSha256 = (Get-FileHash -LiteralPath $reference -Algorithm SHA256).Hash
    Original = $originalResult
    Variant = $variantResult
    Control = $controlResult
}
```

**本机按风险选测和完整候选只选一条。** 日常选测用下例。将 `$selectedChecks` 设为实际名称数组，例如 `@('customization.visual_homes','window-layout.landing','window-layout.related','prototype_acceptance')`。也可混合整组和子项。独立专项有 `product_transfer`、`product_starters`、`product_search`、`prototype_acceptance`。它们不计入 26 组。只需送稿和快捷库时可用 `@('product_transfer','product_starters')`。用 `$riskReason` 写明实际改动、为何选这些检查，用 `$relatedChecks` 记录关联项、排除依据、另验专项和证据位置。不要照搬示例。入口拒绝空范围、重名、未知项、同组整组和子项并列或缺少依据的记录。传 `-FirstChatModel` 时必须选入 `first_question`。

```powershell
$candidate.Scope = [ordered]@{
    Groups = @($selectedChecks)
    Reason = $riskReason
    Related = $relatedChecks
}
$candidate | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $ready -Encoding UTF8
powershell.exe @checks -Scoped
if ($LASTEXITCODE) { throw 'Scoped candidate checks failed' }
```

选测只执行记录中的项目，按原组序和专项顺序运行。核对本次 `scoped.json` 的 `SCOPED_PASS`、`Scope`、`GroupReceipts` 和分项原件。未整组运行的标准组列入 `Unverified`，选过子项的组在 `UnverifiedSections` 另列尚未覆盖的子项，可选专项另列 `UnverifiedSpecialists`。`customization` 和 `window-layout` 的子项回执必须是 `SECTION_PASS`，名称与 `checks` 一致。已有 `--case` 的四组保留原始 `PASS`，核对 `case` 或 `cases` 的具体名称。即使分别选齐了所有子项，也不能拼成整组或连续通过。只选两个独立专项时，26 组全部标为未验。其他专项和人工核实项仍在更新记录单列。选测不产生整套通过回执。

**确需完整候选时**，用上面的共同记录，不加 Scope，执行以下命令。要求连续通过时在命令后加 `-Continuous`。选测记录与模式不符会停止，不会自动改跑另一种范围。

```powershell
$candidate | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $ready -Encoding UTF8
powershell.exe @checks
if ($LASTEXITCODE) { throw 'Staged release checks failed' }
```

**中断或失败后。** 先查失败回执、实际结果和现场，区分产品问题、验收误判和环境异常。用原失败材料确认正常例能过、真实错件仍被拦。沿用 `$run`、candidate.json 和 candidate-progress.json。可用 `-Group 组名` 或 `-Group 组名.子项` 先重试计划内的失败项，匹配时写回结果，失败会撤销旧成绩。之后按原模式重新汇总，选测用 `powershell.exe @checks -Scoped`，全组用 `powershell.exe @checks`。优先补中断组及依赖变动、缺证和未跑项。全部有效时不重复开窗。汇总失败保留分项，不拼接其他目录。

**发现漏项。** 在原 candidate.json 的 Scope 中保留已有组名，追加新项并更新依据，再用 `-Scoped`。也可将某组子项全部替换成该整组名，此时该组从头跑，其他有效项可复用。只改 Scope 不会让其他有效组失效，安装复用前必须按新范围汇总。同轮禁止删去失败项或缩小计划。影响扩至全组且仍允许分组时，可在原范围内补齐 26 组，仍按选测口径报告。若需要正式整套或连续结论，另建完整候选记录，保留原有专项和失败材料。

**判定哪些组失效。** 同一候选只改检查脚本时，按选中项目导入的本地模块计算摘要，包括多层引用、循环引用和共用函数。某个辅助模块被两组引用就重验两组。改全局调度、公共启动探针、候选路径、程序、Scope 以外的定版内容、公共配置、素材、模型或受检运行环境时，旧组整体失效。运行中输入变化会中止本次。新增动态加载、外部服务、数据或未被脚本记录的依赖时，维护者另查所有使用者，补入判据。范围不明按连续验收处理。自定义组从 `customization.py` 的 `SECTIONS` 读取同名模块，内置导航除外。改一个独立子项只重验它及实际引用者。窗口关联检查还核对改动记录摘要。共用脚本里的用例共用文件摘要，改该文件会影响所有选中的使用者。

**连续要求不因续测而取消。** 按[范围](#按改动选择验收)需要连续验收时执行 `powershell.exe @checks -Continuous`，从第 1 组开始。保留必要的专项重复，例如分组都通过后连续操作才暴露复制按钮过早消失。决定换版时立即将本轮 candidate.json 的 Status 改为 RETIRED，或将它改名留档。旧任务会在当前组退出后停止。同一桌面会话同时只运行一套，遇到占用先确认旧任务是否仍需完成。

**读结果。** 同时检查退出码、本次打印的文件、目标路径、程序与分项摘要。`focused.json` 只证明指定组，`grouped.json` 的 GROUPS_PASS 仅证明分组覆盖，Executed 和 Reused 分列本次实跑与复用。只有 26 组按顺序从头跑完才写整套 `receipt.json`（PASS、Continuous 为真）。`-ShellOnly` 的同名文件标有 ShellOnly，只证明入口注册。Staged 为真时仍是候选结果。专项和整套结果分别记录。安装后只做[静态核对](#日常安装)。

私有桌面的 `close-prompt` 或 `theme_caption` 出现 `PrintWindow remained empty or uniform` 时，保留失败回执，先核对 Windows 的 `GUID_CONSOLE_DISPLAY_STATE` 和最近的待机事件。若确认为闲置熄屏，在显示恢复且状态为 1 后用同一程序和探针单验原组。不要用空帧判断标题栏样式，也不要用 XAML 截图替代原生窗口检查。显示正常时仍取不到有效画面，再排查窗口、合成和探针。

资源管理器已选中导出文件，但 `chat_continuity` 报 `Unconfirmed Explorer navigation/close` 时，核对各级目录的系统显示名。Windows 可能把 Users 显示为“用户”。整套验收可在测试进程中将 TMP、TEMP 和 TMPDIR 指向本轮独立且各级显示名与目录名一致的绝对路径，保留完整路径、唯一文件选中和私有窗口关闭检查。原本要求整套时，换路径后从头连续验收。仅验导出时重跑受影响的专项。见[现场复核](../../../../artifacts/local-ai-latency-upgrade-20261218/checks/private-export.json)。

改验收入口自身时，先运行 `& $python -B .\tests\test_installed_release_suite.py -v`。调整分组探针时，在 `tests/WorkspaceWindowProbe` 下另跑 `python -B -m unittest test_customization_sections test_window_layout_sections test_landing_continuity_layout test_related_controls`。它通过真实 PowerShell 入口，用轻量脚本代替编译和窗口操作，检查实际启动顺序、旧回执失效与模式边界。再按改动范围实测相应入口。日常产品验收无需附加这套脚本测试。

若用 Python 从 PowerShell 7 间接启动 Windows PowerShell 5.1，先按实际调用链读一遍发布清单，确认 Microsoft.PowerShell.Utility 来自子进程自己的 $PSHOME，并用 Get-FileHash 复算程序摘要、用 Get-Command Get-StartApps 核实入口。若继承的 PSModulePath 使 5.1 误载其他版本的模块，只在启动该子进程的环境副本中移除此变量，再用同一调用链复测。汇总失败要单列，保留原分项回执。日常安装后的静态核对见[日常安装](#日常安装)。

专项示例取本轮候选程序。单独跑 Python 用例前先编译探针。每次换新输出目录。真实视频、图片、记忆和物理输入用例另看[工作区 SOP](workspace-ui-sop.md#正式安装包)，参数和影响范围不同。

```powershell
dotnet build .\tests\WorkspaceWindowProbe\WorkspaceWindowProbe.csproj -c Release
if ($LASTEXITCODE) { throw 'Probe build failed' }
$target = Join-Path $stage 'QwenLocalChat.WinUI.exe'
$caseDir = Join-Path $run ('theme-caption-' + [guid]::NewGuid().ToString('N'))
& $python -B .\tests\WorkspaceWindowProbe\theme_caption.py --exe $target --out $caseDir
if ($LASTEXITCODE) { throw 'Caption check failed' }
$result = Get-Content -LiteralPath (Join-Path $caseDir 'receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($result.status -ne 'PASS') { throw 'Missing or failed receipt' }
```

## 安装与回退

### 日常安装

1. 先确认升级范围、旧程序位置、旧安装包与[数据恢复点](#数据和恢复点)。记录工作区指针、用户保留的快捷方式及独立组件的版本和摘要。若准备复用选测或整套候选，先核实定版记录仍为 READY，`candidate-progress.json` 的 `Completed` 指向本次已核实的候选汇总，保留同目录清单、分项原件和同一套验收脚本。复核选测依据、未验项和独立专项。中断、扩选、单组重试或改过判据时先按[候选续测](#候选验收与续测)补齐和汇总。确认用户允许关闭窗口，等在途工作保存或结束。按需要保留后台模型服务。若用户正在使用且未同意关闭，保留候选和回执，写明尚未安装。
2. 检查所有正在运行的同名进程及其路径，确认目标客户端已正常退出。用 `Get-FileHash -LiteralPath $setup -Algorithm SHA256` 与交付记录的安装包摘要逐字核对，不一致就停止。按[向导说明](windows-installer.md)运行已核对的包。留意向导可能重新推荐盘符，原位升级要确认目标位置。保留安装日志和退出结果。安装时关闭安装完成后启动应用的选项。
3. 重新发现安装路径，再执行下面的检查。若另开终端，先恢复[环境](#1-本地基础检查)并载入[文件核对函数](#3-核对文件和实际窗口)。`$reference` 指向构建时留存的清单，`$version` 为该清单中的版本字符串，`$run` 为本轮回执目录。回退时改用旧包对应的材料，另建回执目录。如果只有公开下载包，先核对其发布摘要，记录缺少独立文件清单，单独核对安装注册与快捷方式。

```powershell
. .\tools\get-installed-release.ps1
$actual = Get-LocalAiInstalledRelease
if (!$actual -or $actual.Source -ne 'InnoUninstallKey') {
    throw 'Check the registered installation'
}
$actual | Format-List InstallLocation, Executable, Version
Test-LocalAiReleaseFiles -Directory $actual.InstallLocation -ReferenceManifest $reference -ExpectedVersion $version
$installedChecks = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', '.\tests\verify-installed-release.ps1',
                     '-ReleaseDirectory', $actual.InstallLocation, '-OutputDirectory', $run, '-Python', $python)
```

4. **只选一个静态核对入口。** 单项或独立专项验收后用下列命令，查回执的 `ShellRegistration`，包括开始菜单和已有桌面入口。若原有桌面快捷方式须保留，加 `-RequireDesktopShortcut`。不要省略模式参数，无模式的正式发布检查会启动全套测试。

```powershell
powershell.exe @installedChecks -ShellOnly
if ($LASTEXITCODE) { throw 'Installed launch entries failed' }
```

有定版选测或整套候选汇总时，改用以下命令核对同一份证据。沿用同一个 `$run`，安装端不传 `-Scoped`。若候选用了 `-FirstChatModel`，传入同一模型文件以核对摘要，不会启动模型或追加首问测试。不要沿用旧版本的任务脚本。

```powershell
powershell.exe @installedChecks -LocalUpdate
if ($LASTEXITCODE) { throw 'Installed files or candidate evidence differ' }
```

   - 核对注册路径、版本、快捷方式、清单中每个文件的相对路径、长度与 SHA-256，以及定版记录、测试输入、运行条件、汇总和原始分项。只允许候选目录切换到登记的安装位置。选测 `SCOPED_PASS` 必须与 Scope 每项及其来源相符。整套 `PASS` 或分组 `GROUPS_PASS` 须覆盖 26 组。独立 `FOCUSED_PASS` 不能充当定版汇总。
   - 核对退出码为 0，`local-update.json` 为 `LOCAL_REVIEW_REQUIRED`，`PrivateProbes=NOT_RUN`，`Executed`、`InstalledReceipts` 和 `ReceiptSha256` 均为空。`Candidate` 指明候选汇总、摘要和选测依据，`Reused` 只引用候选已验项。核对 `Unverified` 和 `UnverifiedSpecialists` 与候选未验范围一致。按 `OutsideSuiteRequired` 核对下面的静态项目。
   - 候选撤回、计划或摘要变化、缺项、环境不符时，保留差异并查明原因。两个阶段沿用相同的 PowerShell 启动方式，尤其留意嵌套调用造成的 PSModulePath 差异。需要补验就回到候选，不自动在安装目录开跑。

5. **记录安装结果。** 比对快捷方式目标和工作目录、原工作区指针、需保留的数据和设置，核对安装前后的额外文件及来源（包括 `AdditionalFiles` 中的卸载文件、独立视频工具和缓存）。按实际结果分别写明候选验收范围和已安装版本。到此结束，不从开始菜单启动，不再做首启、功能、界面、动效、模型或原稿复测。

只有用户另行明确要求安装版实测时才单独执行相应检查，例如在有候选汇总时用 `-LocalUpdate -Recheck` 显式指定组或专项。公开发布、CI 与开发包部署遵循各自独立流程。

### 出错时怎么处理

| 发现问题 | 处理和停止条件 |
|---|---|
| 构建或候选测试失败 | 暂停安装。保存失败输入、日志、程序哈希和回执。先分清产品、测试、环境或样例差异。修正后重跑失败路径和相关对照 |
| 版本、入口、清单不一致 | 先查进程路径、安装记录、开始菜单、候选清单和工作区指针。未确认实际运行对象前不覆盖、不删目录 |
| 安装后异常 | 暂停继续分发，保留安装日志及新增用户内容。确认旧程序能读现有格式后，按已授权的恢复范围，用已验的上版安装包恢复原目录。静态核对上版清单、快捷方式及保留的任务数据 |
| 降级兼容未知、文件无法读取或没有可靠旧包 | 先在副本上恢复配套数据并验证。保护现有数据，单独保留此次升级后新增的工作。不能证明可恢复时停止覆盖，写明当前可用入口、缺失证据和待处理步骤 |
| 用户仍在使用或验证没有完成 | 记录最后已通过的步骤、失败或未验范围、可恢复版本和下次从哪里继续。`RUNNING`、旧截图及无回执的构建都不能当作新版本已通过 |

**其他发布方式。** `deploy-winui.ps1` 和 `verify-rejected-release.ps1` 涉及开发包注册，A/B 恢复只适用于相应开发部署。按[开发版说明](workspace-ui-sop.md#候选版与失败恢复)在允许注册的独立维护环境处理。`build.ps1` 用于旧 WinForms。日常安装版更新使用上面的 Inno 路径。

## 公开发布

- 本地交包、提交推送和公开发布是独立动作，按授权执行。整理本轮输入、变更说明、未验项和已知限制，检查工作树、许可、隐私、目标仓库与分支。涉及提交同步时，核对本地提交、目标跟踪分支和远端提交一致。
- [Windows installer](../../.github/workflows/windows-installer.yml) 当前调用构建脚本时不传版本。准备公开版本时，在待发布的提交中更新[构建脚本](../tools/build-release-installer.ps1)默认版本，或让工作流显式传入目标版本。本地的 `-Version` 不影响 CI。生成包名、清单或实际文件版本不符就停止发布，修正后重新构建。CI 中有安装、升级和入口迁移演练，不能直接照搬到日常账户。
- 选同一提交由 `push` 或 `workflow_dispatch` 触发的成功运行。取 `LocalAI-verified-installer` 中的安装包及 `SHA256SUMS.txt`，按[公开发布前核验](windows-installer.md#公开发布前核验候选包)运行 `tools/verify-release-candidate.ps1`，提供仓库、完整提交、运行 ID 和候选目录。`tests/verify-release-candidate.ps1` 只测试校验工具本身。
- 未获发布授权时止于候选核验。获准发布后核对标签、下载链接、包名、文件大小、SHA-256 和适用范围。更新说明写用户能感知的变化、数据兼容性、需要手动处理的事项和已知问题。未交付的改动留在待发布部分。

## 更新记录模板

每轮在稳定的版本或任务目录中维护一份记录。已有交付报告时直接补齐。完成一个阶段就更新状态，避免把“已构建”“候选已验”“已安装”“安装已验”“已公开”混在一起。文档或配置更新可以标记不适用。

```markdown
# Local AI 更新记录 · 日期与主题

- 本次目标和交付范围
- 更新前的入口、安装路径、版本、工作区和服务状态
- 候选版本、发布原件、继续维护所用的源码与规则版本、额外差异、依赖和排除项
- 用户能看到的改动、保留项、兼容及迁移办法
- 当前状态、最后通过的检查、未通过或未跑的项目
- 涉及方向时，记录用户想省下的那一步、实际入口、依据、简单替代、不同题材下的收益和停止条件。对照落实决定的入口、验收和后续维护材料，标明随动项、保留项与证据
- 同一模型前后实答与改稿量、首次输出和总等待、额外确认、误触及撤回成本，单列未实测项
- 功能验证与实际收益分别判断，写清继续、缩小或暂停的理由和重新评估的条件

| 用例 | 输入与入口 | 预期 | 结果、实际版本和证据 |
|---|---|---|---|
| 原例 | | | |
| 新例 | | | |
| 正常对照 | | | |
| 保存、重开或失败恢复 | | | |

- 安装包路径、SHA-256、发布清单、安装及验收回执
- 以已装版为基准的实际改动、各调用方与关联操作、排除依据、选测或整套范围。列明候选实跑项、复用来源、组外专项、未验和失效项、环境和额外文件差异
- 已安装版本、清单、快捷方式和原数据静态核对结果，公开运行与链接（适用时）
- 设计原稿版本与后续决定、定版候选的首页连续切换、原稿交互和独立复核回执，以及所有已放行或未放行的偏差
- 回退包、数据备份、可恢复范围和恢复验证
- 清理结果、遗留影响、下一步和复验入口
```

**收尾。** 按实际影响更新产品说明、专项 SOP、测试和工作流引用。保留原件、成品、必要恢复材料和可信回执。释放测试进程，核对归属、绝对路径、占用和重解析点。清理本轮多余副本时，[分开执行检查、删除和复核](windows-installer.md#隔离构建后的临时目录清理)。最后从保留路径重读成品与证据。协作时，在记录里注明本轮未提交、未安装或未发布的部分。

**维护依据。** 分阶段检查和异常时停止推进沿用 [Microsoft 安全部署建议](https://learn.microsoft.com/en-us/azure/well-architected/operational-excellence/safe-deployments)。区分未发布内容与版本说明参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。具体命令以本仓库的脚本和工作流为准。
