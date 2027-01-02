# Local AI Windows 安装版

本文说明从开发分支构建的安装包。使用公开的 1.0.12 时，请按[该版说明](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.12/local-chat/docs/windows-installer.md)操作。生图工作区、多工作区 API 连接和作品备份等功能需要开发版。

在 [GitHub Releases](https://github.com/luokow/Local-AI-Desktop/releases/latest) 下载最新版的 `LocalAI-Setup-*.exe`。适用于 Windows 11 24H2（版本号 26100）及以上的 x64 电脑。安装程序按当前 Windows 用户安装，不会请求管理员权限。从安装向导完成安装后，在开始菜单打开 **Local AI**。可在向导中勾选创建桌面快捷方式。

首次安装优先推荐 `D:\Local AI`。没有可用的固定 D 盘时，向导会选择其他可访问的本地固定盘。例如，一台电脑只有 C、E 两个固定盘，就会预填 `E:\Local AI`。只有 C 盘符合条件时，使用 `%LOCALAPPDATA%\Programs\Local AI`。选盘只在本机查询盘符、类型和根目录是否可访问，不扫描文件、创建探测文件或上传结果。点“下一步”进入“选择目标位置”，可以输入路径或点“浏览”更换文件夹。

旧版装在原先的 C 盘默认目录时，打开新版向导也会按上述顺序推荐安装盘。想继续装在 C 盘，可以在向导中改回原目录，完成后下次升级会记住。以前选的其他自定义目录所在盘仍可用时，升级会沿用原目录。无界面的静默升级默认在原目录进行，可用 `/DIR` 显式指定位置。更改程序位置后，会话和模型仍沿用原先的配置。

安装向导使用简体中文。其翻译资源为 `installer/ChineseSimplified.isl`，随源码保留上游的维护者和来源说明。[Inno Setup 简体中文资源](https://github.com/jrsoftware/issrc/blob/main/Files/Languages/ChineseSimplified.isl)。构建环境不需要预装中文语言包。

## 第一次使用

- **使用已有 API Key**。各工作区在对应设置页点「API 连接」，填写服务地址、模型和密钥。纯文本对话可直接使用连接，无需先选 GGUF。生图、视频和汉化分别支持图片、异步视频和文字翻译接口。模型和权限由服务商提供，调用可能收费。配置与发送范围见[各工作区 API](chat-api.md)。
- **本机对话**。安装程序自带 llama.cpp 的 x64 CPU 推理引擎，但不附带聊天模型。下载一个兼容的 GGUF 后，点击对话页的“选择模型”，或在“设置 → 文本模型”选择该 GGUF 文件。下载目录可有多个模型；分片模型可任选一片，客户端会检查整套文件并从第一片加载。导入后会回到原草稿，可直接发送第一条消息。想使用现有 GPU 后端时，可在模型档案里指定对应的 `llama-server.exe`。
- **本机生图**。打开「设置 → 生图模型 → 检查模型环境」。需要带 py.exe 的 Python 3、匹配的 Qwen Image 2.1 运行程序和权重。将可信程序中含有 `generate.py` 的目录绝对路径写入 `%LOCALAPPDATA%\Local AI\image-runtime.txt`。参考图还需要模型目录中的 `mmproj-Qwen3VL-8B-Instruct-F16.gguf`。这些组件需另行准备，也可以选择[兼容的图片 API](chat-api.md#给不同工作区添加连接)。
- **本机视频**。设置中选择已安装的 ComfyUI 和兼容的视频模型。随包提供 MiniMax H3 工作流。模型权重、ComfyUI 和其自定义节点需要单独准备。
- **汉化**。在「设置 → 汉化模型」选择 Python，图片汉化另选现有的 manga-image-translator。新安装默认从 `Resources\hanhua` 运行游戏、图片和复核脚本，在用户数据目录保存作品。升级保留原目录、解释器、配置和旧任务。Unity 优先复用本机已有的匹配插件，缺少时原下载流程可能联网。云端翻译可以在应用内添加连接，也可沿用原有 JSON。详见[脚本与用户资料](../../hanhua/README.md#脚本与用户资料)。
- **长期记忆**。该功能可选，沿用已配置的 MemOS 工作区时会使用它的 Node、依赖与模型。模型与可选后端的准备方式见[本地部署说明](../../docs/deploy-local-ai.md)。

## 用户数据和更新

新安装默认将会话、外观、模型档案及日志存于 `%LOCALAPPDATA%\Local AI`。覆盖安装同一版本或更新安装会复用这个目录。在 Windows 的“设置 → 应用 → 安装的应用”卸载 Local AI 时，用户数据会保留。如需移除应用保存的密钥，先到各模块的「API 连接」里逐一删除对应服务。自选 JSON 文件与备份独立保留。换工作区或 Windows 账户后需在目标工作区重新配置。

从 1.0.1 起，安装程序会识别当前用户以前登记的 Local AI 开发版。在正式版程序和开始菜单快捷方式就绪后，安装程序再处理旧入口。旧版仍在运行时，先保存工作并关闭旧窗口，再运行安装程序。已选定的工作区和正式版已有数据优先保留。首次迁移会沿用能识别的旧项目会话目录。

沿用源码版的现有模型和会话时，关闭两个客户端，在 `%LOCALAPPDATA%\Local AI\workspace.txt` 中写入旧项目的 `local-chat` 目录绝对路径，重新打开安装版即可。移走该文件后，下次启动会使用安装版自己的用户数据目录。

如果已经选过的旧工作区因搬家或外接盘断开而找不到，启动时可以重新连接磁盘后重试，也可以选择搬迁后的项目目录或其中的 `local-chat` 文件夹，接着使用原来的会话。要改用安装版自己的数据，可在同一页查看目标位置并确认。更换位置后，原路径在用户目录的 `workspace.txt.*.previous` 文件中留有备份。

## 从源码生成安装包

维护者先按[总 SOP](local-ai-maintenance-sop.md#核对现状)确认源码范围、已安装版本和目标版本。下面从仓库根执行。为本轮显式传入版本，公开发布时也要核对工作流实际使用的版本。

构建机需要项目固定的 .NET 10 SDK、Windows SDK 10.0.26100、Inno Setup 6.7 或更高的 6.x 版本。运行以下命令，输出位于仓库的 `artifacts\releases`。

```powershell
$version = Read-Host 'Target release version'
.\local-chat\tools\build-release-installer.ps1 -Version $version -Iscc 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
```

打包脚本从固定版本的[官方 llama.cpp 发布页](https://github.com/ggml-org/llama.cpp/releases/tag/b13004)下载 CPU 后端并校验 SHA-256。可用 `-BackendDirectory` 指向已有官方 ZIP 和许可证缓存，以便离线重复构建。安装目录内保留本项目、llama.cpp 和 LLVM OpenMP 的许可证，另在 `ThirdPartyNotices` 下列出 .NET 和 NuGet 依赖的许可信息。

### 隔离构建后的临时目录清理

本机更新先按[保留范围](local-ai-maintenance-sop.md#更新后保留与清理)确认安装通过、回退可用、使用者已退出。创建隔离目录时记下源码和打包副本的绝对路径。先从现行 `local-chat` 用项目 Python 盘点本轮和历史存量。下列命令不运行应用。把扫描结果与上次保留项逐一对照，名称相同还要比较文件标识和摘要。

```powershell
$rotation = 'D:\codex\artifacts\release-retention-20261224\release-rotation.json'
& $python -B tools/release_retention.py --audit D:\codex\artifacts --policy $rotation
if (Test-Path -LiteralPath .\artifacts\release) { & $python -B tools/release_retention.py --audit .\artifacts\release }
& $python -B tools/release_retention.py --audit ..\artifacts\releases
```

策略必须固定当前版本和前两版已验证可恢复的稳定回退版本；每版分别列出安装包、源码 ZIP 和 `release-manifest.json` 的绝对路径、长度和 SHA-256。`--policy` 会本地核对三件套及清单版本，并将不完整、同版异摘要、在用、待验和独立交付一律保留。策略续写、当前保留范围和旧版恢复依据见[整理与回退](D:/codex/artifacts/release-retention-20261224/整理与回退.md)。

在现行项目目录盘点。对不再直接使用的完整展开程序，`$stage` 取已核实的构建绝对路径，`$plan` 为本次记录目录下未使用的 JSON 绝对路径。仅处理本机隔离任务 `D:\codex\artifacts\local-ai-*\…\local-chat\artifacts\release` 和项目 `D:\codex\experiments\memos-local-codex\local-chat\artifacts\release` 下的明确版本。保留程序清单及库中的摘要对象。库已存在时直接复用。占用、链接、清单不符、归档损坏时停止并记录。清理分三次调用。

1. 检查隐藏项和链接，核对归属、占用、保留项和版本。归档逐文件比对清单并读回新增内容。首次使用、恢复方式变化或有疑问时，先按下方恢复命令还原到全新目录并核验。

```powershell
$store = 'D:\codex\artifacts\local-ai-release-store'
Get-ChildItem -LiteralPath $stage -Force
& $python -B tools/release_retention.py --save $stage --store $store --output $plan
```

2. 确认上步成功，单独执行。只处理这份清单内的程序文件，脚本会重新核对原件、完整归档、范围和占用。途中停止时保留清单和剩余文件，先核对差异，勿覆盖原目录。

```powershell
& .\tools\clear-archived-release.ps1 -Stage $stage -Store $store -Plan $plan -Python $python
```

3. 另行验证原清单仍在、没有遗留有效载荷、归档可读。重跑盘点，核对保留项。需要复测旧版时，指定不存在的 `$newFolder`，在独立目录恢复并校验每个文件，再按原记录使用。恢复不代替安装回退。

```powershell
& $python -B tools/release_retention.py --verify $stage --store $store
# 仅在需要恢复时
& $python -B tools/release_retention.py --restore "$stage\release-manifest.json" --store $store --output $newFolder
```

**重复安装包。** 先按本轮更新记录和轮换策略确认稳定交付件在 `output`，当前版及前两版回退记录都指向保留路径。检查本轮 `work` 或 `publish` 下的打包副本没有启动入口或独立用途。只对已核实的同名副本，单独运行 `& .\tools\clear-staged-installer.ps1 -Copy $setup -Delivered $delivered -RecordedSha256 $setupHash`。传入两个绝对路径和定版记录中的安装包摘要。另查副本消失并重算交付件摘要。工具不处理仓库发布目录、不同版本或回退包。

其他已核实的临时副本也分三次调用。先用 `Get-ChildItem -LiteralPath $path -Force` 查全隐藏项，确认范围和保留项。若把检查和删除写在同一个条件块里，Windows 执行器可能把检查用的 `-Force` 也算到删除上。单凭 `blocked by policy` 无法判断是否经过自动审批。

对已核实、未发生变化的普通副本，单独按绝对路径逐个执行 `Remove-Item -LiteralPath $path -ErrorAction Stop`。只从里向外移除已确认的空目录。最后另行用 `Test-Path -LiteralPath $path` 确认目标消失，重验保留项。遇到只读、占用、范围变化或策略拒绝时，保留目标和具体报错。

### 旧版本归档与找回

每次本机更新后，先通过安装和回退检查。当前版、前两版已验证可回退版的安装包、源码和必要恢复点留在原路径。独立发布件、用户指定保留项、等待验收的包和外部仍依赖原路径的版本继续保留。不要把归档当缓存处理。

退出回退范围、已替代且无独立用途的小修，按[更新后保留与清理](local-ai-maintenance-sop.md#更新后保留与清理)退役整包。记录版本、原路径、长度、SHA-256、变更与验收依据，保留必要源码差异和恢复资料。重大版本须先确认 GitHub 同版包，核对同一提交和实际下载。仅为仍有恢复用途的资料保留无损归档。保留原字节、索引及读取工具，先核对还原摘要，每类实际还原一份到新目录并复读，失败即保留原件。

本机 2026 年 12 月 24 日整理后的存量见[整理与回退](D:/codex/artifacts/release-retention-20261224/整理与回退.md)。[首批归档](D:/codex/artifacts/d-space-deep-20261224/清理与恢复.md)仍能读取源码和独立恢复资料。在该目录用 `python3.14 -B -X utf8 .\restore_history.py --version 1.0.14.54` 校验该版源码，加 `--output` 和全新绝对目录才写出副本。旧安装包和整套程序备份索引仅作历史记录。

同日[第二批归档](D:/codex/artifacts/d-space-other-20261224/历史文件索引.md)仍能读取源码。在该目录用 `python3.14 -B -X utf8 .\restore.py --version 1.0.12.81` 校验指定源码，使用 `--output` 恢复到新目录。旧安装包与两套预览程序已退役。

### 验收截图收尾

每轮验收由当轮维护者执行，不等下次安装。测试前把过程截图放在独立的本轮证据目录，与安装包、回退资料、测试输入、定稿图和用户文件分开。完成必需的连续验收、续测、审图和交付核对后再清。仍在用、暂停、失败原因未查清、等待用户确认或需要复查完整序列的部分写明原因，条件解除后补做。

1. 每个实测场景在当轮记录写清版本、条件、结果、未验范围、异常和复测方法。保存原始回执、日志、测量和必要输入。选能看出最终结果的原图，修复留同条件的旧问题与修正后对照，必要时留正常对照。不同布局或语言有独立差异时单独留证。动效留起点、关键过渡、终点和异常帧。按证据需要选图，不设固定张数。
2. 对照报告、网页、脚本、回执和后续复用入口，补查动态拼接路径。文档、交付、回退、复测或程序仍要读取的图，设计稿、程序素材、游戏与汉化成品、用户资料均保留。机器日志里仅作当时采样清单的旧路径可退役，另记原路径、摘要、取舍及保留图位置，原回执不改。只把重复轮次、已替代候选、连拍或参数遍历中没有独立证据价值的图列入待清。新报告直接引用保留图。
3. 从测试输出清单按场景生成一个 UTF-8 JSON 数组。每组填任务名、任务内记录、理由、保留图和待清图的相对路径。仅列本次核过的 PNG，不传目录或通配符。下面是格式示例。

```json
[{"task":"local-ai-example-20261201","record":"更新记录.md","reason":"同页反复调整宽度，保留窄窗和最终状态","keep":["checks/narrow.png","checks/final.png"],"extra":["checks/trial/step2.png"]}]
```

在现行 `local-chat` 下运行。按下节确定 `$protectedTasks`，保护当前、两套回退及在用、待验的任务。受保护任务中的历史过程图等解除保护时再查。日常新测可单独建立 `local-ai-任务名-年月日` 目录，保留定版引用的原路径。

```powershell
$options = @()
foreach ($name in $protectedTasks) { $options += @('--protect', $name) }
& $python -B tools/asset_retention.py --artifacts D:\codex\artifacts @options --screens $selection --report $newReport
if ($LASTEXITCODE) { throw '截图清单未通过，保留原件' }
```

4. 工具只核清单内的文件。记录中直接点名、另有硬链接或链接组内有保留项的图会被拦下。动态引用、其他文档和独立用途仍由维护者逐项核对。保存清单与报告，`blocked` 保留，`review` 经复核后当轮及时清理。按[临时目录清理](#隔离构建后的临时目录清理)分开检查、逐文件普通删除和复验。删除前对照原清单、摘要、路径、文件标识、链接数、属性、占用和数据流，遇到变化或不确定就保留。不得按扩展名或整目录清理。
5. 清理后从原入口复读关键图、回执及对照页，核实清单残留、保留件摘要和卷余量。同一文件有多个名称只计一次。把结果和暂留理由写回本轮记录。仍需完整原图才能复测或回退时，保持原路径至依赖解除。

### 验收图与运行库

每次日常更新通过安装核对后，在现行 `local-chat` 下运行。先读安装、验收及回退记录。把当前版、前两版已验可回退版、其他在用或未定版的任务目录名逐个放进 `$protectedTasks`。从实际配置和历史切换脚本确认哪些版本化引擎已停用，将它们各自的 `engine-release.json` 绝对路径放入 `$coldEngineManifests`。没有符合条件的引擎时用空数组。报告保存在本次记录目录，前后两次各用一个新文件名。

```powershell
$options = @()
foreach ($name in $protectedTasks) { $options += @('--protect', $name) }
foreach ($file in $coldEngineManifests) { $options += @('--engine-manifest', $file) }
& $python -B tools/asset_retention.py --artifacts D:\codex\artifacts @options --report $newReport
if ($LASTEXITCODE) { throw '盘点未完成，保留原件' }
```

报告只列候选。它按卷、文件标识、大小和 SHA-256 比对已知验收目录及隔离工程中至少 64 KiB 的图片，以及指定清单的同名 DLL。已共用的所有路径都在扫描范围内时，仅把其中一条列作 `shared_reference` 供核验。已有链接不算重复占用，`copies` 只列独立文件。另列项目与隔离目录下的编译输出待核，不把目录大小计入重复量。未提供的引擎、其它路径和小图仍需按更新记录检查。

1. 核对路径、原始证据和实际用途。模型、用户资料、独立交付件、当前与日常回退版本、仍可写的工作目录不参与合并。停用的引擎仍须保留旧回退脚本引用的每个原路径。版本特有文件独立保留。核对清单之外另一份可独立读取的同摘要运行库，缺少时保留原件。
2. 对照旧包和任务记录。下一次截图或拷贝可直接引用同内容定稿原件时只保留引用。回执依赖原路径时，仅对已封存的同卷文件考虑 NTFS 硬链接。先逐项核实父目录、文件标识、权限、数据流、属性、独占读取和摘要。保留清单及可编辑素材的独立恢复件。目标目录先建临时链接并核对，另一步普通移除冗余副本后立刻恢复原名。改名失败用保留件补回原路径并停止。遇到变动、重解析点、占用、只读、额外数据流或权限差异时保留原状。
3. 硬链接的内容、权限与时间戳相互关联。修改、再次构建或复测前，从已验来源把需要的文件复制到**全新目录**，确认文件标识独立后再改。不要覆盖、签名或就地修补共享文件。安装包和当前运行环境不得依赖临时共享目录。
4. 按上节分开检查、清理和复验。复核所有原路径、组内文件标识、链接数及原摘要，独立重读安装包、数据备份和引擎清单。复跑同一套盘点，逐项说明保留原因。报告卷实际余量变化，避免按文件名重复计算。由本次维护者处理异常并把结果写入更新记录。

## 公开发布前核验候选包

在创建或上传 GitHub Release 之前，候选目录必须来自成功的 **Windows installer** 工作流产物。以下命令只读取 GitHub 的运行和归档，并比较候选安装包与该归档中的安装包和 `SHA256SUMS.txt`。它不会创建 Release 或上传文件。

```powershell
.\local-chat\tools\verify-release-candidate.ps1 `
  -Repository luokow/Local-AI-Desktop `
  -CommitSha <已确认的完整提交 SHA> `
  -RunId <成功的 Windows installer 运行 ID> `
  -CandidateDirectory .\artifacts\releases\<版本号>
```

只接受同仓库 `push` 或 `workflow_dispatch` 触发且成功完成的运行。候选安装包即使和本机的 `SHA256SUMS.txt` 相互匹配，只要与归档内容不一致，命令就会失败。

重大版本的旧私有包不会因本地摘要相同就变成公开包。要把重大改动标为已公开，先获准审阅独立、可识别的源码改动；提交与标签必须指向同一提交，CI 安装包核验必须通过，再下载 GitHub Release 的同版完整安装包，核对标签、包名、大小、SHA-256 并保存下载回执。把这些字段写入轮换策略后，它仍只是人工复核候选；不得自动推送、上传、创建 Release 或删除私有旧包。私有旧包、不同摘要或缺少上述凭证时人工核对并保留。

已缓存该运行的原始 Actions 归档时，可增加 `-ArtifactArchive <归档 ZIP>`。脚本会先把 ZIP 的大小和 SHA-256 与 GitHub 该 artifact 的元数据对比，再读取其中的安装包和校验文件。
