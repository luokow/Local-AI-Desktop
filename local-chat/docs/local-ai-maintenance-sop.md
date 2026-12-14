# Local AI 维护与更新总 SOP

适用于 Local AI Windows 客户端、配套模型服务、视频和汉化工具。**先确定这次要交到哪一步，再按改动选择检查。** 每轮只留一份更新记录，写明实际运行版本、候选版本、验证结果和回退位置。本文保存做法，具体版本号留在当轮记录里。

[确定范围](#确定范围) · [核对现状](#核对现状) · [按改动选择验收](#按改动选择验收) · [构建和验证候选版](#构建和验证候选版) · [安装与回退](#安装与回退) · [公开发布](#公开发布) · [更新记录模板](#更新记录模板)

**常用走法**

- 修一个问题，先填原例、新例和正常对照，按表选相关测试，交付时注明测的是哪个版本。
- 准备下一版，先读上次的更新记录和本机安装状态。若上一份候选尚未装到本机，先查它与当前源码的差异，避免以旧安装为起点遗漏已经交付的修改。
- 只安装之前交付的包，从[日常安装](#日常安装)开始。沿用那次的清单和校验值，不必再编译客户端。

## 确定范围

涉及产品方向、特色或自动处理时，先按[产品方向和取舍](product-direction.md)核实用户在哪儿做这件事。把举例说明的体验和要开发的功能分开。对普通聊天，优先复现与题材无关的等待、信息丢失或重复操作，再用现状、简单办法和小原型对照。纯修复和例行构建按各自范围检查。

| 这轮要做什么 | 从哪里开始 | 做到哪一步可以交付 |
|---|---|---|
| 更新说明、流程或验收文档 | 对照现行代码、参数和实际入口 | 链接可达，示例可解析，安全的只读步骤已实跑。无需发布应用 |
| 更改本机配置、模型或工作流 | 记录原档案、配置路径、进程归属与可恢复副本 | 用所选档案做一次真实任务，重开后选择保留。只换配置时无需重打包 |
| 修缺陷、加功能、改界面 | 复现旧问题，确认共享逻辑、独立选择与保存格式 | 代码与对应测试通过，写清验证用的是源码、暂存版还是安装版 |
| 交安装包 | 在上述基础上冻结输入，选定版本 | 交付可核对的安装包、清单、候选实测和未验项。当前安装状态单列 |
| 替换日常安装 | 确认用户允许升级和关闭客户端，准备上版及数据恢复办法 | 安装目录、开始菜单、必要的桌面入口、原问题和原工作区逐项复核 |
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

## 按改动选择验收

先沿界面或请求找到实际保存和读取逻辑，再反查同用一份数据的页面、导出、重启恢复和安装资源。改动跨域时合并相关行。下表的 Python 文件均在 [WorkspaceWindowProbe](../tests/WorkspaceWindowProbe/) 下，启动和汉化工具另有链接。用例参数以对应文件的 `--help` 为准。

| 改动 | 维护入口与重点用例 | 验收到用户能做的事 |
|---|---|---|
| 启动、窗口、路径、快捷方式 | `AppPaths`、`WorkspaceStartup`、`StartupMark`、`MainWindow`、[启动探针](../tests/StartupWindowProbe/)、`workspace_reconnect.py`、`close_prompt.py` | 按[首屏验收](workspace-ui-sop.md#启动标识与完整首屏)测普通和带历史的启动。分别记录新进程、主题标识、完整主页、首次输入与会话恢复时间。快速重开不重复显示标识，工作区移走后能重连，重启能读回两份草稿 |
| 刚启动就点设置、首次操作卡顿 | `MainPage`、`RuntimeSettingsPanel`、[设置响应探针](../tests/SettingsStartupProbe/)、`settings_layout.py`、`customization.py` | 按[设置首次打开验收](workspace-ui-sop.md#刚启动时打开设置)对照立即点、空闲后点、同进程重开。另测连续输入时界面线程等待、选区和焦点，核对没有改写偏好或拖慢首屏 |
| 聊天、附件、长回复、导出 | `MainPage`、`ConversationSessionStore`、`ChatAttachments`、`ChatOutputReview.cs`。`task_recovery.py`、`edit_regeneration.py`、`chat_stream_reading.py`、`export_roundtrip.py`、`chat_message_copy.py`。选段引用、旧记录差异和改稿约定见[用法与自动处理回归入口](chat-edit-and-reuse.md#回归入口) | 发带附件的问题，试部分文件失效、失败恢复、编辑重生成、停止和重开。读到中段时不被拖走。导出后从磁盘读回，核对重复提问和最新回复的边界 |
| 设置、语言、历史、导航、快捷模块 | `WorkspaceHistoryPolicy`、`WorkspaceLayoutMetrics`。`customization.py`、`conversation_history_management.py`、`settings_layout.py`、`chat_turn_navigation.py` | 用同名不同内容的记录按 Id 恢复，宽窄窗切换、置顶、排序、隐藏后重开。语言往返不改提示词和自定义文案。拖动手感另用独立测试环境验证 |
| 主题、图标、标题栏 | `AppearanceCatalog`、`AppearanceTheme`、`UiStyleNames`。`icons.py`、`theme_sweep.py`、`theme_caption.py`、`text_selection_theme.py`、`toggle_theme.py`、`close_prompt.py` | 按[主题画风与换款 SOP](workspace-ui-sop.md#内置主题的画风与换款-sop)核对预览、三页、头像、旧搭配和独立图标。切换前后及中途比较同帧原生按钮与邻区，另验启动、失焦和遮罩。只报告实际采到的帧 |
| 模型导入、启动、复用与释放 | `ModelProfileConfiguration`、`QwenServiceManager`、`ModelRestartTransaction`。`first_question.py`、`operations.py`、`model_start_feedback.py` | 取消导入仍有草稿，重试能发出首问。核对档案、进程、端口、共享与独立模型、启动失败和关闭范围。真实推理改动另用本地 GGUF 验证回复 |
| 长期记忆、日志、MCP | `MemosStdioClient`、`MemoryWriteQueue`、[生命周期检查](../../scripts/lifecycle-acceptance.mjs) | 在隔离配置分别验证开关、召回失败仍可聊、成功后写入、关闭时待写项和日志边界。模型本来停着时，健康查询应维持原状。真实读写使用测试库 |
| 视频档案、排队、生成、预览 | `VideoGenerationPanel`、`ComfyUiServiceManager`、`VideoJobQueue`、`MiniMaxH3VideoClient`。`video_first_setup.py`、`video_relocation.py`、`video_versions.py`、`video_real_e2e.py`、`video_versions_real.py` | 首配取消保留提示词，切页不丢任务，取消不误伤其他任务。改生成链路时核实真实工作流、首帧、进度、播放和成片解码。[成片版本与草稿](workspace-ui-sop.md)分别验收。移动成片后先选损坏文件，再从原会话找回正常片。[视频排障](video-generation-checkpoint-and-oom-20260812.md) |
| 视频工作流、模板与自动画质 | `VideoGenerationPanel.Workflows`、`VideoGenerationPanel.Graph`、`VideoWorkflowImport`、`VideoQuality`。[窗口和纸船复测](workspace-ui-sop.md#视频工作流与自动画质) | `video_workflows.py` 先看旧连线再打开不同草稿，比较实际节点及读回值，验证缺项不改草稿。`video_workflow_real.py --roundtrip` 检查真实成片，`video_water_compare.py` 对照水面异常和船身触边 |
| 游戏、文本与图片汉化 | `HanhuaPanel`、`HanhuaProcessHost`、`HanhuaJobStore`、[汉化工具](../../hanhua/tools/)。`hanhua_queue.py`、`hanhua_submission.py`、`glossary_customization.py`、`image_single_file_export.py`、`image_real_e2e.py`、`hanhua_vision_probe.py` | 对照已提交的目录、引擎和词表，试改草稿、更新、出队、取消、续翻与重开。游戏核对说话人和分支边界，同一句进到对应事件看译文。漫画从原图抽字，逐框查重复句和前后对白，原件与邻图不变。按[格式与样例记录](game-release-validation-20261212.md)区分识别、写回、可启动和实际显示。改复核时从[图片和正文复核入口](../../hanhua/README.md#本地翻译后的复核)重放缺坐标、旧译切换取消、跨页勾选及撤回。用 [test_image_regions](../../hanhua/tools/test_image_regions.py) 和 [test_review_quality](../../hanhua/tools/test_review_quality.py) 再查同名成品、框内选中态、控制码换序、本机词表和缓存。专名要在“是”这类不带术语的选项里另验，检查紧邻的提问、实际分支、填入动作的译名、列表和成品。中性回答和未选事件应保留。测试目录只放测试模块，分别核对打包与日常工具的实际导入位置，检查中文词典与源码一致 |
| 安装器、后端、依赖、打包资源 | [安装定义](../installer/LocalAI.iss)、[资源清单](../tools/stage-release-content.ps1)、[许可整理](../tools/stage-third-party-notices.ps1)、[安装工作流](../../.github/workflows/windows-installer.yml) | 核对固定依赖和校验值、许可、首次安装、原位升级、目录搬迁和重复安装。专项安装或卸载演练放在可丢弃的系统或 CI，不在日常用户环境演练 |

**按影响补验。** 改共享 UI 时同步核对[界面基线](winui-ui-baseline.md)、[数值约定](winui-ui-baseline.json)和[变更记录](ui-change-ledger.json)。先看改变是否符合目标，再更新基线。涉及启动、按钮反馈或滚动过程时，从触发前观察到稳定后。涉及模型、视频、汉化或记忆结果时，模拟服务通过只说明流程可走通。若缺少真实输入、运行条件或外发授权，写明未验证的部分。真实数据、云端请求和模型启停只在本轮授权范围内使用。

### 游戏汉化的多行对白

本机 Sakura 用换行区分不同译文。测试时在两句单行对白之间放一条带控制码的多行对白，比较耗时，核对每句译文仍属于原来的人和位置。原文中有跨行的条件和结果时，要在游戏里读完整句，例如“降低异常状态概率”和“完全免疫”不能互换。检查重试时是否保留整句、换行、缩进和变量。另用缺行、空回复、断网和结构化模型作对照。模型已回复但行数有误时，不应按网络故障等待重试。

### RPG Maker 的名称和效果

按位置回读可以发现写错字段或旧值残留，译意还要单独核对。用空译表跑一次，再用带有玩家自定名称的旧表复跑。把同系列不同等级放在一起读，区分单体和全体、HP 和 MP 上限、魔法力、概率降低与完全免疫。用名称相同、效果不同或角色重名的例子，核实程序只在游戏数据库类别、名称和对应说明都吻合时填入标准译名。未确认的英文残留、同系列译名不一致和明确的等级错位应能从正文复核找到，另查词表、保留原文、全局和单处改译都能维持。实机观察主菜单、对话、选项与帮助窗口，记录超宽、超行、含控制码而未量的项目。已有复核决定、未经确认的贴图和原版文件分别比较。

## 构建和验证候选版

命令按本轮范围选用，按顺序在同一 PowerShell 会话执行。示例中的 `$python` 和 `$iscc` 使用本机现有路径，其他电脑替换成已验证的路径。用 [global.json](../../global.json) 选 .NET 10 SDK。WinUI 构建需 Windows SDK 10.0.26100，生成安装包还需 Inno Setup 6.7 或更高的 6.x。全新检出先按[部署指南](../../docs/deploy-local-ai.md)准备配置，不要为跑测试覆盖现有用户档案。

### 1. 本地基础检查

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

在“修改回答”里，将会议时间改到下午，核对提前提醒和手工调整两个选项。默认联动的方框要能看见勾，手工核对框应为空。取消联动后检查空框、保存结果和撤销。设置页复选框也要一起验收。`chat_automatic.py` 的 `local_links` 用 `capture-element` 核对实际指示符像素。私有桌面的原生截图可能只含边框或上一帧，验收弹窗时可用 `capture-dialog` 直接读取当前 XAML 弹窗，核对标题、内容与按钮。空白、重复或与当前动作无关的截图不能证明外观通过。

Debug 编译只检验构建。用原生窗口验收时，优先使用本轮发布目录。若临时使用 Release 自包含构建，先核对输出中的 `resources.pri`、`Assets\AppIcon.ico`、`Assets\AppIconMark.png` 和运行依赖均来自同一版。应用起不来先看启动日志，缺资产时先补同版产物，再走原入口。不要把缺少打包步骤的目录当作安装候选。

使用独立源码副本跑完整核心测试时，在副本根保留 `llama` 目录标记（可为空）和原始工作流 `runtime/workflows/minimax-h3-api.json`。仅在空白隔离目录里，把 `runtime` 下的 `model-service`、`model-profiles`、`video-model-profiles` 三份 `.example.json` 各复制为对应的 `.json`。不要复制或覆盖日常配置。按上面的 `dotnet run --project` 启动，部分用例会以当前可执行文件重新启动测试助手，直接用 `dotnet` 加 DLL 路径会改变子进程入口。

涉及 MemOS 的 Node 实现时，在仓库根运行 `npm test`。需要验证工具生命周期时，先读[脚本](../../scripts/lifecycle-acceptance.mjs)和 [package.json](../../package.json)。`npm run accept:lifecycle:read-only` 需要模型起初已停止。`recall` 和 `remember` 会触发真实调用，后者使用隔离库。不能为通过用例擅自中断日常服务。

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

本轮目录应位于待清理的暂存区之外。以下示例将回执放在仓库根的 `artifacts\checks` 下。每轮使用新目录，避免读取上一次的成功结果。

并行开发中需要把验收脚本复制到独立目录时，按受测版本逐文件核对 `tests` 及其素材目录，保留相对路径和对应的资源、工作流。生成的 `bin`、`obj` 和缓存可另行重建。只按源码后缀复制会漏掉视频迁移用的 [neutral-preview.mp4](../tests/WorkspaceWindowProbe/fixtures/media/neutral-preview.mp4)。运行前从[普通版验收入口](../tests/verify-installed-release.ps1)核对直接调用的脚本、循环列出的用例和探针项目。尤其检查与入口同级的 [verify-winui-shell-icon.ps1](../tests/verify-winui-shell-icon.ps1)。仅复制 `WorkspaceWindowProbe` 会让首次启动检查在读取窗口图标时中断。若回执在准备素材或调用脚本时报告找不到文件，先确认缺失的是测试依赖还是安装内容。补齐同版测试依赖后，用原参数重跑失败项，通过后再整套复验。

多个任务共同验收一版时，汇总前按版本、安装路径和组件散列值核对各项结果。把引用的分项回执与日志一起按版本保存。其他任务补测后可能刷新原文件，复核时按保存的那一版检查。

```powershell
$run = Join-Path (Resolve-Path ..).Path ("artifacts\checks\" + $version + '-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $run | Out-Null
$reference = Join-Path $run 'release-manifest.json'
Copy-Item -LiteralPath (Join-Path $stage 'release-manifest.json') -Destination $reference
Test-LocalAiReleaseFiles -Directory $stage -ReferenceManifest $reference -ExpectedVersion $version
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\verify-installed-release.ps1 -ReleaseDirectory $stage -OutputDirectory $run -Python $python -SkipShellRegistration
if ($LASTEXITCODE) { throw 'Staged release checks failed' }
```

[普通版验收脚本](../tests/verify-installed-release.ps1)在私有桌面、临时用户根中启动指定目录的程序。核对它打印的 `installed-…\receipt.json` 中 `Status`、`Executable`、`ExecutableSha256` 和各子回执。**跳过 Shell 校验时，回执目录名仍含 installed，只能登记为候选验证。** 若只跑专项，逐项列名，未跑总验收就写明。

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

1. 先确认升级范围、旧程序位置、旧安装包与数据恢复点。确认用户允许关闭窗口，等在途工作保存或结束。按需要保留后台模型服务。若用户正在使用且未同意关闭，保留候选和回执，写明尚未安装。
2. 检查所有正在运行的同名进程及其路径，确认目标客户端已正常退出。用 `Get-FileHash -LiteralPath $setup -Algorithm SHA256` 与交付记录的安装包摘要逐字核对，不一致就停止。按[向导说明](windows-installer.md)运行已核对的包。留意向导可能重新推荐盘符，原位升级要确认目标位置。保留安装日志和退出结果。安装后先让目标客户端保持关闭，便于完整私有桌面验收。
3. 重新发现安装路径，再执行下面的检查。若另开终端，先恢复[环境](#1-本地基础检查)并载入[文件核对函数](#3-核对文件和实际窗口)。`$reference` 指向构建时留存的清单，`$version` 为该清单中的版本字符串，`$run` 为本轮回执目录。回退时改用旧包对应的材料，另建回执目录。如果只有公开下载包，先核对其发布摘要，记录缺少独立文件清单，仍可单独执行安装入口和实窗验收。

```powershell
. .\tools\get-installed-release.ps1
$actual = Get-LocalAiInstalledRelease
if (!$actual -or $actual.Source -ne 'InnoUninstallKey') {
    throw 'Check the registered installation'
}
$actual | Format-List InstallLocation, Executable, Version
Test-LocalAiReleaseFiles -Directory $actual.InstallLocation -ReferenceManifest $reference -ExpectedVersion $version
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\verify-installed-release.ps1 -ReleaseDirectory $actual.InstallLocation -OutputDirectory $run -Python $python
if ($LASTEXITCODE) { throw 'Installed release checks failed' }
```

4. 通过后查总回执中的 `ShellRegistration`，开始菜单应有唯一正确入口，已有桌面快捷方式应指向相同程序。`-ShellOnly` 仅检查入口。`-RequireDesktopShortcut` 仅用于确实需要桌面入口的场景。首次真实对话可在完整命令追加 `-FirstChatModel <本机 GGUF 路径>`。先确认首次启动配置中的模型端口空闲，端口被占用时保留原服务并记录冲突。
5. 从日常入口打开，重走原例、新例和正常对照。确认原工作区、会话和草稿、用户选择、任务结果及模型状态符合预期。测试数据只写隔离根。若只验了私有桌面，单列日常入口或真实数据尚未核验。升级改变格式时，另验旧数据副本升级、保存、重开和恢复。

### 出错时怎么处理

| 发现问题 | 处理和停止条件 |
|---|---|
| 构建或候选测试失败 | 暂停安装。保存失败输入、日志、程序哈希和回执。先分清产品、测试、环境或样例差异。修正后重跑失败路径和相关对照 |
| 版本、入口、清单不一致 | 先查进程路径、安装记录、开始菜单、候选清单和工作区指针。未确认实际运行对象前不覆盖、不删目录 |
| 安装后异常 | 暂停继续分发，保留安装日志及新增用户内容。确认旧程序能读现有格式后，按已授权的恢复范围，用已验的上版安装包恢复原目录。重新核对上版清单、入口和关键任务 |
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
- 候选版本、源码提交或快照、额外差异、依赖和排除项
- 用户能看到的改动、保留项、兼容及迁移办法
- 当前状态、最后通过的检查、未通过或未跑的项目
- 涉及产品方向时，记录实际使用的客户端和入口、依据、用户想省下的那一步、简单替代、不同题材下能否复现，以及什么情况下停止
- 同一模型前后实答与改稿量、首次输出和总等待、额外确认、误触及撤回成本，单列未实测项
- 功能验证与实际收益分别判断，写清继续、缩小或暂停的理由和重新评估的条件

| 用例 | 输入与入口 | 预期 | 结果、实际版本和证据 |
|---|---|---|---|
| 原例 | | | |
| 新例 | | | |
| 正常对照 | | | |
| 保存、重开或失败恢复 | | | |

- 安装包路径、SHA-256、发布清单、安装及验收回执
- 已安装版本和入口实测、公开运行与链接（适用时）
- 回退包、数据备份、可恢复范围和恢复验证
- 清理结果、遗留影响、下一步和复验入口
```

**收尾。** 按实际影响更新产品说明、专项 SOP、测试和工作流引用。保留原件、成品、必要恢复材料和可信回执。释放测试进程，核对归属、绝对路径、占用和重解析点。清理本轮多余副本时，[分开执行检查、删除和复核](windows-installer.md#隔离构建后的临时目录清理)。最后从保留路径重读成品与证据。协作时，在记录里注明本轮未提交、未安装或未发布的部分。

**维护依据。** 分阶段检查和异常时停止推进沿用 [Microsoft 安全部署建议](https://learn.microsoft.com/en-us/azure/well-architected/operational-excellence/safe-deployments)。区分未发布内容与版本说明参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。具体命令以本仓库的脚本和工作流为准。
