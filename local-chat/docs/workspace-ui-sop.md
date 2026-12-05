# Local AI 工作区 UI SOP

[旧问题复盘](ui-regression-review.md) 记录了旧版为何通过检查，也说明这些验收例从哪里来。

## 正式安装包

正式发布使用同一提交的 **Windows installer** 工作流。它从真实的 1.0.0 安装包和旧开发身份重现双入口，检查升级、重复安装和会话保留，再运行 `tests/verify-installed-release.ps1`。该入口操作实际窗口，核对宽窄窗的三页状态文字、汉化菜单、中文置顶开关、逐页文案的保存与恢复，以及 Windows 取得的图标。公开上传前，用 `tools/verify-release-candidate.ps1` 将候选安装包和校验文件与该次成功运行的 `LocalAI-verified-installer` 逐项核对。命令见[安装版发布说明](windows-installer.md#公开发布前核验候选包)。下文中 `deploy-winui.ps1` 的注册、恢复及框架验收用于开发版。

## 共同结构

窗口首次打开时在工作区居中。确认退出后，`data/window-placement.json` 保存正常窗口的位置、大小、缩放和最大化状态。回归从标题栏关闭窗口，在退出确认中选择保留模型，再次启动进程核对实际坐标。最大化退出还要重开并还原，核对最大化之前的普通窗口。

改顶部工具栏时，从已渲染的工作区名称、斜杠和会话或任务选中项读取字体族、字号和基线。默认与放大界面字号下，三段文字都应使用界面字体并按同一比例放大，基线相差不超过一个物理像素。三页的最大化布局与窗口重开共用 `tests/WorkspaceWindowProbe/window_layout.py`，随安装版验收运行。

改快捷模块的置顶开关时，在宽、窄设置窗口分别切换一次开关。验收读取当前可见的中文状态文字及轨道边界，检查文字完整显示，与轨道、标题及上下移动按钮均无重叠。四组结果在安装验收的 `customization/receipt.json` 中。

聊天、视频、汉化共用左侧栏、模式工具栏、主内容区、输入区和 64 DIP 底栏。改动一页前，先写出另外两页的对应元素，再决定是否同步。工作区底部安全留白不少于 16 DIP。

改动共用区域前，先列出受影响的页面、状态和主题。按变更范围选取可能暴露错误的组合，无需为无关改动遍历全部组合。页面包括聊天、视频和汉化。状态至少包括空工作区、已有内容、窄窗、紧凑密度、手动输入高度和设置覆盖页。主题包括 `AppearanceCatalog.Presets` 中当前自动发现的每个预设。先写出用户看得见的失败例子和必须保持的例子，再改 XAML 或代码。共享关系只定义一次，局部差异才留在页面内。不要把新写的常量、资源名或代码路径当作布局正确的独立证据。

空工作区使用 `WorkspaceIntroduction`。普通宽度保留 720 DIP 内容列，工作区宽度超过 912 DIP 后左右各保留 96 DIP，再逐步扩展至 1040 DIP。题图只在有图且宽度至少 320 DIP 时出现，宽列会同步放大题图。标题会随空间在 20、26、34 DIP 间调整。它只提供起笔和留白，真实输入控件仍是唯一编辑入口。`ArrangeTail` 先满足输入高度，剩余才给引言，三页不能各自写固定空白高度。宽列的空态会适当上移，避免最大化后上下出现不成比例的空白。标题栏高度、空态列宽和命令区高度从 `WorkspaceLayoutMetrics` 读取。它们在应用资源中各只有一个来源，页面不能复制数字。

左栏的历史必须来自当前页真实持久化数据。聊天用 `sessions.json`，视频用 `video-sessions.json`，汉化用 `hanhua-sessions.json`。`WorkspaceHistoryPolicy` 是“可恢复工作”的唯一判断点。空草稿、启动占位和视频的状态文字不进入最近列表。聊天、视频按实际更新时间排序。汉化写入 `UpdatedAt`，旧数据缺字段时保留数组顺序，第一次实际使用后才写时间。点击记录以持久化 `Id` 恢复，不按标题匹配。验收样本 必须包含同名但内容不同的两条记录，并在窄窗顶部选择器中实际切换它们。

左栏是唯一的新建入口，随当前工作区调用其原有新建流程。宽窗顶部的会话操作只保留选择与删除，避免重复新建。窄窗收起左栏历史时，顶部 `SessionPicker`、`VideoSessionPicker`、`HanhuaSessionPicker` 是恢复入口。

模块显示、历史置顶、快捷模块、附件长度、会话指令、视频参数预设、分工作区题图和汉化术语表改动后，运行 `tests/verify-workspace-frame.ps1 -CustomizationOnly`。它从已安装窗口操作，在独立数据目录里切换同名记录、收窄窗口和重启。三页全部隐藏时应能从设置重新勾选；恢复工作区后原记录应能打开。

### 更多菜单与底栏

逐个追到点击处理器读取的对象，以及它最终修改的存储。切到另一条同名记录、清空当前任务，再检查同一个按钮针对谁。窗口变窄时也要打开输入卡里的溢出菜单。

| 页面 | 工作区操作 | 跨任务设置 |
| --- | --- | --- |
| 对话 | 更多菜单导出或清空当前会话。更多模块将提示词填入当前草稿 | 设置中管理快捷模块、阅读布局、长期记忆和日志 |
| 视频 | 底栏定位本会话成片、继续、重试和取消，更多菜单清空当前会话。窄窗可从输入卡更多展开当前提示词 | 设置 → 视频模型显示该档案的共享输出目录和生成默认值 |
| 汉化 | 底栏「更多」可编辑本任务术语表、打开任务选项和查看当前任务的结果或日志。任务卡选择本次使用的引擎 | 设置 → 汉化选择新任务默认引擎 |

使用 `tests/verify-workspace-frame.ps1 -FooterOnly` 复查。清空一条同名记录，另一条应保留；清空视频会话还应保留磁盘上的成片。即使共享目录里有其他成片，空会话的“文件位置”也应禁用。汉化页分别检查空任务和可补译的旧任务。将新任务默认引擎设为云端、把其中一个草稿改为本机，重启后应恢复这个草稿及其本机选择，再新建的任务仍用云端。

## 主题、图标与上传

空态实窗要同时看题图和文字分栏，题头与简述应读成一组。聊天页的起笔模块属于输入工具；切到有成片的视频任务，画面、文件名和对应文件的操作须在同一任务内，说明区应避开播放器控件。汉化页选目录前后都保留同一个文件夹按钮，选后在行内显示路径。换主题时在同一窗口切遍三页，比对以上关系和卡片内外边缘。

修改风格库时，从外观页新建一款有名字的风格，切到别款再选回来。编辑名称、三种颜色、题图、显示位置和标识时，取消应回到上次保存的组合；保存后在同一项上重启复核。分别删除当前使用的内置款和自建款，确认剩余列表、当前样式和用户上传的图库。恢复内置款后再检查它的颜色、题图与图标。测试在私有数据目录进行。

纸墨取暖纸和陶土橙，放映取暗场与珊瑚红。律动参考 Spotify 的亮绿，侧栏和画布用不同明度的炭黑、石墨灰，绿色用于主操作和唱片圆心。实窗检查发送、生成、开始汉化三处主操作，再看左上角小标的绿色圆心、浅色封套是否与题图呼应。三套均使用本项目自己的题图与标识。配色参照 [Anthropic 品牌配色](https://github.com/anthropics/skills/blob/main/skills/brand-guidelines/SKILL.md)、[Netflix 官方品牌色](https://brand.netflix.com/en/assets/logos) 和 [Spotify 设计指南](https://developer.spotify.com/documentation/design#using-our-colors)。

检查模型操作时，从三个工作区的顶部按钮分别启动、切页、关闭。文本与汉化使用同一档案时，从两个方向关闭并查看另一页的按钮。使用独立档案时，核对各自按钮与实际监听进程；另外确认在途任务、视频队列和同端口的其他服务都能保留。用 `tests/verify-workspace-frame.ps1 -OperationsOnly` 在私有数据目录运行这些检查。聊天偏好在文本设置中验证，切换长期记忆和聊天日志后重启检查。打开日志目录时，记录 Windows 是否接受了该目录，以及是否实际观察到资源管理器窗口。宽幅阅读在“阅读与布局”设置。

使用 `tests/verify-workspace-frame.ps1 -ThemeOnly` 可重跑这组操作。它从外观面板读取内置预设，为每套预设留下三页原窗图，并检查目录选择、取消和同名视频任务的成片归属。截图用于比对排版，视频播放另读实际播放器的尺寸和播放位置。运行环境与 `-Python` 用法见下方“验收与部署”。

主题色、背景图、窗口内品牌图标、桌面图标相互独立。`AppearanceCatalog.Presets` 是预设、题图和窗口内标识的单一清单，界面和验收从它自动发现主题。套用主题会选中该主题保存的背景图和窗口内标识，不删除图库中的自定义素材或已保存搭配。桌面图标来自 AppX 资源和快捷方式刷新，不随主题自动改动。

墨版参考 [Vercel Geist 的灰阶用法](https://vercel.com/geist/colors)。检查黑侧栏的当前页选中状态、白纸面上的黑色主按钮、起笔工具，以及题图与图标的黑白曲廊。危险和警告提示继续使用自己的语义色。

更换内置题图或默认标识，从 `AppearanceCatalog.Presets` 的同一项找出配对的图、标识与题图名称。题图还用于设置页预览，标识还用于对话头像。查看受影响的入口，确认旧图案或名称是否还合适。例如杏庭改用石桥题图时，原花标便需要随之更新。套用默认预设，在同一张首页实窗截图里核对两者；若只调整画面留白，原标识仍合适就保留。另选单张图片、自定义标识或独立更换桌面图标按各自设置验收。

图标实窗验收会先保存每款预设的 `theme-<id>.png`，再对照 `tests/WorkspaceWindowProbe/theme_pairs.json` 里上次一起核对过的两个文件指纹。任一素材变更，打开对应截图，对照这次要表达的主题；仍有旧图案就先修正。确认搭配合适后，只更新看过的预设里实际变动的指纹，再重跑图标验收。可用 `py -3 -B tests/WorkspaceWindowProbe/theme_pairs.py --receipt <图标回执路径>` 对旧回执重放同一检查。上传图库不参与此项比对。

上传背景或窗口内图标时，先复制到应用管理的素材目录，再保存引用和元数据。导入失败时保留原来的选择并提示原因。已保存的自定义文件缺失时，标识恢复预设，背景停用该图，保留用户颜色选择。删除素材前检查预设和自定义搭配引用。桌面图标替换走单独的包资源、注册和快捷方式刷新流程，不能把普通界面图片直接当 `.ico`。

主题验收覆盖左侧栏、正文、选择态、按钮、背景与窗口内图标。应用内标识验收从安装包的 `Brand*.png` 自动发现每套主题，逐像素比对左上角实际渲染区域，并排除其他主题的图标。桌面图标单独验收。Ctrl+1、Ctrl+2、Ctrl+3 与左侧栏模式项必须到达同一页，且不终止后台任务。

## 量化验收

同一窗口状态下，三页工作区、工具栏、输入区和底栏的 x、y、w 在需要共边处相差不超过 3 DIP。每个主按钮在自己的输入区矩形内，底栏不遮挡输入或操作。

### 输入卡内部

三个输入卡共用 `WorkspaceLayoutMetrics.ComposerPadding`、卡片外缘、正文最小高度和主按钮样式。检查时在同一窗口、同一密度下同时记录每张卡的左内边缘、主操作右边缘、正文底线和按钮垂直中线。共同关系偏差不超过 3 DIP。页面因任务不同而保留的内容必须说明原因，例如聊天和视频编辑文本，汉化选择目录。

汉化目录不是文本输入。`HanhuaPickFolderSurface` 是唯一的目录选择按钮，空任务显示“选择游戏目录”或“选择图片目录”，选定后显示“更换”及路径摘要。路径由 `HanhuaSourcePath` 的 `TextBlock` 展示，不接受键盘编辑。按钮的可访问名称和悬停提示须包含完整已选路径。选择器取消时不修改当前任务，选定有效目录后立即保存当前汉化任务，切页、切换历史或重开时恢复它。开始汉化在没有有效目录时必须提示先选择目录。

改动输入卡、目录入口、卡片透明背景或三页共用内边距时，先运行专用检查。它在隔离历史中检查三卡内部矩形、汉化目录按钮和原生文件夹选择器的取消与选定路径，不启动汉化任务。

```powershell
$python = (Get-Command python -ErrorAction Stop).Source
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\verify-workspace-frame.ps1 -ComposerOnly -Python $python
```

只检查三页共用高度的切换、重开和恢复自动布局时，使用下面的专项回执。它通过 UI 自动化调用拖动控件和复位按钮，不把结果描述为物理鼠标拖动。

```powershell
$python = (Get-Command python -ErrorAction Stop).Source
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\verify-workspace-frame.ps1 -HeightOnly -Python $python
```

标题栏安全区为 32 DIP。设置关闭按钮顶边必须低于安全区至少 4 DIP，按钮点位必须是客户端命中。普通、窄窗、宽窗、最大化、还原均检查。

自动验收覆盖九种尺寸、密度和已保存比例状态。

普通发布还会核对完整实窗回执。它必须含历史记录、目录选择的取消、选定、再次取消和切页恢复，聊天与视频的编辑往返，三页高度在调高、调高到大卡、调低、重启及恢复自动后的高度、卡顶和主按钮位置。图标和工作区回执都必须有非空且格式正确的安装包哈希，并分别带有对应的实窗步骤。只有两份标为 PASS 的回执不构成发布通过条件。

需要复验已有的完整工作区回执时，使用下面入口。PowerShell 检查回执类型、必填交互和文本往返，随后以同一 Python 调用 `WorkspaceWindowProbe/verify_receipt.py`，复用实窗探针的共享高度、卡顶、主按钮、重启和目录控件判据。

```powershell
$python = (Get-Command python -ErrorAction Stop).Source
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\verify-workspace-receipt.ps1 -Receipt <frames-receipt.json> -Python $python
```

维护验收脚本时，先用一份完整通过的窗口回执，再对八个临时变体复验。原始回执必须通过，错高、目录假输入框、滚动条等变体必须被拒绝。此命令不启动或注册应用。

```powershell
py -3 -B .\tests\WorkspaceWindowProbe\check_receipt_gate.py --receipt <frames-receipt.json>
```

1. 普通 960 × 740
2. 窄窗 460 × 675
3. 宽窗 1260 × 820
4. 最大化
5. 最大化后的还原
6. 紧凑密度普通窗
7. 紧凑密度窄窗
8. 普通窗，载入已保存的输入高度
9. 窄窗，载入已保存的输入高度

自动验收用同一个已保存比例检查三页，拖动或恢复自动后依次切换三页并重开客户端，确认结果仍一致。旧文件若有聊天、视频和汉化三项比例，迁移按聊天、视频、汉化的首个有效值选为共同高度，随后只保存 `ManualInputRatio`。没有可靠修改顺序时不得猜测最后一次拖动的页面。自动化可以触发控件操作并核对状态、重启和几何，真实鼠标拖动的手势仍须人工单独检查。检查空态、题图和输入不重叠。

高度联动要同时比较三张卡的高度、上下边缘和主按钮位置。先从空卡调高 96 DIP，再调高 64 DIP，切遍三页后缩回。首段调整还要核对卡顶确实上移。大卡会用到快捷模块所在的下方留白，三页须从共同的自然卡高计算这段留白。曾有版本在三卡等高时，卡顶仍相差约 51 DIP。切页后从另一页恢复自动，分别在手动和自动状态下用同一份偏好重新启动进程核对。

## 验收与部署

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tests\verify-winui-ui-baseline.ps1
```

运行私有桌面验收前，需要可用的 .NET 10 SDK 和装有 pywin32 的 Python 3。请使用 `powershell.exe`；下列命令从 `PATH` 解析 Python，也可把 `$python` 改为任意已验证的 `python.exe` 绝对路径。

如果当前终端还没有使用 .NET 10，可在项目目录中为这次运行设置路径。

```powershell
$env:DOTNET_ROOT = 'C:\path\to\dotnet-sdk'
$env:Path = "$env:DOTNET_ROOT;$env:Path"
```

只验工作区、历史和布局时，可用下面的命令。

```powershell
$python = (Get-Command python -ErrorAction Stop).Source
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\verify-workspace-frame.ps1 -Python $python
```

只验应用内标识时，可用下面的命令。

```powershell
$python = (Get-Command python -ErrorAction Stop).Source
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\verify-workspace-frame.ps1 -IconsOnly -Python $python
```

关闭 Local AI 后，可用下面的命令部署并复验。若已安装普通版，这项开发验收会注册同一应用标识的候选包，因此必须显式传入 `-RegisterDevelopmentPackage`。日常使用继续从开始菜单启动安装版。发布脚本默认强制运行两套私有桌面检查，`-VerifyLayout` 只为兼容旧调用保留。

```powershell
$python = (Get-Command python -ErrorAction Stop).Source
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\deploy-winui.ps1 -RegisterDevelopmentPackage -Python $python
```

运行结束后，核对两份回执的状态均为 PASS，且记录的 DLL 和资源校验值一致。默认输出在项目诊断目录。用 `-LayoutOutputDirectory` 可以另选归档位置。会话样本只写入临时目录。

仅使用源码版时，可直接运行 `dotnet run`。检测到正式版时，该命令会在注册 Debug AppX 前停止，并给出上面的显式开发命令。开发验收完成后，关闭开发窗口并重新运行 **1.0.1 或更高版本**安装包，安装器会在确认正式入口和旧工作区后恢复安装版。

- 工作区回执覆盖九种窗口状态、三页空态对齐、设置关闭按钮的位置和系统命中结果。普通窗还会在设置内切换密度，关闭后重开并恢复标准。关闭方式见回执，系统命中检查和自动化调用分别记录。每页用两条同名记录核对恢复内容和唯一标识，收窄后实际切换选择器，再查新建和空项过滤。
- 输入卡或目录入口改动时，`-ComposerOnly` 回执另行记录三页卡片内部的对齐、汉化目录按钮的 UIA 激活、取消后路径不变与选定目录后的恢复。它是局部检查，不能替代九种窗口状态的全量回执。
- 应用标识回执逐一比对每个主题实际画出的图标，也核对系统选图、背景独立、恢复跟随主题、保存搭配、重新套用，以及移走原图后重启。人工对照主题截图检查整体构图。
- 改动输入高度交互时，`-HeightOnly` 自动验证从任一页调整高度后切换三页、重启和从任一页恢复自动布局。它使用控件自动化。人工复核真实鼠标拖动、指针反馈和分隔条手感。改动背景导入时，另测背景选图。自动布局检查不会启动视频生成或汉化任务。

### 候选版与失败恢复

发布脚本使用 `src/QwenLocalChat.WinUI/bin/Verified/A` 和 `B` 两个目录轮换，保留当前安装目录，在另一个目录注册候选包。Windows 要求客户端具有包身份，因此实窗检查期间桌面入口会短暂指向候选版。等脚本结束后再手动打开应用。不要删除当前注册目录。

`diagnostics/winui-deploy.json` 中只有 `PASS` 代表当前部署完成。`RUNNING` 表示还没有最终结果。`FAILED` 时查看 `Error` 和 `Recovery.Restored`。在存在先前安装且部署捕获到错误时，脚本尝试重新注册原版本，核对包族、路径和主程序。未捕获的硬中断、机器断电和首次安装没有这个保证。报告缺失或无法恢复时，需要先核实当前注册路径和文件，不能沿用旧报告。

更改部署或恢复逻辑后，可在已安装正常版本且客户端关闭时运行下面的专项演练。它会临时注册一个把所有主题都画成松山的候选包，调用日常发布流程，确认实窗错图导致拒绝，然后逐文件核对上一版。只在演练的编译输入里引入故障。演练后正常部署，保留两份独立证据。普通发布不会引入故障。

```powershell
$python = (Get-Command python -ErrorAction Stop).Source
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\verify-rejected-release.ps1 -Python $python -OutputDirectory .\diagnostics\recovery-test
```

### 桌面图标

两套实窗验收通过后，发布脚本同步本项目创建并管理的桌面快捷方式。图标已一致时保持原样，没有快捷方式或用户已自选图标时跳过。查看发布报告的 `DesktopShortcut` 字段。只有需要新建桌面入口时才运行 `tools/create-desktop-shortcut.ps1`。

图标本身有改动时，核对包内 ICO、快捷方式引用和各尺寸帧，另从资源管理器观察图标，或用 `SHGetFileInfo` 回读小图。桌面图标不随应用内主题切换。
