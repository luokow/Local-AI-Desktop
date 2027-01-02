# Local AI 维护与更新总 SOP

适用于 Local AI Windows 客户端、配套模型服务、视频和汉化工具。**先确定这次要交到哪一步，再按改动选择检查。** 有实际改动时，每轮只留一份更新记录，按需写明实际运行版本、候选版本、验证结果和回退位置。本文保存做法，具体版本号留在当轮记录里。

[确定范围](#确定范围) · [对照成熟产品查漏](#对照成熟产品查漏) · [核对现状](#核对现状) · [按改动选择验收](#按改动选择验收) · [构建和验证候选版](#构建和验证候选版) · [安装与回退](#安装与回退) · [公开发布](#公开发布) · [更新记录模板](#更新记录模板)

日常更新先对照已装版和累计改动。沿用隔离快照时，用上次发行源码、当前开发目录和日常配置实际指向的工具逐项对照，写清已包含、待合入、被取代和仍在试验的差异。对仍在验收的独立分支，按上次安装点、原始增量与本轮候选核对；未合入项写明缺哪次实测、证据位置和重开条件。交付记录里的已实现项对照实际入口、读写和服务返回。版本号跨过独立候选不代表已合入。补齐打包清单后，在只含测试文件的目录分别从候选包和实际工具路径导入，走到按需加载的依赖，防止开发目录掩盖漏包。单项用 [`-Group`](#候选验收与续测)，多个风险合并成一份 [`-Scoped` 计划](#组内按风险选测)，用[定版汇总](#定版选测交付)核对。只装已交付的包，从[日常安装](#日常安装)开始。

每轮验收结束即做[验收截图收尾](windows-installer.md#验收截图收尾)，包括单项、专项、补测、独立走查和未安装的候选。保留必要记录和关键原图，清理已确认多余的过程图。等待复核、续测或仍用于定版的证据先留，到依赖解除时由当轮维护者复查。

## 确定范围

增改主导航入口时，先按[新增工作区](workspace-ui-sop.md#新增工作区)从真实入口列出共用行为与专用例外，定版前在候选窗口核对。独立后端和独立回执也要核对共用行为。

先按[本机使用定位](product-direction.md#本机使用定位)核实用户在哪个客户端做什么，拿哪份成品判断收益。收到“继续优化”也先按[已有功能怎样取舍](product-direction.md#已有功能怎样取舍)判断是否值得改。普通聊天另按[普通聊天怎么验](product-direction.md#普通聊天怎么验)处理。

**只给建议时就查关联。** 建议会改变产品方向、默认行为、操作或验收时，在答复里点明采纳后哪条 SOP、相邻入口和验收例要跟着变，哪些独立选择要保留。沿用原约定就说清依据。只问建议时不改手册、不排开发。只授权改流程时，同步相关指引，把现行行为与拟议改法分开写。

对值得改善的步骤，逐项[对照成熟产品查漏](#对照成熟产品查漏)，再按[可视化操作与编辑](workspace-ui-sop.md#可视化操作与编辑)核对日常入口。在更新记录中交代哪一步可以直接在对象上完成、怎样避免改错对象，或保留集中设置的理由。验收按这次实际改变的操作选择。

复用以前看过的教程、界面样稿、模型对照或测试输入时，从[本机优化参考素材](../../../../local-ai/参考素材/README.md)按问题找原件和当时的实测。外部示例只提供参考，界面验收仍以[工作区 UI SOP](workspace-ui-sop.md)中选定的样稿和后续决定为准。

**获准变更后按影响同步。** 从实际入口和结果两头查，和改动记录对照。定位和取舍只在产品方向维护，执行步骤改本页，界面与跨区行为改[关联项检查](workspace-ui-sop.md#关联项检查)及对应专项。再核实现、测试、使用说明、[维护快照](#核对维护快照)和下次接手的项目指引。已有链接能引到现行要求就沿用。由本轮维护者从日常入口用原例和一个应保留的对照复查，仍会引向旧做法的，在授权内纠正并复验，超出范围的说明缺口。纯修复和例行构建按实际影响检查。

| 这轮要做什么 | 从哪里开始 | 做到哪一步可以交付 |
|---|---|---|
| 更新说明、流程或验收文档 | 对照现行代码、参数和实际入口 | 链接可达，示例可解析，安全的只读步骤已实跑。无需发布应用 |
| 更改本机配置、模型或工作流 | 记录原档案、配置路径、进程归属与可恢复副本 | 用所选档案做一次真实任务，重开后选择保留。只换配置时无需重打包 |
| 修缺陷、加功能、改界面 | 复现旧问题，确认共享逻辑、独立选择与保存格式。按[影响](#按改动选择验收)选[单项](#候选验收与续测)或[多项](#组内按风险选测) | 在目标版本验完相关操作和对照即可。注明源码、候选或隔离安装版。单项无需为汇总重跑 |
| 交安装包 | [冻结输入并构建](#2-生成普通安装包) | 交付可核对的包、清单、[候选回执](#候选验收与续测)及未验项。当前安装状态单列 |
| [替换日常安装](#日常安装) | 确认用户允许升级和关闭客户端，准备上版及数据恢复办法 | 安装前验原问题，安装后静态核对版本、文件、快捷方式、工作区指针和数据 |
| [公开发布](#公开发布) | 使用已确认的提交和对应的 Windows installer 工作流 | 归档一致且获准发布后，再核对公开下载物和更新说明 |

实际改动沿用一份[更新记录](#更新记录模板)。先写“从哪个入口，拿哪份输入，做什么，最后应当看到什么”。按改动填写下列用例。

1. **原例**。保留旧版能重现的输入、动作和错误结果。遇到等待，分别记录操作反馈、可继续操作和真实完成的时间。
2. **新例**。改变一个会影响判断的条件，例如换同名会话、切换顺序、另一种主题或移动输出文件。先写出预期。
3. **正常对照**。列出不能跟着改变的选择，例如独立背景、其他模型档案、别的任务或已经校对的译文。

### 对照成熟产品查漏

先按[确定范围](#确定范围)分清这轮只提建议、改流程还是改产品。按[本机使用定位](product-direction.md#本机使用定位)选一件具体的工作，说明哪一步会误发、丢稿、重复付费或返工，改善后能省下什么。每次新增或优化一项能力，在定方案前用同一任务查网上已在用的产品。直接看官方操作说明、接口文档、发布记录或维护中的源码。对照实际使用的版本、平台、模型、账号条件和授权边界。已有调研可以复用，容易变化的字段、费用和限制要回到原文。纯文字修订、按原约定修复和例行构建不用重选方案。缺少公开依据时记下未知项和本机替代验证，不能据此默认兼容。

1. **先列用户要完成的事。** 从第一次准备到第二天接着改，把入口和结果各找一遍。新模型、新工作区和新服务要把相关工作区放在一张表里，沿同一份原稿走一遍。先看成品要用到的操作有没有整段缺失，再查同义入口、设置、右键、快捷键、导入导出和独立工具。竞品面向其他用户的功能、现有入口已能完成的事、收益抵不过额外操作和维护的改动，到这里就停。影响后续判断的取舍记下理由和重开条件。
2. **逐步核对。** 按下表选择受影响的步骤。每步都记清用户选了什么，服务或工具实际收到什么，重开后哪份能继续。引用源码时同时记版本或快照，改版后分别核对原例和当前入口。把“缺入口、已有一部分、需要实测、满足条件再做、已有”分开。没有看到入口时写明查过的版本和范围，不推断从未实现。

| 环节 | 用什么判断是否漏了一步 |
|---|---|
| 准备和选择 | 新机能否知道缺件、所需资源和取得办法。目录声明、客户端支持、该账号实测分别到哪一步。对照全新安装与沿用旧设置，从有效配置追到实际脚本和写入目录。随程序提供的脚本不代表用户手选的目录也已更新 |
| 准备输入 | 同名版本、手改后切模型、长文、附件与跨区素材。核对已选、仅供对照、被截短和不会发送的部分 |
| 提交与费用 | 核实目标、份数、计费单位、上限及取消。把服务回报、估算和未知分开。分段回报时，让中途与末笔数字不同，分别核每个字段最后确认的时点 |
| 失败和恢复 | 提交前取消、已发未收到、已收到未保存、额度耗尽和重开。区分新提交、原单查询和下载，查清哪一步能安全重试 |
| 取回与局部修改 | 以实际保存的原件、版本、时码或译文位置为准。只改一处，检查相邻内容、声音、保护区和人工修订 |
| 迁移和退出 | 成品和可编辑副本分别重开。换目录、同名异物和缺件时核来源。说明归档、删除、备份、临时内容、凭据和外部留存各自的范围 |

3. **按影响取舍。** 用同一任务对比本机现有做法和成熟产品的完整操作。先看能否复用、改名、移近对象或按需显示，再决定是否新增。一个步骤省了，后面的确认、找回和重做有没有变多？在原记录写明原文链接、适用条件、缺口、采用和舍弃的理由。优先处理误传、重复费用、丢稿或无法续做。保留独立默认值，不因竞品有按钮就启用联网或替换用户设置。
4. **反查是否真解决。** 用原例、换一个条件的新例和普通正常对照，从入口到接收端再回到原稿。例如，服务 A 收到一份已改结局时，服务 B 不应收到它。四张图在第三张断开时，前两张应可用，第三张状态不明，第四张尚未发送。只查原任务号不应增加生成次数。收到回包后还要模拟文件被占用，核对能否在本机取回、重开和清除。将一份临时回包列为附件，分别检查导出的包及恢复目录。普通一句话别多弹一次确认。一次性确认还要从历史编辑、复制分支、排队和失败恢复反查。关窗重开后能取回原要求，不继承发送许可，不挤掉用户后写的草稿。从最初输入独立算一次应有结果。发送和复核若都用同一份选段或蒙版，还须把它和用户实际选的范围比对。把结果和未验范围写回下表，重开及恢复按承诺单独实测。若一次成功掩盖了可稳定判断的漏项，在最近的既有检查补上旧错例和正常对照。
5. **把测试条件换回日常条件。** 用真实的发布组件走到同一处。隔离接收端能证明收到了哪一段，公网解析、证书、服务权限和扣费要分别标明证据。实际环境卡住时保留保护措施，另验用户能否在原入口继续。例如域名被解析到保留地址时应拒绝连接，可改用用户自行粘贴的摘录，来源标成未核验。另查取消、另一个稿件和再次打开。未经许可的联网、付费或访问用户资料保留为未验。

可参照[本轮原始对照](2026-12-31-local-ai-product-gap-research.md)和[对应入口与反例](2026-12-31-local-ai-gap-followup.md)。维护快照会核对两表的编号是否一一对应，包含按需项和保留原方案的项。原始对照需写清场景、本机证据和可借鉴的做法。跟进表需保留场景、当前处理、复验条件和复查依据。缺列、空栏、重号或错配都会报出。内容是否有效仍要核原文、实际收件和重开结果。新一轮从当前产品及实际交付物重新取样。既有清单只用来查漏，不能限定新增场景。跨区的连续操作见[工作区复验](workspace-ui-sop.md#四区连用的复验)。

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
| 有效 `local-chat\data` 和 `runtime` | 会话、任务、草稿、偏好、上传素材、模型档案和工作流。兼容检查覆盖旧值、缺字段、用户自选、保存重开。安装目录中的运行模板与用户生效配置分开核对。将 `data` 下的 `chat-api.bin`、`image-api.bin`、`video-api.bin`、`hanhua-api.bin` 作为原账户保护的私有数据保留，不随发行包或诊断上传。另核对自选汉化 JSON 的位置，勿写出密钥。旧版重存可能丢失连接标识、来源或视频任务编号，降级时保留更新后的完整数据并恢复配套快照 |
| 跨版读写 | 用有差异的副本分别验证旧版读取、旧版重存、新版重开、升级前配套恢复。旧版可能显示完整文字却丢弃逐条中断标记或生图质量。用一轮停止后另写一轮的例子核对普通追问实际组包，保留完整问答和换连接作对照，核稿件编号、未改内容和恢复摘要 |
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

本轮维护者对照日常已装版和本次交付包，包含尚未安装的累积改动。沿调用方、数据读写、共享组件和资源加载追踪，再从实际入口反查同类操作、异常恢复和独立选择。按[组内选测表](#组内按风险选测)取并集，在更新记录写清关联项、排除依据和缺口。现有整套结果或后续专项暴露差异时，由当轮维护者回查初选和原回执，分清漏选、判据漏检和环境失效。稳定关联补选测，漏检补原判据，写回本轮记录。无需为比对另跑全套。

- 工作区切换与弹层改动，先按[首页命令](workspace-ui-sop.md#首页命令与生图设置)和[关联项检查](workspace-ui-sop.md#关联项检查)核对直接入口、首帧、中间状态、结果和重开。`window-layout.landing` 的四向命中记录必须含有稿直达新建和成片加载过程。只测菜单、终态或关闭按钮不能替代。视频与生图的首页参数、设置内联编辑和按稿保存用 `workspace_actions.py` 验证，另用 `workspace_api_flow.py` 的 `--case video` 与 `--case image` 检查切换保存和远端实收值，用 `image-generation-history` 核对成图与新稿，续画按 `image_continuous.py` 实际操作，另查有无其他工作区时的 Esc。运行时按钮、原生选中态和遮罩同时核对清单、真实颜色和取消后原稿。新共用工厂须把调用者接入日常清单检查，重复调用独立计数。
- [动态菜单](workspace-ui-sop.md#更多菜单与底栏)改动须同时查入口清单与首开结果。测试中见到 `ShowAt` 异常时保留首次记录，不能用重试成功抵消。核对当前页、同名记录编号、仅有一份菜单、取消后原稿和确认后的实际存储。首页、独立工作台和窄窗入口分开验。
- 改检查本身，先用旧漏项与正常对照验证。窗口切换沿 `tests/test_installed_release_suite.py`，代码和 XAML 按钮与工厂沿 `tests/test_ui_surface_inventory.py`。新检查若用到专用脚本，同时核对维护快照和候选输入依赖。受影响的交付证据由本轮维护者复核，原始记录保持不变。

- **纯 UI 美化**。颜色、圆角、间距、图标等只改外观时，候选只看受影响页面、主题、窗口状态和直接相关操作。共用样式要覆盖实际使用它的页面。只改设置卡片间距时看排版、裁切和按钮可达，不跑聊天生成、视频、汉化或固定十题。改了遮罩还要试点击和焦点。
- **局部功能**。验原例、条件不同的新例和相邻正常对照。涉及偏好或草稿就补保存和重开。混合改动合并影响范围，例如换默认题图并改了上传图优先级，还需核对已有自选图和无图回退。
- **共享逻辑和数据兼容**。能明确影响范围、各项可独立验证时，选所有受影响的调用方、数据格式和关联操作。新增可选字段要验旧值缺省、新值保存及重开、清除、其他内容保留。改公共组件要从各使用入口确认功能差异。改迁移时用升级前数据的隔离副本核对读写和备份恢复。发现新影响立即扩选，不能解释影响边界时转连续验收。
- **候选全覆盖**。核心架构改变、影响遍及全局、确需所有组或明确要求完整覆盖时，执行全部 26 组，另补组外专项。允许独立分组的任务可按证据续测。
- **连续验收**。影响不明、结果依赖组间顺序、共享进程或并发、用户要求连续通过时，在定版候选上用 `-Continuous` 从头跑完。安装或迁移可能改变运行条件时，在更新日常版前用隔离副本验证这些条件。不可逆迁移先在隔离副本验证恢复，不能恢复则停止升级。公开发布保留 [Windows installer 工作流](#公开发布)的完整要求，不能用本机复查替代。

**交互、编辑和反馈。** 从用户操作到实际结果核对五点。按风险选取，具体复现步骤随对应的测试维护。

1. 从开始、等待到结束和返回，核对用户看见的内容、可用操作和最大偏移。尺寸分档或显隐变动查[临界点两侧和反向恢复](workspace-ui-sop.md#输入卡内部)。动效、遮挡、输入层要查切回后的第一命中和真实输入，弹窗还要验移动、取消和重开。
2. 从不同对象出发，交换编辑、确认、切换和回执的次序，覆盖同名异号、不同字段、同字段冲突与目标已删除。回执前后分别查提示、草稿与实际任务归属。
3. 按实际编号、屏幕坐标、落盘内容和最终动作核对归属及排序。历史改稿与新问题分开核对草稿、附件和引用。
4. 验取消、放弃、手动改回、边界、写入失败及恢复重试。提示应随本次操作消退，独立警告、草稿和其他数据保留。
5. 用旧错件或隔离反例验证判据能拦错，修复版、变体和邻例能通过。保留同版的动作、对象和结果，缺证或失败先复验该处。

**界面。** 先做[关联项检查](workspace-ui-sop.md#关联项检查)，核对[界面基线](winui-ui-baseline.md)、[数值](winui-ui-baseline.json)和[改动记录](ui-change-ledger.json)。构建会查入口清单，仍须从实窗反查同类控件和独立状态。共用首页、导航、主题、卡片、会话反馈和布局按[工作区切换](workspace-ui-sop.md#工作区连续切换)验实际受影响的关系。按[原稿放行条件](winui-ui-baseline.md#v3-原稿对照与放行)保留过程和独立复核。位置偏好 `local-chat/data/popup-positions.json` 随用户数据保护，详见[弹窗](workspace-ui-sop.md#弹窗移动与位置恢复)。

**时点。** 所有实窗、功能和连续验收在[候选阶段](#候选验收与续测)完成。兼容或迁移先验升级前数据副本的读写、重开、旧版可读性、未改内容及恢复。[安装后](#日常安装)仅静态核对。下表按实际影响合并，含组外专项。窗口脚本在 [WorkspaceWindowProbe](../tests/WorkspaceWindowProbe/) 下。

| 改动 | 维护入口与重点用例 | 验收到用户能做的事 |
|---|---|---|
| 启动、窗口、路径、快捷方式 | `AppPaths`、`WorkspaceStartup`、`StartupMark`、`MainWindow`、[启动探针](../tests/StartupWindowProbe/)、`workspace_reconnect.py`、`close_prompt.py` | 按[首屏验收](workspace-ui-sop.md#启动标识与完整首屏)测普通和带历史的启动。分别记录新进程、主题标识、完整主页、首次输入与会话恢复时间。快速重开不重复显示标识。同一数据目录重复启动唤回原窗，保留草稿、视频页、退出确认和回复归属。重连后仍用原窗。独立目录交换启动顺序，分别读回草稿 |
| 刚启动就点设置、首次操作卡顿 | `MainPage`、`RuntimeSettingsPanel`、[设置响应探针](../tests/SettingsStartupProbe/)、`settings_layout.py`、`customization.py` | 按[设置首次打开验收](workspace-ui-sop.md#刚启动时打开设置)对照立即点、空闲后点、同进程重开。另测连续输入时界面线程等待、选区和焦点，核对没有改写偏好或拖慢首屏 |
| [聊天、附件、长回复、导出](workspace-ui-sop.md#对话交付与连续指针操作) | `MainPage`、`ConversationSessionStore`、`ChatAttachments`、`ChatOutputReview.cs`。`task_recovery.py`、`edit_regeneration.py`、`chat_stream_reading.py`、`export_roundtrip.py`、`chat_message_copy.py`。未发稿、素材回取和同名搜索另按[组外专项](#保稿和成片的组外专项)选测。选段引用、旧记录差异和改稿约定见[用法与自动处理回归入口](chat-edit-and-reuse.md#回归入口) | 发带附件的问题，试部分文件失效、失败恢复、编辑重生成、停止和重开。读到中段时不被拖走。导出后从磁盘读回，核对重复提问和最新回复的边界 |
| 设置、语言、历史、导航、快捷模块 | `WorkspaceHistoryPolicy`、`WorkspaceLayoutMetrics`。`customization.py`、`conversation_history_management.py`、`settings_layout.py`、`chat_turn_navigation.py` | 用同名不同内容的记录按 Id 恢复，宽窄窗切换、置顶、排序、隐藏后重开。语言往返不改提示词和自定义文案。拖动手感另用独立测试环境验证 |
| [本地生图](workspace-ui-sop.md#本地生图) | `MainPage.Images`、`ImageSessionStore`、`ImageGenerationReply`、`ImageGenerationClient`，组外专项 `image_generation.py`、`image_studio.py`、`image_continuous.py`，实图接入用 `image_continuous_real.py` | 私有窗口先验中文、取消后进程释放、原图与任务归属、错误回执、切页和重开。新建、删除、展开编辑退出和任务跳回从生图内操作，导航或任务中心变化加验相应选测。接入真实脚本或权重时另验受控出图与原图打开 |
| 主题、图标、标题栏 | `AppearanceCatalog`、`AppearanceTheme`、`UiStyleNames`。`icons.py`、`theme_sweep.py`、`theme_caption.py`、`text_selection_theme.py`、`toggle_theme.py`、`close_prompt.py`。侧栏变动加验[新建、工作区和历史同帧对齐](workspace-ui-sop.md#侧栏对齐) | 按[主题画风与换款 SOP](workspace-ui-sop.md#内置主题的画风与换款-sop)核对预览、四个首页的主按钮与导航、汉化日志换行按钮、头像、旧搭配和独立图标。切换前后及中途比较同帧原生按钮与邻区，另验启动、失焦和遮罩。只报告实际采到的帧 |
| 模型导入、启动、复用与释放 | `ModelProfileConfiguration`、`QwenServiceManager`、`ModelRestartTransaction`。`first_question.py`、`operations.py`、`model_start_feedback.py` | 取消导入仍有草稿，重试能发出首问。核对档案、进程、端口、共享与独立模型、启动失败和关闭范围。真实推理改动另用本地 GGUF 验证回复 |
| 长期记忆、日志、MCP | `MemosStdioClient`、`MemoryWriteQueue`、[生命周期检查](../../scripts/lifecycle-acceptance.mjs) | 在隔离配置分别验证开关、召回失败仍可聊、成功后写入、关闭时待写项和日志边界。模型本来停着时，健康查询应维持原状。真实读写使用测试库 |
| 视频档案、排队、生成、预览 | `VideoGenerationPanel`、`ComfyUiServiceManager`、`VideoJobQueue`、`MiniMaxH3VideoClient`。`video_first_setup.py`、`video_relocation.py`、`video_versions.py`、`video_real_e2e.py`、`video_versions_real.py` | 首配取消保留提示词，切页不丢任务，取消不误伤其他任务。改生成链路时核实真实工作流、首帧、进度、播放和成片解码。[成片版本与草稿](workspace-ui-sop.md#视频输入生成与成片交付)分别验收。移动成片后先选损坏文件，再从原会话找回正常片。换同名记录后，先查未缩放的编辑页，再查短窗与窄窗的版本切换、看片返回和未发草稿。选测保留两次实际换版和还原前后的预览高度。[视频排障](video-generation-checkpoint-and-oom-20260812.md) |
| 视频分镜、重连、回看与后期 | [操作和证据](workspace-ui-sop.md#视频分镜恢复和后期)。`video_runtime_reconnect.py`、`video_recovery_edges.py`、`video_story_probe.py`、`video_story_real.py`、`video_review_ui.py`、`video_studio.py`、`video_texture_review.py`、`video_voice_change.py` | 只改提交后等待编号的取消反馈时，选 `video_recovery_edges.py --cases cancel-post`。同名任务恢复期间再退出，原编号、排队顺序、草稿和最终文件归属不变。整片核对每镜真实画面、字幕、配音和时长。单镜重拍保留其他镜头。复用旧缓存时验证持续闪动的定位，只换音色时核对同稿、字幕和声音层。 |
| 可选中文语音 | 独立包旁的 `video-tools/mandarin`。使用视频环境的 Python 执行 [语音包验证](../tests/WorkspaceWindowProbe/video_mandarin.py)，传 `--engine` 语音目录和未使用的 `--out` 目录。 | 离线校验清单、模型和运行文件，逐句合成。缺少语音包时新任务可使用系统语音，已指定的自然音色失败时明确提示。测试损坏、空稿、英文和超长输入，检查退回系统语音与原稿可用。项目随附的分句 H3 录音独立保留，按原文选取，使用前核验每句 WAV 摘要。用 `video_recording_guard.py` 和随片十二版样例复验重开、有效录音另存及错误录音的句序和恢复提示。 |
| 视频工作流、模板与自动画质 | `VideoGenerationPanel.Workflows`、`VideoGenerationPanel.Graph`、`VideoWorkflowImport`、`VideoQuality`。[窗口和纸船复测](workspace-ui-sop.md#视频工作流与自动画质) | `video_workflows.py` 先看旧连线再打开不同草稿，比较实际节点及读回值，验证缺项不改草稿。`video_workflow_real.py --roundtrip` 检查真实成片，`video_water_compare.py` 对照水面异常和船身触边 |
| [游戏、文本与图片汉化](workspace-ui-sop.md#游戏与图片汉化交付) | `HanhuaPanel`、`HanhuaProcessHost`、`HanhuaJobStore`、[汉化工具](../../hanhua/tools/)。`hanhua_queue.py`、`hanhua_submission.py`、`glossary_customization.py`、`image_single_file_export.py`、`image_real_e2e.py`、`hanhua_vision_probe.py` | 对照已提交的目录、引擎和词表，试改草稿、更新、出队、取消、续翻与重开。游戏核对说话人和分支边界，同一句进到对应事件看译文。漫画从原图抽字，逐框查重复句和前后对白，原件与邻图不变。按[格式与样例记录](game-release-validation-20261212.md)区分识别、写回、可启动和实际显示。改复核时从[图片和正文复核入口](../../hanhua/README.md#本地翻译后的复核)重放缺坐标、旧译切换取消、跨页勾选及撤回。用 [test_image_regions](../../hanhua/tools/test_image_regions.py) 和 [test_review_quality](../../hanhua/tools/test_review_quality.py) 再查同名成品、框内选中态、控制码换序、本机词表和缓存。专名要在“是”这类不带术语的选项里另验，检查紧邻的提问、实际分支、填入动作的译名、列表和成品。中性回答和未选事件应保留。测试目录只放测试模块，分别核对打包与日常工具的实际导入位置，检查中文词典与源码一致 |
| 安装器、后端、依赖、打包资源 | [安装定义](../installer/LocalAI.iss)、[资源清单](../tools/stage-release-content.ps1)、[许可整理](../tools/stage-third-party-notices.ps1)、[安装工作流](../../.github/workflows/windows-installer.yml) | 核对固定依赖和校验值、许可、首次安装、原位升级、目录搬迁和重复安装。专项安装或卸载演练放在可丢弃的系统或 CI，不在日常用户环境演练 |

改动模型、视频、汉化或记忆结果时，模拟服务只证明流程。真实数据、外发和模型启停以当次授权为准，缺少条件时列出未验部分。模型启停逻辑还需核实健康检查后进程退出、正常复用及重试。

### 四个工作区的连接和续做

在隔离的自包含候选上，用 [WorkspaceWindowProbe](../tests/WorkspaceWindowProbe/run.py) 的已编译探针，每项单独传 `--exe <隔离候选>` 和 `--out <新目录>`。使用该目录下同版脚本。以下检查使用合成数据，无需真实服务和密钥。

- `workspace_continue.py` 核对同名原稿、独立续做、重新打开与新建。生图原画与选择另用 `image_polish.py` 核对。
- `workspace_api_menu.py --language all` 核对三个模块的中英文、窄窗、零条最近记录、首次打开、同名服务、同服务多模型、取消和确认删除、切回本机。查看实窗的标题、输入框、按钮、提示和长名称。对话用下节的原检查。
- `workspace_api_flow.py --case all` 核对取消时无生成、图片二次编辑的实际文件、视频中断重开查原编号、已有成片沿用与换回草稿、接拍首帧和缺编号时禁止重交。核对云端档位在预览与请求中一致，未收到编号时前后提示一致，切回本机后原画幅和步数恢复。汉化检查原件及副本字节，安装包另查使用内置脚本时自选目录仍保留。生成请求与获取目录、查询、下载分开计数。只检查回环收件无法证明外部账户权限、实际费用或生成质量。
- 上项包含 `--case video-frames`。修改图片转换或种子时可以单独运行。核对收件端解出的 RGB JPEG、藏有红色的全透明区是否为白色、半透明蓝色、旋转方向、原件摘要与元数据。固定 31415 和切回随机后提交的 -1 分开核实，查看两份确认框和参数页，另用 `settings_layout.py` 核对全局设置。
- 用 `python -B -m unittest test_workspace_api` 在 `hanhua/tools` 核对旧 JSON、密钥回显、失败重试和一局游戏内的重复文本。入口回归直接运行仓库里的测试文件，核对实际导入的工具路径。批处理检查还需要 `hanhua` 下配套的原始 BAT，不能从安装目录推断缺失。
- 做 .112 → .113 的对话迁移时，给 `chat_api_catalog.py` 传 `--candidate-version 1.0.14.113 --baseline-exe <隔离的 .112>`。核对两侧核心和界面程序集，旧版一次、新版三次均正常退出。另用 `chat_api_quick.py --candidate-version 1.0.14.113` 核对快捷切换与写入失败。早期专用版本组合仍按下节执行。
- 在 .113 检查服务目录、延迟返回和窄窗时，给 `chat_api_discovery.py`、`chat_api_discovery_race.py`、`chat_api_layout.py` 分别传 `--candidate-version 1.0.14.113`。布局先跑普通模式，再单验 `--discovery-only`。开窗前独占两个模拟服务端口，核对与本机模型端口不重合。任何意外连接都阻止通过。先看 `ports` 与 `unexpected`，区分健康检查、模型目录和聊天提交。只收到连接、没有方法记录时，不能推断已提交，也不能放行。不要在回执中写入地址中的参数、密钥或正文。

### 对话 API 的服务和模型

[配置与兼容范围](chat-api.md)按服务和模型区分。修改此路径时，先在 `tests/WorkspaceWindowProbe` 用 `python -B -m unittest test_chat_api_catalog` 核错投、重复请求、鉴权、历史和收件计数，再从 `local-chat` 运行 `dotnet run --project ./tests/QwenLocalChat.Tests/QwenLocalChat.Tests.csproj -c Release -- api-` 核实际协议、流式终止及旧结构。以连字符结尾的筛选词按前缀选组，其他名称精确匹配。另用 `workspace-api-` 选工作区连接和媒体收件。核对预期名称、实际 PASS 和退出码，零项不能算通过。旧版若没有前缀筛选，用完整用例名逐项核对。用 `api-history-local-revisions-stay-private` 核手改、部分撤销、完整撤销与排队快照。改动历史边界时，另用隔离窗口切回本机改旧答，保存重开后选回原连接，核监听端只收到新提问，后续正常问答仍可连续。窗口组未覆盖的部分按改动另验。以下脚本只接收隔离候选和全新的证据目录，使用同一账户、本机回环与合成密钥。给每项传 `--exe` 和 `--out`。不要传日用安装路径或真实密钥。

- 核用量时用 `api-usage-trailer-`、`api-usage-late-` 与 `api-usage-meter-`。同样的回答先报小数值，继续生成后分别补齐、只补费用、只补输出或不再回报。对照固定长度和持续连接，区分回答完成、累计数字更新和连接关闭。单看正文正确、两次碰巧回报相同的数字或界面与账本一致，都不能证明收到最后一笔。以接收端发送的原始顺序核对正文、逐次记录、合计、重开与实际提交次数。另验回答结束后只收到半帧、请求时限先到、服务明确报错、用户取消和回执写入失败。
- Chat 流式答复已经出现，结尾却报格式错误或用量不对时，先用 `api-usage-trailer-`。按[OpenAI](https://developers.openai.com/api/reference/resources/chat/subresources/completions/streaming-events/)的空选择列表和[OpenRouter](https://www.openrouter.ai/docs/api_reference/streaming)的空增量、重复结束原因分别回放。一条回答只记一次，最后的词元数与费用分别覆盖中途值。把用量或正文改成另一个答复编号，确认不会串入。对照省略编号、编号类型错误、长度上限、空工具列表、结束后夹带文字和只回报费用。重复尾条用不同数字，确认保留首条已接收的值且未重发请求。试发另用 `api-test-model-streaming-smaller-limit`。
- 用 `api-limit-history-`、`api-429-write-boundary`、`workspace-api-media-wire` 和汉化的 `test_workspace_api` 核对拒绝。先依次返回过快带等待、余额、项目、无明确原因四种 429，再正常成功。关窗换语言重开，在用量记录中核原因和原等待时刻，核原接收端只见 5 次。汉化同批再加一次 401，应有 1 次收到并保存、5 次拒绝，只有 4 次归到 429。核对临时会话、取消、写入失败、旧账和查单。服务原文、原始响应头不得随分类保存。按[服务方说明](https://developers.openai.com/api/docs/guides/error-codes)和 [Retry-After](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Retry-After) 区分等待建议与可重发条件。
- `chat_api.py` 单验本机、单连接、换址留空、重开和清除。它的旧版无入口对照限定 .105。
- 1.0.14.107 到 1.0.14.108 的成套升级用 `chat_api_catalog.py`，另传 `--baseline-exe` 指向已核 .107 的隔离副本。从旧版生成加密连接，检查同名模型、切换、排队、撤队、删除后拒发及实收。
- 1.0.14.108 到 1.0.14.109 时，给 `chat_api_catalog.py`、`chat_api_quick.py` 和 `chat_api_layout.py` 加 `--candidate-version 1.0.14.109`，其中 catalog 的 `--baseline-exe` 指向 .108 的隔离副本。保留前一对版本的默认参数。
- 在 .110 的隔离候选用 `chat_api_page_race.py --exe <候选> --out <新目录>` 让服务 A 的第二页分别遇到地址变化、密钥变化与切换到 B。核 7 次回环 GET、零次 POST、无自动重查和无混入旧目录，记录取消后是断连还是送达。
- 从 .109 升到 .110，给 catalog、quick、layout、discovery 和 discovery_race 分别传 `--candidate-version 1.0.14.110`，catalog 配套 .109 的隔离副本。用 `chat_api_continuity.py` 另传 `--baseline-exe <隔离的 .109>` 核临时地址、密钥、参数、未完成的目录、放弃后添加模型和重开。以同一路径的两页请求数为准。旧例仅用 `--reference-109 --exe <隔离的 .109> --out <新目录>` 记录，不能作为新版通过依据。
- 从 .110 升到 .111，给 catalog、quick、layout、discovery、discovery_race、page_race 和 continuity 分别传 `--candidate-version 1.0.14.111`。catalog 和 continuity 的 `--baseline-exe` 指向已核 .110 的隔离副本。`chat_api_continuity.py --reference-110 --case catalog` 仅记录旧例。候选跑完整 continuity，核同一服务切换已存模型时保留列表和筛选，撤销旧选择和试发确认，换服务后清空。按分组核实收，共 12 次 GET、零次 POST。布局两组分别核重复 ID、修改 ID 的双语提示及还原，不截取未保存表单。补跑 `python -B -m unittest test_chat_api_continuity`。
- 连接检查或目录变更时，在探针目录补跑 `python -B -m unittest test_chat_api_discovery test_chat_api_discovery_race test_chat_api_layout`，核目录与试发收件判据、迟到和取消反例。再用 `chat_api_discovery.py` 检查分页、选择、取消、手填、确认、保存、重开与正常聊天。用 `chat_api_discovery_race.py` 分别挂起同一旧服务的三次收件，核停止、换钥匙、切到同名服务后的结果，确认撤销后零试发。服务端成功写回和客户端中止分开记录。另为 .109 至 .111 的 `chat_api_layout.py` 加 `--discovery-only` 单验双语窄窗、计费文字和取消，另跑原布局。按回执核已保存配置及请求归属，模拟服务通过不代表真实账号可访问。
- 视频历史菜单异常另用 `menu_keyboard.py` 用 `--open invoke --focus natural` 复核原位展开，再用 `--open invoke --focus set` 和 `--open space --focus set` 作同焦点对照。复查 144 DPI 例时三组均加 `--require-dpi 144`，核每步主窗 DPI 和 XAML 缩放，核第四次关闭、第五次展开与写盘。逐步对比按钮、输入窗口、弹层数量、待选 ID、保存值和异常栈。额外观察会改变时间间隔，原入口仍用 `window-layout.landing`。
- `chat_api_quick.py` 覆盖快捷切换和会话文件暂时不能替换，`chat_api_layout.py` 覆盖窄窗、大字、语言、主题和未保存的独立设置。核临时目录回收、实际接收次数、窗口退出和回执。版本变化时按实际升级起点、候选及新增风险重新核对版本断言，保留原版对照和证据。

### 提问重号与改稿恢复

同一会话中两条不同的用户提问共用编号，且有按该编号保存的提问修改或重试稿时，先把原文件逐字节保存在同目录的 `sessions.json.ambiguous-*`，再隔离归属不清的稿件。按用户数据保护这份原件，里面可能含有全文与附件。备份无法确认时须保护原件。不同会话同号、同一次问答共号、未编号的旧记录维持原有处理。

先跑 `history-ids-chat`。从 .109 到 .110 再用私有根的 `chat_ambiguous_draft.py --exe <候选> --out <新目录>` 核对首次提示、原始备份、正常会话保存及重开。旧版另传 `--reference-109` 只作对照。另用 `recall_drafts.py` 核正常改稿。不能把构造出来的重号样本当成用户现有历史已损坏的证据。

### PDF 表格和新材料被误认成旧对话

PDF 表格用 `chat-attachments-pdf-preserves-column-boundaries` 验表头、列界、单位及带页眉的双栏阅读顺序，交换数值须报错。实答用 Nufern 双型号原件（PLMA-GDF-20/130 的纤芯公差 ±2.0 µm、双折射 2 × 10⁻⁴，LMA-GDF-20/130-M 为 ±1.5 µm、N/A），从窗口、保存与复制逐行核对完整型号、包层、纤芯直径与公差、双折射。允许排版不同，字段归属必须正确。

新材料误引用历史时用 `chat-everyday-control` 对照有无相似旧稿、点名来源、缺来源与引文排序。分别核对实际请求、材料顺序、草稿与答复。见[原例与实窗记录](../../../../artifacts/local-ai-pdf-reference-20261218/更新记录.md#实测与取舍)。

### 角色记忆与贴图质检

[角色记忆](../../hanhua/README.md#统一角色译名)用 [test_character_memory](../../hanhua/tools/test_character_memory.py) 验跨事件、跨页、同句多人、无署名、重名、跨作品和手改保护。删除、重开、撤回、重译后核对实机与成图。

用 [test_texture_quality](../../hanhua/tools/test_texture_quality.py) 和 [test_rm_ui_session](../../hanhua/tools/test_rm_ui_session.py) 对照普通与本机回读。分开验找框、认字，覆盖无字图、缺字、残留假名、框外污点、同形词。分别统计首选、备选、质检优先及阻止采用，复核待核提示、报告跳转、停止、重查、撤回和两处打包模块。比较模型按页和框号区分预选框、其余框、不可评框，分别报改善与退步。盲评、改稿、嵌字分开判断。

### 汉化脚本与旧入口

以 [hanhua/tools](../../hanhua/tools/) 为唯一产品源码，由 [打包清单](../tools/stage-release-content.ps1)带入安装包。改脚本、资源路径、设置或旧入口时，先从实际调用方核对脚本来源和写入位置。新任务、旧任务重开、补跑、从创作回填、外部批处理和已经生成的启动器要按受影响的入口分别检查。更新后不向用户目录复制另一套产品代码。

1. 用 [核心入口用例](../tests/QwenLocalChat.Tests/HanhuaToolChoiceTests.cs) 和 [设置检查](../tests/QwenLocalChat.Tests/LocalSetupTests.cs) 对照随应用、自备目录和 API 连接。原目录只放用户资料或故意放会报错的同名脚本。缺件要能分辨，已有自选目录、Python、工作目录、词表、历史和明确的覆盖值均须保留。
2. 用候选程序和临时中文路径走[切换与旧稿实窗](workspace-ui-sop.md#游戏与图片汉化交付)。同一份旧稿从识别或读取到修改、补跑、重开、撤回，核对原件、邻项与输出。图片把自配、缺配、词典及模型分别与随包默认作对照，既看主命令也看实际子进程。游戏按格式核预检、写回与原启动器。Unity 用实际发行压缩包检查离线安装、插件入口、架构、补丁和恢复，保留缺件、错包、游戏自带文件及用户改动对照。Unreal 验随包工具、可选解码库及缓存。区分路径、模型实跑、可玩与实际译文成图。
3. 接入旧目录前，按[原入口与回退](../../hanhua/README.md#原入口与回退)在隔离副本验证旧脚本、当前包、换版、缺包及恢复。以旧入口实际收到的参数和写出位置为准。兼容检查见[转发用例](../../hanhua/tools/test_link_local_ai_tools.py)，覆盖导入后调用、自选识字环境和翻译到复核之间缺件。嵌字批处理拖入含译表的工作目录，填字另验直接拖入译表。原件或入口变化先留存并核差异。安装前完成同包功能和恢复验证，安装后只读核对安装清单、原工作区、旧入口与恢复材料。保留配置、词典、第三方组件、模型、存档、作品和手改。常规升级不重复改写入口。

### 游戏汉化的多行对白

Sakura 用换行分隔译文。在两条单行对白间插入带控制码的多行对白，查整句条件与效果、说话人、位置、耗时和重试后缩进、变量、换行。缺行、空回复、断网和结构化模型分别作对照，格式错误不走断网等待。

### 汉化 API 中断和手改

从 [游戏与图片汉化交付](workspace-ui-sop.md#游戏与图片汉化交付) 跑真实窗口。另在 `hanhua/tools` 用项目 Python 运行 `-B -X utf8 -m unittest test_rm_attempt_crash test_rm_concurrent_write test_rm_source_identity test_api_saved_resolution test_api_reconcile`。用合成游戏和本机接收端对照每批实际收到的原文、任务号、回执、位置和译表。已收到、自动写入和人工核对分开计数。

1. 第六批记账前后分别中断，区分未预留、已预留无结果、明确拒绝、收到未存和已保存。第七批收到后锁表，核只取回第 121 至 140 条。恢复后只发剩余内容。第八批落盘再中断，首次打开的核对页必须能验证原决定，取消不写入，再续做不重发。
2. 首次合并、请求等待和保存前分别改译表或只改锁定。检查原件、手改、同句的不同说话人、位置和账本。用已有无损旧副本、同名原件、损坏译表和另一任务对照。旧记录不能确认归属时，保留文件并停止自动处理。
3. 第七批中断且同句分属两人时，分别核对这两处。其余符合条件的空位先填多条，试移除、取消和合并核对。中途一次写入失败，先看已存项、未确认草稿和请求数，重新核对后再由用户确认。重开查原件、译表、位置和账本。旧后端缺少逐项资格时仍走单条。

### RPG Maker 的名称和效果

空译表和玩家自定义旧表分别复跑。按类别、名称、说明和位置核对同名异义、同系列等级、单体与全体、HP 与 MP、概率降低与免疫。查英文残留、手改保护、词表与全局或单处改译。在实机菜单、对话、选项和帮助中记录超宽、超行及控制码未量项，另比对既有复核决定、未确认贴图和原版文件。

## 构建和验证候选版

命令按本轮范围选用，按顺序在同一 PowerShell 会话执行。示例中的 `$python` 和 `$iscc` 使用本机现有路径，其他电脑替换成已验证的路径。用 [global.json](../../global.json) 选 .NET 10 SDK。WinUI 构建需 Windows SDK 10.0.26100，生成安装包还需 Inno Setup 6.7 或更高的 6.x。全新检出先按[部署指南](../../docs/deploy-local-ai.md)准备配置，不要为跑测试覆盖现有用户档案。

### 1. 本地基础检查

涉及聊天回复生成、正文显示、复制或保存逻辑时，先跑[交付回归](../tests/WorkspaceWindowProbe/test_delivery_evidence.py)。它复用旧记录，检查真实错例能否被拦、修正结果与相邻正常例能否通过。只证明判据对这些样本有效。用本轮窗口、保存和复制得到的固定十题原文，另跑 `& $python -B .\tests\WorkspaceWindowProbe\delivery_evidence.py --replies .\replies.json`，把文件名换成本轮回执路径。[输入格式与范围](../tests/WorkspaceWindowProbe/fixtures/delivery/README.md)列出所需字段。其余项目仍按上表测本轮产品。

全新检出或隔离源码快照先在其仓库根按 CI 运行 `scripts/bootstrap-local-ai.ps1`，不加模型下载开关。若维护快照不包含该脚本，取同一提交的文件并核对摘要。工作区发现会查找同级 `llama` 目录与运行配置。核心测试按下方 `dotnet run` 执行，有些测试会按当前程序路径启动自身。用 `dotnet DLL` 直接运行会把这些辅助请求交给 dotnet 主程序，导致进程用例失败。区分先决条件和产品缺陷，再查原失败用例。

以下环境变量仅影响当前会话。普通源码更新按 [Windows CI](../../.github/workflows/windows-ci.yml) 检查核心、界面约定与编译。`QwenLocalChat.Tests` 是可执行测试项目，核对输出确有预期的 `PASS` 行和退出码。

```powershell
$ErrorActionPreference = 'Stop'
$env:DOTNET_ROOT = 'D:\codex\scratch\local-ai-dotnet10'
$otherPaths = @($env:Path -split ';' | Where-Object { $_.TrimEnd('\') -ne $env:DOTNET_ROOT })
$env:Path = (@($env:DOTNET_ROOT) + $otherPaths) -join ';'
$python = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
$iscc = 'D:\codex\scratch\local-ai-installer-tools\Inno Setup 6\ISCC.exe'
dotnet --version
if ($LASTEXITCODE) { throw 'SDK check failed' }
& $python -B -c "import win32service, win32process, win32gui, PIL; print(PIL.__version__)"
if ($LASTEXITCODE) { throw 'Python probe dependencies unavailable' }
```

上面的交付回归只在涉及回复交付时执行。以下各项按交付范围选取。候选入口已检查语言资源，安装包构建已运行界面基线，同版同条件有合格记录时不再单跑。只做源码验证、尚未经过这些入口时按需单验。CI 保持原流程。

```powershell
# 仅涉及聊天回复交付时
& $python -B .\tests\WorkspaceWindowProbe\test_delivery_evidence.py
if ($LASTEXITCODE) { throw 'Delivery evidence regression failed' }

# 按实际影响选取，已有同条件合格记录的独立命令可略过
& $python -B .\tests\WorkspaceWindowProbe\test_interface_resources.py
if ($LASTEXITCODE) { throw 'WinUI language resource coverage failed' }
dotnet run --project .\tests\QwenLocalChat.Tests\QwenLocalChat.Tests.csproj -c Release
if ($LASTEXITCODE) { throw 'Core checks failed' }
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\verify-winui-ui-baseline.ps1
if ($LASTEXITCODE) { throw 'UI baseline failed' }
dotnet build .\src\QwenLocalChat.WinUI\QwenLocalChat.WinUI.csproj -c Debug -p:Platform=x64 -p:GenerateAppxPackageOnBuild=false
if ($LASTEXITCODE) { throw 'WinUI build failed' }
```
**聊天按症状选。** 普通提问和追问先看[普通聊天](product-direction.md#普通聊天怎么验)，从 [chat_general](../tests/WorkspaceWindowProbe/chat_general.py)、[chat_everyday](../tests/WorkspaceWindowProbe/chat_everyday.py)、[chat_automatic](../tests/WorkspaceWindowProbe/chat_automatic.py) 里选对应的 `chat_automatic.用例名`。同名用例只验一次。比对实际请求、次数、首字和完成时间、保存内容及另一份草稿。模拟服务与模型实答分列。

| 现象 | 判定与入口 |
|---|---|
| 误认来源、多问或误改 | 明确来源直发，仅对重名处提问。编辑核对引用、另稿、重开和撤销。联动复选框选 `local_links`，用 `capture-element` 查实际勾选像素，另验设置页。弹窗可用 `capture-dialog` 补查当前 XAML，空白、旧帧不能作证 |
| 长聊遗忘、更正失效 | `chat-general-recall`、`general_recall` 验单轮长答占满预算，区分开头、更正和最近整轮。用 `general_apply_correction`、`general_carry_choice`、`general_switch`、`general_decision_format` 验实际执行、反复改口、取消、换题、引语与旧条件。核心用 `chat-general-apply-correction`、`chat-general-carry-chain`、`chat-general-carry-reversal`、`chat-general-carry-boundaries` 和 `chat-general-natural-switch`。核对原角色、系统前缀、附件、引用、轮数与超限边界，临时说明不落盘 |
| 多答、多等或推理档位 | [原题](../../../../artifacts/local-ai-close-20261216/实施与验收.md)及[长材料复测](../../../../artifacts/local-ai-latency-upgrade-20261218/更新记录.md)验窗口、复制和保存原文能直接使用。合规只发一次，核对单位、多值、引述和改问。用 [思考策略](../tests/QwenLocalChat.Tests/ChatThinkingPolicyTests.cs)、`general_effort` 和 [输出约束](../tests/QwenLocalChat.Tests/ChatOutputContractTests.cs) 比对档位、实际推理、计数与答案，越界最多补写一次，失败保留首稿 |
| 长聊慢或首次内存高 | `chat-general-count-text`、`chat-general-fit-large`、`general_long` 比较长历史、长答、追问、切回的计数次数、保留轮次、服务新增词元、等待和资源峰值。核对同模板实际计数及旧服务回退。首次匹配单独新进程运行核心 `chat-general-fit-patterns`，对照长重复前缀和有效更正，区分初始化和持续分配。仅用隔离档案对照历史缓存 |
| 历史空白、导出异常 | 请求期间只观察界面与服务事件，完成后读隔离记录，按[保存干扰对照](../../../../artifacts/local-ai-latency-upgrade-20261218/observer_check.py)留替换异常、正文与滚动位置。取消再另存时等建议名出现，完整路径连续两次读回后提交，查提示、正文、实际路径和窗口关闭。用 [export_conversation](../tests/WorkspaceWindowProbe/export_roundtrip.py) 验导出文件唯一选中与私有窗口关闭 |

Debug 编译只检验构建。用原生窗口验收时，优先使用本轮发布目录。若临时使用 Release 自包含构建，先核对输出中的 `resources.pri`、`Assets\AppIcon.ico`、`Assets\AppIconMark.png` 和运行依赖均来自同一版。每次重编 XAML 都要同步本次生成的 PRI 和 XBF。若保留了 `QwenLocalChat.WinUI.pri`，探针会在启动前逐字节核对它与 `resources.pri`。初始化时先报 Connect 类型转换失败、再报控件为空，先核对这两份资源和程序集。缺资产时补同版产物，再走原入口。不要把缺少打包步骤的目录当作安装候选。

使用独立源码副本跑完整核心测试时，在副本根保留 `llama` 目录标记（可为空）和原始工作流 `runtime/workflows/minimax-h3-api.json`。仅在空白隔离目录里，把 `runtime` 下的 `model-service`、`model-profiles`、`video-model-profiles` 三份 `.example.json` 各复制为对应的 `.json`。不要复制或覆盖日常配置。按上面的 `dotnet run --project` 启动，部分用例会以当前可执行文件重新启动测试助手，直接用 `dotnet` 加 DLL 路径会改变子进程入口。

涉及 MemOS 的 Node 实现时，在仓库根运行 `npm test`。需要验证工具生命周期时，先读[脚本](../../scripts/lifecycle-acceptance.mjs)和 [package.json](../../package.json)。`npm run accept:lifecycle:read-only` 需要模型起初已停止。`recall` 和 `remember` 会触发真实调用，后者使用隔离库。不能为通过用例擅自中断日常服务。

跨会话问题先区分当前会话上下文与 MemOS。用[同连接读写](../../scripts/pending-chat-memory.test.mjs)验写入失败、超时和可检索时机。候选私有根按日常设置与真实模型复测立即新建追问，记录两个 Id、间隔、首答前后是否已入库。换题材和未知对象作对照，已提前入库的只能证明正常召回。

更正用 [lifecycle:correction](../../docs/deploy-local-ai.md#8-可选功能)、[原话选择](../../scripts/chat-user-evidence.test.mjs)和[聊天记忆](../../scripts/chat-memory-context.test.mjs) 验连续更正、临时例外、撤销、相关度与时间相反、后台写入时改口及重开。分别查召回、实际 context、完整首答和主答是否可直接用，区分客户端引用和模型生成。

客户端身份、工作区或记忆路径变更用 [`npm run accept:memory:isolation`](../../scripts/memory-isolation.mjs)。从候选的 AppPaths、SettingsStore、MemosStdioClient 读生效配置，对照 Codex 的 memos_health、数据库文件实际身份、跨库标记和模型收到的内容。

### 2. 生成普通安装包

在已核对的构建目录操作。显式给出本轮版本，避免沿用脚本默认值。脚本会重建同版本暂存目录，重试前把有价值的旧候选和证据单独归档。`-SkipInstaller` 只生成程序目录，`-SkipPublish` 复用现有输出，均不能代替对最终输入的完整构建。

构建脚本按源码和测试项目已还原的依赖收集第三方说明。打包入口会先还原实窗探针的依赖，避免干净目录或复用探针时漏掉 SDK 说明。原位升级前比对旧清单里退出本版的文件，逐项确认安装器会处理或另有恢复安排。保留安装后的清单外文件检查。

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
if ($installed) {
    $before = Get-Content -LiteralPath (Join-Path $installed.InstallLocation 'release-manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $after = Get-Content -LiteralPath (Join-Path $stage 'release-manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $retired = @($before.Files.Path | Where-Object { $_ -notin $after.Files.Path })
    if ($retired.Count) { Write-Warning ("Review files left by an in-place upgrade: " + ($retired -join ', ')) }
}
```

如需离线复用后端，按[安装版构建说明](windows-installer.md#从源码生成安装包)指定 `-BackendDirectory`。检查打包脚本与[资源准备脚本](../tools/stage-release-content.ps1)是否包含本次新资源、翻译和许可证。核对本机路径、用户配置、密钥、模型权重、真实对话和测试素材没有混入。暂存区在 `local-chat\artifacts\release`，安装包在**仓库根**的 `artifacts\releases`。

在干净副本打包时，[许可整理脚本](../tools/stage-third-party-notices.ps1)会读取源码和测试项目中已经存在的 `project.assets.json`。比较上版和候选版的许可项目与版本。如有增减，先核实依赖是否变动，或两轮构建前还原的项目是否不同。若要沿用包含窗口探针的清单，先构建探针再打包。

汉化的测试脚本与产品模块分目录。使用隔离的 Python，按本轮已核对的完整路径加载测试文件。从一键、贴图、正文、图片与视觉复核入口实际导入产品模块，分别核对测试和产品的导入路径及内容摘要。一键脚本可能把自己的目录移到搜索路径首位，导致同名旧测试参与验收。从安装包和实际使用的旧入口各跑同组受影响测试。已接入转发时，两者均须命中同版随包代码，另在隔离副本验证旧入口重生成、应用不可用和恢复。使用自选的独立版时单独核实其代码和自定义差异。实测漫画要么从原图抽字，要么连同实际生成的坐标记录重放，先核对页数及定位框数，再验译文和嵌字回执。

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

**准备。** 每个候选在暂存区外新建一份 `$run`。旧版文字说明式 Scope 与已归档结果不能当成 READY 计划续跑。新计划单独留证。首次记录这一候选的 $run、Python 路径和实际临时目录（用 `& $python -B -c "import tempfile; print(tempfile.gettempdir())"` 读取）。同一候选的续测、汇总和安装静态复用沿用这套环境。隔离启动器若会重设 TMPDIR、TEMP 或 TMP，先固定到该候选的同一个私有临时目录。每次调用自动新建独立的 installed-… 子目录。协作者共用同一份记录。保留分项回执与日志，不挪动、覆盖或拼接旧目录。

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

**定版前。** 先看这版已有截图、交接结果和待出的专项。发现可能需要换包的疑点，先用已有实物或最小相关操作判清。相关专项在跑就等它出结果。确需换包就修好再开耗时选测。与疑点无关且换包仍可用的工作可继续。无此迹象不加检查。只有合包、重开或连续操作才能发现的问题，仍在最终同包验收。

先测原例、新例和正常对照。纯 UI 美化可在一次走查中核对改动点、另一种相关状态和应保留的相邻表现。优先沿用同构建已有的有效证据。只排查环境可用 `-PreflightOnly`，从 preflight.json 查 `Operations`（操作）、`Groups`（26 组）、`Sections`（子项）与 `Specialists`（专项）。每次运行都自动预检，无需固定多跑一次。未纳入的专项仍按下文和工作区 SOP 执行。

**本机专项。** 用 `-Group 组名.子项`，整组只传组名。也可按[工作区专项](workspace-ui-sop.md#正式安装包)单验。例为只核对设置布局与窗口变化。

```powershell
powershell.exe @checks -Group settings-layout.layout
if ($LASTEXITCODE) { throw 'Settings layout check failed' }
```

核对 `focused.json` 的 `FOCUSED_PASS`、`Executed` 和 `GroupReceipt` 或对应专项记录，另看实际效果。记录候选版本、清单摘要、已验范围和未验项。单项已足够时直接转[日常安装](#日常安装)，用 `-ShellOnly` 核对入口注册。独立单项不会自动建立可供 `-LocalUpdate` 引用的定版汇总。不要为取得汇总而重跑同一检查。

##### 组内按风险选测

日常先选改动的操作。`-Scoped` 可在 `Scope.Groups` 写操作名、整组或子项，按[调度表](../tests/installed_release_suite.py)展开、合并重叠，保留整组及独立专项。按用户操作从头验到结果和恢复。局部改动和定点复测才查下表的 `组名.子项`，`-Group` 仍指定一项。组内影响难分或需要同窗连做时验整组。跨组影响不明或顺序敏感按[连续验收](#按改动选择验收)执行。

- 快捷项保存选 `shortcut-save`，含首页、设置、旧库、空库、重排、失败重试和默认项。三种库都待验时合跑一次，各自核对。只重试空库用 `customization.starters_empty`。
- 共用回程选 `shared-return`，含四页四向切换，以及对话、视频、汉化的任务进出、中断与动效开关对照。生图提交、取消与恢复另验生图专项。单页或模型反馈按实际影响选。
- 视频历史读取受阻、退出或旧稿恢复选 `video-history`。跨工作区保存失败、重试和返回选 `draft-transfer`。两者均含同窗从临时读失败到转稿受阻、手动重试及重开的检查，合选只跑一次。保留 `product_transfer` 对普通成功路径的验收。用 `Baseline` 比对时，视频历史序列化、采集与退出保存，作品与目标联动保存，以及聊天、译稿、生图首帧、分镜转入视频的相关方法会补选对应操作。涉及首帧转入时另跑生图专项 `image_studio.py --section flow`，核对首帧路径、新稿编号和重开结果。旧聊天附件的归属恢复另补 `offline_preservation.legacy-history`。具体成员见调度表的 `SOURCE_OWNERS`，其他入口仍按实际影响选。
- 从同号的不同构建更新时，用日常已装文件清单定位起点，不能仅凭版本号沿用结果。下次从 1.0.14.105 更新，候选须含视频历史和转稿保护。合验 `video-history`、`draft-transfer` 和 `product_transfer`，核对占用解除后直接关窗仍保留原三稿、拒写不留错误链接、重试并重开后原三稿和新增稿都在。安装后逐项核对已验候选和实际安装文件。
- 排查少稿或选错成片时，先看[同号版本的草稿交接](2026-12-27-workspace-transfers.md#同号版本的草稿交接)。重号后另写一稿并恢复原库用下表两项保稿检查。正常同名异号、对话编号、空号、空格冲突、片内版本异常仍分别核对。每次只改一条编号，查打开、编辑旁稿、保存及重开后的正文、附件、原件路径和所选版本。同帧重复接拍和先重拍再接拍另按[工作区说明](workspace-ui-sop.md)核对换稿及来源，保稿组不能单独证明这些操作。
- 历史提问改稿选 `history-edit`，含再生成、文件版本、早先提问、引用变化和重开。窗口归属选 `window-ownership`，含重连整组、关闭确认和还原。

| 组名 | 按实际影响选择子项 |
| --- | --- |
| `customization` | 导航、历史和设置归属用 `navigation`，阅读重置用 `reading_scope`，聊天设置、视频预设和任务词表分别用 `chat_customization`、`media_customization`、`glossary_customization`。快捷编辑与冲突用 `editing`，旧库、空库合并和重排用 `starters_old`、`starters_empty`、`starters_reordered`，失败重试用 `shortcut_feedback`。工作区文案、题图、开关配色和语言重开分别用 `workspace_copy`、`artwork_picker`、`toggle_theme`、`interface_language`。直接编辑按快捷项、写作、翻译、首页、阅读、分镜选 `visual_shortcuts`、`visual_writing`、`visual_translation`、`visual_homes`、`visual_reading`、`visual_video`。例如改共用题图选择还要查工作区覆盖、隐藏再恢复和重新打开 |
| `window-layout` | `responsive` 验首启居中、快捷行和五档四页首页。`restore` 保留移动、正常退出、重开、22 号字、最大化重开、还原和窄窗操作整条链。`landing` 验四向导航、三档窗口、新建、切走返回、第一命中和反馈状态。`modules` 验模块改名、排序、侧栏、快捷键、重开和重置。`related` 对照当前 `docs/ui-change-ledger.json`，从实窗另找同类控件、弹层、独立状态。几何、命中、实际动作分别判读，详见[界面选测](workspace-ui-sop.md#组内选测与基础交互) |
| `hanhua_submission` | 草稿与已入队内容隔离用 `draft`，重新提交用 `update`，类型切换用 `kind`，恢复、撤销排队、运行中取消交接分别用 `restore`、`cancel`、`running_cancel`，反向切换引擎用 `reverse`。改队列共用提交或落盘时保留全组和对应 `hanhua_queue` |
| `chat_continuity` | 旧会话、停止重开与不同问题用 `legacy`、`cancel`、`different`，文件版本、早先提问编辑、排队关闭用 `files`、`earlier`、`queue`。同名会话在首段后切换、停止和续写用 `stream_stop`，记忆写入的迟到反馈用 `memory` |
| `chat_reference` | 引用入口用 `direct`、`edit_quote`、`title`、`rich`、`expanded`，关联变化、缺失、停止和重试用 `change`、`missing`、`stop`、`retry`。清空素材、只撤引用和改另一次同文提问分别用 `retry_clear`、`retry_remove_quote`、`retry_another`。改共用传递逻辑要查实际请求和旧草稿保留 |
| `chat_sources` | 按来源组合、冲突、更正与原文保留选择 `mixed`、`combined`、`conflict`、`correction`、`retained`。组合来源失败后重试用 `combined_retry`。改合并逻辑同时选正常组合和冲突例 |
| `settings-layout` | `layout` 保留八个分区、首屏、缩放、宽窄、还原、大字和数值框的完整窗口过程。预览滚动和分组用 `appearance`，选择取消、移除和附件反馈用 `feedback`，排序与重开用 `order`，原生选路径及保存重开用 `paths` |
| `workspace_reconnect` | 搬迁和原路径恢复用 `move`，重复启动、唤回和同库草稿用 `tasks`，不同库的窗口、启动顺序和草稿隔离用 `ownership` |
| `chat_progress`、`chat_revision`、`chat_manuscript`、`chat_automatic` | 使用原脚本 `--case` 的名称，如 `chat_progress.long_resume`、`chat_revision.selection`、`chat_manuscript.linked_edit`、`chat_automatic.general_recall`。选段跨格式和链接、撤销及再选用分别核对 `chat_revision.selection_context` 和 `chat_revision.selection_links`。已有图带回手稿、原文对照和附件重开用 `chat_manuscript.versions`。自动处理已含日常和普通聊天。共用上下文或全局编辑行为变更按调用方扩大 |
| `offline_preservation` | 视频会话重号选 `history-identity`，汉化重号后只填术语选 `history-glossary`。历史读取受阻只浏览选 `history-read`，恢复后选段转稿受阻再试选 `history-transfer`。已打开且手动设时长的选段转视频用 `selection`，译稿转视频用 `transfer`，译稿转聊天的目标、作品分别拒写用 `chat-target`、`chat-studio`。退出被拒和取消后重开用 `draft-exit`，旧稿编辑归属、两档素材上限、继承和自选参数用 `legacy-history`。手选引用、预设冲突、换回独立稿和档案关联分别选 `quotes`、`presets`、`reuse`、`profiles`。仅使用私有合成资料，实际旧版文件兼容仍按所涉格式另验 |
| `product_transfer` | 选段、同一回答内两处同文、整条、手动时长、当前稿分别选 `selection`、`repeated-selection`、`reply`、`manual-duration`、`current-draft`。从素材回到具体问题用 `source-row`。来源归属影响搜索再加 `product_search`，成片版本恢复另验 `video_versions`，快捷库整体或旧默认值另验 `product_starters` |
| `prototype_acceptance` | `home` 验首页命中、输入、取消、导入，`history` 验旧对话和摘录，`settings` 验外观开关，`large` 验英文大字与紧凑工作台。混合历史快切、首问等待、切会话、完成及中断回程用 `chat`，手动启动、复用和失败恢复用 `model`。视频工作台、进入与新建返回的开关对照用 `video`，选目录、预览、术语和返回用 `hanhua` |

<a id="保稿和成片的组外专项"></a>

**保稿和成片的组外专项。** 在 [WorkspaceWindowProbe](../tests/WorkspaceWindowProbe/) 中按改动单跑，窗口脚本传 `--exe <候选程序> --out <新目录>`。在私有数据副本操作，每次另存结果。这些入口不增加整套发布组数。

| 影响 | 专项与核对 |
| --- | --- |
| 模板下手改视频正文 | `video_blank_full_prompt.py` 核清空、仅留空白、切会话、重开、改四格、移除模板和未手改对照，不提交生成。旧例加 `--reference-109` 仅作对照。核心测试 `video-draft-roundtrip`、`video-reuse-same-take` 核组装及还原空稿。 |
| 聊天编辑、附件、返回未发稿 | `draft_return.py` 不加筛选验完整往返。单验编辑或仅增删附件可加 `--case edits` 或 `--case attachments`。锁住记录、切稿再解锁，核正文、附件、选区、自动补存和重开。 |
| 首页最近记录与生图续画 | 四页共用布局用 `window-layout.landing` 核在输入列右侧的新建按钮和直接命中。用 `prototype_acceptance.history` 核对话、生图、视频有稿时重新打开的内容、操作栏、可见状态、编号与重开。生图另验 `image_studio.py --section recent` 和 `--section recent-order`，核宽窄窗、置顶和手排、同名恢复、转入稿、全部历史与独立续画。涉及首页灵感再验 `image_continuous.py --scene inspiration`。见[工作区连续切换](workspace-ui-sop.md#工作区连续切换)。 |
| 素材来源和搜索 | `recall_sources.py` 验历史预览、缺失文件、首尾帧和选图结果归属。仅帧操作可加 `--frames-only`。`search_sources.py` 用 `--language zh-CN` 和 `--language en-US` 分别验刚输入即搜索、同文不同位置和过期命中。 |
| 汉化旧队列和快捷项 | `offline_preservation.py --case history-job-read` 单验旧库无队列、任务库被占用和恢复时的归属。它不在该脚本的默认检查内。快捷项另跑 `starter_editing.py`，核临时默认项、解锁后的同号旧项和未受影响的相邻操作。 |
| 圈选和画组 | `image_studio.py` 分别加 `--section local-mask`、`--section retained-canvas`、`--section board_export`。核失败留窗、重试、撤回、压缩包内的原图和重开后的两组独立草稿。纯像素用 `../test_image_polish_mask.py`。API 圈选还须核 `workspace-api-repair-pixel-boundaries`。同样的 37 × 23 在中央和角落各框一次，反选后应保护 851 个像素。用隔离服务回一张处处不同的图，分别核上传蒙版、保存的成品及重开后的保护区，另查自动选色、擦除重画和旧稿。转入视频另验 `flow` 和 `removed`。 |
| 成片时钟、字幕和混音 | `video_worker_timing.py` 不加参数查帧率与字幕时限。`video_worker_mix.py` 用内存样本查音量。真实无声编码用本地视频运行时的 Python 分别跑 `video_worker_timing.py --caption-overlay <同版测试程序> <新目录>` 和 `video_worker_timing.py --movie-cuts <同版测试程序> <新目录>`。前者核分数帧率每帧序号与 SRT，后者核拼接后转帧的画面、字幕与时间戳。 |

**共同风险。** 导航排列或命中范围变化合并 `modules`、`landing` 及受影响的实际操作。模型启动反馈用 `prototype_acceptance.model`，影响首问才加 `.chat`。共用异步反馈查 `memory` 与 `shortcut_feedback`。单验保存回复可用 `task_recovery.py --save-reply-only`。完整原稿按[两项完整检查](winui-ui-baseline.md#v3-原稿对照与放行)执行，同包同条件同范围只验一次。

整组按原顺序保留[关联检查](../tests/installed_release_suite.py)，设置整组同窗验外观与反馈，重连整组含两种窗口归属。核对 `FollowUpSha256`，失效重验所属组。沿用旧计划前按原回执核对已拆出的范围及失败项，不能用同名子项缩减覆盖。主题搭配与图标保留 `theme-icons` 同窗完整操作。

**定版记录。** 需要合并多项、支持续测或安装后复用时，先从更新记录填写 `$originalResult`、`$variantResult`、`$controlResult`（实测结果和证据位置）。同一证据可覆盖多项。执行者负责判读结果，候选换版或仍在改动时不要写 READY。先准备共同记录。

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

**定版选测。** 先按本节“定版前”判断候选是否需要更换。与完整候选二选一。`$selectedChecks` 如 `@('shortcut-save','settings-layout.order')`。写明改动、关联和排除依据。空值、重名、未知项、手写父子并列均拒绝。`-FirstChatModel` 须选 `first_question`。独立专项不计入 26 组。

沿用[上版维护快照](#核对维护快照)的路径和摘要。把原选名称直接交给调度器，勿预先按 `PROBES` 过滤操作名。源码对照只自动关联共用回程、快捷保存、历史编辑、窗口归属、记忆队列、视频历史和跨区转稿的指定文件或成员。旧计划无上版源码时只从已选项补关联。检查 `Linked by`（如有）、`Selected checks` 和其他实际调用方。

```powershell
$candidate.Baseline = [ordered]@{
    Archive = (Resolve-Path -LiteralPath $archive -ErrorAction Stop).Path
    Sha256 = $recordedHash
}
$candidate.Scope = [ordered]@{
    Groups = @($selectedChecks)
    Reason = $riskReason
    Related = $relatedChecks
}
$candidate | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $ready -Encoding UTF8
powershell.exe @checks -Scoped
if ($LASTEXITCODE) { throw 'Scoped candidate checks failed' }
```

##### 定版选测交付

从本轮 `candidate-progress.json` 的 `Completed.Run` 和 `File` 定位 `scoped.json`。核对退出码、`SCOPED_PASS`、候选路径、清单和 `Completed` 中汇总及 READY 的摘要。安装前把已核实的路径和摘要留在更新记录。使用本机升级工具时，`CandidateReceipt` 直接传这份原件，`ExpectedCandidateReceiptSha256` 传已留存的摘要。不要用临时重算值替换它，也不要复制旧任务的 `ready.py`、`verifyXX.py`、`staticXX.py` 或另写逐版选测表。

- **原计划**看 `Scope.Groups`、`Reason` 和 `Related`。兼容本机升级工具的顶层 `Groups` 保留原填写顺序，`FullSuite=false`。它们不用于统计执行数。
- **应验范围**看 `Selection.Planned`，与进度里的 `Planned` 一致。`Linked` 列出从源码或旧计划推断的额外关联。按 `Selection.Counts` 分列整组、子项和完整专项。例如只填 `shared-return`，实际为四个子项。子项选齐也不算整组。
- **证据**按展开项核对 `Executed` 和 `Reused`，以及 `GroupReceipts` 和 `ReceiptSha256`。重试顺序可变，合跑可共用一份回执，均按实际名称和内容逐项核实。原生 `--section` 子项须有 `SECTION_PASS` 和对应观察，其余核对 `PASS`、具体用例及构建。缺口看 `Unverified`、`UnverifiedSections`、`UnverifiedSpecialists`。另核对本轮组外操作、安装包、源码、回退包与数据，选测汇总不替代这些证据。

##### 完整候选与失败续测

**确需完整候选时**，用上面的共同记录，不加 Scope，执行以下命令。要求连续通过时在命令后加 `-Continuous`。选测记录与模式不符会停止，不会自动改跑另一种范围。

```powershell
$candidate | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $ready -Encoding UTF8
powershell.exe @checks
if ($LASTEXITCODE) { throw 'Staged release checks failed' }
```

**中断或失败后。** 先查失败回执、实际结果和现场，区分产品问题、验收误判和环境异常。用原失败材料确认正常例能过、真实错件仍被拦。沿用 `$run`、candidate.json 和 candidate-progress.json。可用 `-Group 组名` 或 `-Group 组名.子项` 先重试计划内的失败项，匹配时写回结果，失败会撤销旧成绩。之后按原模式重新汇总，选测用 `powershell.exe @checks -Scoped`，全组用 `powershell.exe @checks`。优先补中断组及依赖变动、缺证和未跑项。全部有效时不重复开窗。汇总失败保留分项，不拼接其他目录。

**发现漏项。** 在原 candidate.json 的 Scope 中保留已有组名，追加新项并更新依据，再用 `-Scoped`。也可将某组子项全部替换成该整组名，此时该组从头跑，其他有效项可复用。只改 Scope 不会让其他有效组失效，安装复用前必须按新范围汇总。同轮禁止删去失败项或缩小计划。影响扩至全组且仍允许分组时，可在原范围内补齐 26 组，仍按选测口径报告。若需要正式整套或连续结论，另建完整候选记录，保留原有专项和失败材料。

**判定哪些组失效。** 同一候选只改检查脚本时，按选中项目导入的本地模块计算摘要，包括多层引用、循环引用和共用函数。某个辅助模块被两组引用就重验两组。改全局调度、公共启动探针、候选路径、程序、Scope 以外的定版内容、公共配置、素材、模型或受检运行环境时，旧组整体失效。运行中输入变化会中止本次。新增动态加载、外部服务、数据或未被脚本记录的依赖时，维护者另查所有使用者，补入判据。范围不明按连续验收处理。自定义主脚本从 `customization.py` 的 `SECTIONS` 读取同名模块，内置导航除外。改一个独立子项只重验它及实际引用者。窗口关联检查还核对改动记录摘要。共用脚本里的用例共用文件摘要，改该文件会影响所有选中的使用者。

**连续要求不因续测而取消。** 按[范围](#按改动选择验收)需要连续验收时执行 `powershell.exe @checks -Continuous`，从第 1 组开始。保留必要的专项重复，例如分组都通过后连续操作才暴露复制按钮过早消失。决定换版时立即将本轮 candidate.json 的 Status 改为 RETIRED，或将它改名留档。旧任务会在当前组退出后停止。同一桌面会话同时只运行一套，遇到占用先确认旧任务是否仍需完成。

**读结果。** 同时检查退出码、本次打印的文件、目标路径、程序与分项摘要。`focused.json` 只证明指定组，`grouped.json` 的 GROUPS_PASS 仅证明分组覆盖，Executed 和 Reused 分列本次实跑与复用。只有 26 组按顺序从头跑完才写整套 `receipt.json`（PASS、Continuous 为真）。`-ShellOnly` 的同名文件标有 ShellOnly，只证明入口注册。Staged 为真时仍是候选结果。专项和整套结果分别记录。安装后只做[静态核对](#日常安装)。

原生窗口采样空白、帧数不足或控件已变而画面静止时，保留失败回执和同刻控件状态，先查会话显示状态（`GUID_SESSION_DISPLAY_STATUS`）、控制台状态（`GUID_CONSOLE_DISPLAY_STATE`）与待机事件。关闭确认、标题栏、视频及对话转场都适用。确认熄屏时不唤醒、不重复采样，待显示自然恢复为 1 后用同一候选和探针单验失败处，再按原范围汇总或连续验收。显示正常或证据不足时继续排查应用、合成与探针。空帧、静帧或 XAML 截图不能证明原生画面通过。成片黑帧单独查文件。

文件位置首次打开漏选、选错或多开窗口时，按[首次定位文件](workspace-ui-sop.md#首次定位文件)验实际入口，保留相邻文件与只打开目录的对照。仅核对命令参数、路径或复用已打开的窗口不能判通过。

资源管理器已选中导出文件，但 `export_roundtrip` 报 `Unconfirmed Explorer navigation/close` 时，核对各级目录的系统显示名。Windows 可能把 Users 显示为“用户”。整套验收可在测试进程中将 TMP、TEMP 和 TMPDIR 指向本轮独立且各级显示名与目录名一致的绝对路径，保留完整路径、唯一文件选中和私有窗口关闭检查。原本要求整套时，换路径后从头连续验收。仅验导出时重跑受影响的专项。见[现场复核](../../../../artifacts/local-ai-latency-upgrade-20261218/checks/private-export.json)。

改入口自身时运行 `& $python -B .\tests\test_installed_release_suite.py -v`，通过真实 PowerShell 入口和隔离脚本验选测、失效、续测与发布边界。改分组探针时在 `tests/WorkspaceWindowProbe` 运行 `python -B -m unittest test_customization_sections test_window_layout_sections test_landing_continuity_layout test_related_controls test_navigation_motion`，按影响实测相应入口。日常产品验收无需追加脚本回归。

从 Python 间接启动 Windows PowerShell 5.1 做打包或验收时，先按实际调用链读一遍发布清单，确认 Microsoft.PowerShell.Utility 来自子进程自己的 $PSHOME，并用 Get-FileHash 复算程序摘要、用 Get-Command Get-StartApps 核实入口。若继承的 PSModulePath 让 5.1 误载模块或找不到 Get-FileHash，只在该子进程的环境副本中移除此变量。Windows 上复制到普通字典后键名可能全大写，按 `k.upper() != "PSMODULEPATH"` 过滤，再按原调用链复测。汇总失败要单列，保留原分项回执。日常安装后的静态核对见[日常安装](#日常安装)。

打包入口会在发布前核对资源脚本的默认解码和 UTF-8 原文。若出现 `Script decoding mismatch`，先检查所报文件。含中文路径的脚本以带 BOM 的 UTF-8 保存，复测时比对源文件与实际打入 `Resources` 的词典和翻译脚本摘要。仅验证词典在源码中存在，仍可能在复制时找不到它。

专项示例取本轮候选程序。打包只还原依赖，单独跑 Python 用例前先编译当前探针。每次换新输出目录。真实视频、图片、记忆和物理输入用例另看[工作区 SOP](workspace-ui-sop.md#正式安装包)，参数和影响范围不同。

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
   - 核对退出码为 0，`local-update.json` 为 `LOCAL_REVIEW_REQUIRED`，`PrivateProbes=NOT_RUN`，`Executed`、`InstalledReceipts` 和 `ReceiptSha256` 均为空。`Candidate` 指明候选汇总、摘要和选测依据，`Reused` 只引用候选已验项。核对 `Unverified`、`UnverifiedSpecialists` 和 `UnverifiedSections` 与候选未验范围一致。按 `OutsideSuiteRequired` 核对下面的静态项目。
   - 撤回、缺项或摘要不符时先查原件。选测要核对 `Candidate.Selection` 与原汇总一致。两阶段沿用同一 Python、PowerShell 启动方式及进程环境，尤其核对 `PATH`、`PYTHONPATH`、`PSModulePath`、临时目录和显示条件。`PATH` 中仅多出一份相同的 SDK 目录也会影响复用。上层脚本已加过 SDK 时，重复运行[环境准备命令](#1-本地基础检查)应保持路径顺序不变。能还原原环境时只重做失败的静态核对，不忽略差异或改全局变量。确需补验时回到候选。

5. **记录安装结果。** 比对快捷方式目标和工作目录、原工作区指针、需保留的数据和设置，核对安装前后的额外文件及来源（包括 `AdditionalFiles` 中的卸载文件、独立视频工具和缓存）。按实际结果分别写明候选验收范围和已安装版本。安装检查到此结束，不从开始菜单启动，不再做首启、功能、界面、动效、模型或原稿复测。通过后执行[更新后保留与清理](#更新后保留与清理)。

用户另行明确要求安装版实测时才用 `-LocalUpdate -Recheck` 指定项目。原候选范围不变，安装报告的未验项按候选复用和本次实跑合并计算。CI、公开发布、开发版部署各沿原流程。

### 更新后保留与清理

每次本机更新由当轮维护者收尾。先查安装登记、上一次成功记录及恢复点，核对安装包、源码、程序清单和数据备份的路径与摘要。保留当前版和**前两版**已验证、可恢复的稳定回退包；跳过失败候选，不按文件日期或版本号猜。安装失败、恢复未验、仍有任务在用时保持原样，在更新记录里说明原因。仅构建或候选验收不能触发旧版轮换。

- 日常入口是 `D:\codex\artifacts\release-retention-20261224\release-rotation.json`。每轮先由维护者依据安装、回退和数据恢复记录续写其中的当前版本、两版回退、安装包、源码、清单的绝对路径、长度和 SHA-256；再在现行 `local-chat` 运行 `& $python -B tools/release_retention.py --audit D:\codex\artifacts --policy D:\codex\artifacts\release-retention-20261224\release-rotation.json`。报告只分类，不删除、不联网、不发布：三套缺任一原件、清单版本不符或同版安装包摘要不同，均保留并先查[整理与回退](D:/codex/artifacts/release-retention-20261224/整理与回退.md)。
- `ordinary_cleanup_candidate` 仅表示已替代、已验稳定且无独立用途、未在用、未待验的日常小修可另行逐项复核；仍须保留交付件、来源、摘要和恢复凭证。重大改动未公开一律保留。重大版即使策略有正式 GitHub 标签、同版包名、大小、摘要和下载核验回执，也只会列为人工复核候选，不能由报告触发删除。

- 每次更新后把退出回退范围的版本也列入策略。确认已由稳定版替代、没有独立用途的小修，保留版本、摘要、变更依据、程序清单、测试记录、必要源码差异与复测方法，及时退役旧安装包、展开副本和整套程序备份，不再逐版归档大包。清理后把决定和证据转入当轮记录，移出日常策略。另查快捷方式、复测脚本、差量基线、用户约定和数据备份。独立交付、唯一原件、手改、待验或在用内容继续保留。
- 重大改动经授权审查并发布后，按[公开发布](#公开发布)核对同一提交和完整下载。重建包与当年私有包摘要不同的，须另核来源和授权，保存两个摘要及替代依据。无同版包、构建或下载验证失败均保留原包。仅有独立恢复用途的存量按[旧版本归档与找回](windows-installer.md#旧版本归档与找回)无损去重。
- 展开程序只在构建、验收或直接运行期间保留。旧版复测需要程序内容时按[隔离构建清理步骤](windows-installer.md#隔离构建后的临时目录清理)按内容归档，保存原路径上的清单和归档位置。不同版本的相同文件只存一次。保留能直接打开的交付目录、正在使用的对照基线及另有约定的目录。归档库参与恢复，不能当缓存清理。
- 盘点本轮工作目录、项目 `local-chat/artifacts/release`、仓库 `artifacts/releases` 和本机历次任务。先按实际目录查，再对照上轮未处理项。检查重复安装包、解压源码、编译缓存、测试运行副本、候选图和旧录屏。只清能核实对应原件或已验证重建办法且无人使用的内容。原件、模型、用户数据和回退备份独立保留。不能只拿本轮已删除清单当作盘点结果。
- 先复查[验收截图收尾](windows-installer.md#验收截图收尾)中暂留的过程图。另按[验收图与运行库](windows-installer.md#验收图与运行库)运行 `tools/asset_retention.py`。重复图优先引用定稿原件。需要固定路径的历史副本只在封存后共享内容。新构建和复测均写新目录，不原位覆盖已封存文件。逐个核对旧引擎与回退脚本的路径，当前运行库、日常回退库和可写副本独立存放。
- 当轮维护者核查本机项目与历次隔离工作目录中的 `bin`、`obj`、`AppPackages` 和测试运行副本。对照源码、工具链、已交付程序、注册路径及复测入口。验收结束后清掉可重建且没有独立用途的中间文件，勿删整棵工作树。待验、暂停或只读的内容保留。下一次更新先复查保留原因是否仍成立。
- 另查每个计划删除的路径，重读对应交付件、数据恢复点和归档。记录清理前后卷余量、实际移除量、仍留的展开目录和原因。核验失败立即停手，由本轮维护者保全剩余文件，按原清单在新目录恢复、核对并反馈。未解决项留路径、影响和复查条件，下次更新先复核。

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

实际改动在稳定的版本或任务目录中维护一份记录。已有交付报告时直接补齐。完成一个阶段就更新状态，分清已构建、候选已验、已安装、安装已验和已公开。只填适用内容。只给建议时在答复中交代取舍，不另建表。

```markdown
# Local AI 更新记录 · 日期与主题

- 本次目标和交付范围
- 更新前的入口、安装路径、版本、工作区和服务状态
- 候选版本、发布原件、继续维护所用的源码与规则版本、额外差异、依赖和排除项
- 用户能看到的改动、保留项、兼容及迁移办法
- 当前状态、最后通过的检查、未通过或未跑的项目
- 涉及方向或操作时，哪一步值得改，简化或维持现状各有什么代价。对照入口、SOP、验收和下次维护材料，标明随动项、保留项与证据
- 同一任务改前和改后，哪一步省了、代价移到哪里、全程结果如何。按需列同一模型的实答与改稿量、首次输出与总等待、确认、误触和撤回成本。换题材后能否保持，未实测项单列
- 分开写功能是否通过、实际收益是否成立。写明继续、收窄、维持、退回或暂停的依据，以及什么新证据值得重开

| 要完成的事 | 同类产品原文和适用条件 | 本机入口、缺口和取舍 | 用户所选、实际实收与重开 | 未验项和复查条件 |
|---|---|---|---|---|
| | | | | |

| 用例 | 输入与入口 | 预期 | 结果、实际版本和证据 |
|---|---|---|---|
| 原例 | | | |
| 新例 | | | |
| 正常对照 | | | |
| 保存、重开或失败恢复 | | | |

- 安装包路径、SHA-256、发布清单、安装及验收回执
- 对照已装版的改动、调用方、关联与排除依据。选测按 Selection.Counts 写“共几项，含几整组、几子项、几专项”，分列本次实跑与同版复用。另列组外专项和未验项，附原回执。发生漏项、误判或环境异常时才补记原因、补验与仍未解决的影响
- 已装版本，程序文件、快捷方式、工作区指针和保留数据的静态比对摘要，列出额外文件与异常差异，链接原始清单。公开运行与链接仅在发布时填写
- 设计原稿版本与后续决定、定版候选的首页连续切换、原稿交互和独立复核回执，以及所有已放行或未放行的偏差
- [验收截图收尾](windows-installer.md#验收截图收尾)的关键原图入口、复测条件、清理清单与实占变化。暂留项写明原因和复查条件
- 回退包、数据备份、可恢复范围和恢复验证
- [保留与清理](#更新后保留与清理)的清理前后盘点报告、归档与复核结果。分别记录重复素材、运行库、编译和测试副本的实际处理量，列出当前版和上版的恢复入口、遗留原因与下次复查条件
```

**维护 SOP 也做减法。** 只在判断依据、执行入口或范围改变时更新总表。先找原条款，能改原句就不另加流程。新增要求要说清什么情形会改变操作或放行决定。已由程序可靠检查的，手册留入口和失败处理。合并前核对独立用途、兼容条件与恢复办法。专项原则在所属页维护，错例、阈值和正常对照留在对应测试与更新记录。新增检查前先查现有用例、自动关联和整组调用，能复用就补原判据。新增独立风险时同时验漏项拒绝、相邻项单选、整组保留和维护快照，不把偶发排查变成日常必跑。

**收尾。** 按实际影响更新产品说明、专项 SOP、测试和工作流引用。保留原件、成品、必要恢复材料和可信回执。释放测试进程，核对归属、绝对路径、占用和重解析点。清理本轮多余副本时，[分开执行检查、删除和复核](windows-installer.md#隔离构建后的临时目录清理)。最后从保留路径重读成品与证据。协作时，在记录里注明本轮未提交、未安装或未发布的部分。

**维护依据。** 分阶段检查和异常时停止推进沿用 [Microsoft 安全部署建议](https://learn.microsoft.com/en-us/azure/well-architected/operational-excellence/safe-deployments)。区分未发布内容与版本说明参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。具体命令以本仓库的脚本和工作流为准。
