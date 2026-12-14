# Local AI Windows 安装版

在 [GitHub Releases](https://github.com/luokow/Local-AI-Desktop/releases/latest) 下载最新版的 `LocalAI-Setup-*.exe`。适用于 Windows 11 24H2（版本号 26100）及以上的 x64 电脑。安装程序按当前 Windows 用户安装，不会请求管理员权限。从安装向导完成安装后，在开始菜单打开 **Local AI**。可在向导中勾选创建桌面快捷方式。

首次安装优先推荐 `D:\Local AI`。没有可用的固定 D 盘时，向导会选择其他可访问的本地固定盘。例如，一台电脑只有 C、E 两个固定盘，就会预填 `E:\Local AI`。只有 C 盘符合条件时，使用 `%LOCALAPPDATA%\Programs\Local AI`。选盘只在本机查询盘符、类型和根目录是否可访问，不扫描文件、创建探测文件或上传结果。点“下一步”进入“选择目标位置”，可以输入路径或点“浏览”更换文件夹。

旧版装在原先的 C 盘默认目录时，打开新版向导也会按上述顺序推荐安装盘。想继续装在 C 盘，可以在向导中改回原目录，完成后下次升级会记住。以前选的其他自定义目录所在盘仍可用时，升级会沿用原目录。无界面的静默升级默认在原目录进行，可用 `/DIR` 显式指定位置。更改程序位置后，会话和模型仍沿用原先的配置。

安装向导使用简体中文。其翻译资源为 `installer/ChineseSimplified.isl`，随源码保留上游的维护者和来源说明。[Inno Setup 简体中文资源](https://github.com/jrsoftware/issrc/blob/main/Files/Languages/ChineseSimplified.isl)。构建环境不需要预装中文语言包。

## 第一次使用

- **对话**。安装程序自带 llama.cpp 的 x64 CPU 推理引擎，但不附带聊天模型。下载一个兼容的 GGUF 后，点击对话页的“选择模型”，或在“设置 → 文本模型”选择该 GGUF 文件。下载目录可有多个模型；分片模型可任选一片，客户端会检查整套文件并从第一片加载。导入后会回到原草稿，可直接发送第一条消息。想使用现有 GPU 后端时，可在模型档案里指定对应的 `llama-server.exe`。
- **视频**。设置中选择已安装的 ComfyUI 和兼容的视频模型。随包提供 MiniMax H3 工作流。模型权重、ComfyUI 和其自定义节点需要单独准备。
- **汉化**。随包的工具位于安装目录的 `Resources\hanhua`。在设置中选择 Python，图片汉化需另行配置 manga-image-translator。首次使用需要 BepInEx 或 XUnity 的 Unity 汉化流程时，工具会从 GitHub 下载相应插件。云端翻译可选择自己的配置文件。
- **长期记忆**。该功能可选，沿用已配置的 MemOS 工作区时会使用它的 Node、依赖与模型。模型与可选后端的准备方式见[本地部署说明](../../docs/deploy-local-ai.md)。

## 用户数据和更新

新安装默认将会话、外观、模型档案及日志存于 `%LOCALAPPDATA%\Local AI`。覆盖安装同一版本或更新安装会复用这个目录。在 Windows 的“设置 → 应用 → 安装的应用”卸载 Local AI 时，用户数据会保留。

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

在系统临时目录另建源码和打包副本时，创建时记下本轮副本的绝对路径。安装包、安装回执和后续构建还要复用的基线单独保留。安装版验收通过并释放测试进程后，核对待清目录归属、路径、占用和重解析点，只处理本轮已用完的副本。

检查、删除、复核分三次调用。先用 `Get-ChildItem -LiteralPath $path -Force` 查全隐藏项，确认范围和保留项。若把检查和删除写在同一个条件块里，Windows 执行器可能把检查用的 `-Force` 也算到删除上。单凭 `blocked by policy` 无法判断是否经过自动审批。

对已核实、未发生变化的普通副本，单独按绝对路径逐个执行 `Remove-Item -LiteralPath $path -Recurse -ErrorAction Stop`。已确认的空目录省去 `-Recurse`。最后另行用 `Test-Path -LiteralPath $path` 确认目录消失，重验保留项。遇到只读、占用、范围变化或策略拒绝时，保留目标和具体报错。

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

已缓存该运行的原始 Actions 归档时，可增加 `-ArtifactArchive <归档 ZIP>`。脚本会先把 ZIP 的大小和 SHA-256 与 GitHub 该 artifact 的元数据对比，再读取其中的安装包和校验文件。
