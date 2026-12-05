# Local AI Windows 安装版

在 [GitHub Releases](https://github.com/luokow/memos-local-codex/releases/latest) 下载最新版的 `LocalAI-Setup-*.exe`。适用于 Windows 11 24H2（版本号 26100）及以上的 x64 电脑。安装程序按当前 Windows 用户安装，不会请求管理员权限。从安装向导完成安装后，在开始菜单打开 **Local AI**。可在向导中勾选创建桌面快捷方式。

## 第一次使用

- **对话**。安装程序自带 llama.cpp 的 x64 CPU 推理引擎。准备一个兼容的 GGUF，在“设置 → 文本模型”导入模型或选择模型路径，再启动模型。想使用现有 GPU 后端时，可在模型档案里指定对应的 `llama-server.exe`。
- **视频**。设置中选择已安装的 ComfyUI 和兼容的视频模型。随包提供 MiniMax H3 工作流。模型权重、ComfyUI 和其自定义节点需要单独准备。
- **汉化**。随包的工具位于安装目录的 `Resources\hanhua`。在设置中选择 Python，图片汉化需另行配置 manga-image-translator。首次使用需要 BepInEx 或 XUnity 的 Unity 汉化流程时，工具会从 GitHub 下载相应插件。云端翻译可选择自己的配置文件。
- **长期记忆**。该功能可选，沿用已配置的 MemOS 工作区时会使用它的 Node、依赖与模型。模型与可选后端的准备方式见[本地部署说明](../../docs/deploy-local-ai.md)。

## 用户数据和更新

新安装默认将会话、外观、模型档案及日志存于 `%LOCALAPPDATA%\Local AI`。覆盖安装同一版本或更新安装会复用这个目录。在 Windows 的“设置 → 应用 → 安装的应用”卸载 Local AI 时，用户数据会保留。

从 1.0.1 起，安装程序会识别当前用户以前登记的 Local AI 开发版。在正式版程序和开始菜单快捷方式就绪后，安装程序再处理旧入口。旧版仍在运行时，先保存工作并关闭旧窗口，再运行安装程序。已选定的工作区和正式版已有数据优先保留。首次迁移会沿用能识别的旧项目会话目录。

沿用源码版的现有模型和会话时，关闭两个客户端，在 `%LOCALAPPDATA%\Local AI\workspace.txt` 中写入旧项目的 `local-chat` 目录绝对路径，重新打开安装版即可。移走该文件后，下次启动会使用安装版自己的用户数据目录。

## 从源码生成安装包

构建机需要项目固定的 .NET 10 SDK、Windows SDK 10.0.26100、Inno Setup 6。运行以下命令，输出位于仓库的 `artifacts\releases`。

```powershell
.\local-chat\tools\build-release-installer.ps1 -Iscc 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
```

打包脚本从固定版本的[官方 llama.cpp 发布页](https://github.com/ggml-org/llama.cpp/releases/tag/b13004)下载 CPU 后端并校验 SHA-256。可用 `-BackendDirectory` 指向已有官方 ZIP 和许可证缓存，以便离线重复构建。安装目录内保留本项目、llama.cpp 和 LLVM OpenMP 的许可证，另在 `ThirdPartyNotices` 下列出 .NET 和 NuGet 依赖的许可信息。
