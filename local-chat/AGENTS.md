# Local AI 项目约定

讨论特色功能、决定体验优化方向或扩展自动处理时，先看[产品方向和取舍](docs/product-direction.md)。先核实这件事平时在哪个客户端、哪个入口做。其他工具里的高频任务不能推定为 Local AI 的需求。优化日常聊天时，先看没有历史、没有记忆、没点名功能的普通提问和自然追问。换个话题也能获益，再用本机对照核实省下的等待、重复说明和返工。

维护和更新从[总 SOP](docs/local-ai-maintenance-sop.md)按本轮范围选择检查，沿用一份更新记录。普通安装版走 `tools/build-release-installer.ps1` 和 `tests/verify-installed-release.ps1`。下文 `deploy-winui.ps1` 的注册与两套回执仅用于开发版。区分候选已验、实际已安装和公开发布。

普通版[候选验收](docs/local-ai-maintenance-sop.md#候选验收与续测)先测原例、新例和正常对照，定版后再开整套。换版立即撤回旧候选记录。同版中断保留本轮输出目录，先验失败项，按有效回执续测。分组通过单列。共享逻辑、影响不明、依赖顺序、指定连续验收时完整重跑，安装后与发布流程仍从实际安装目录完整验收。

界面、工作区历史、主题或快捷方式改动先遵循 [workspace-ui-sop.md](docs/workspace-ui-sop.md)。实现前列出受影响的页面、状态和主题，并保留一个用户可观察的反例。三页共有的度量读取 `WorkspaceLayoutMetrics`，历史资格读取 `WorkspaceHistoryPolicy`，预设题图与应用标识读取 `AppearanceCatalog`。三个工作区的会话、恢复与新建必须以真实持久化数据和稳定 `Id` 为准。验收使用 `tests/WorkspaceWindowProbe` 的私有根，不触碰用户已注册客户端数据。

部署前关闭客户端。复验使用 `powershell.exe`，需要 .NET 10 SDK 和装有 pywin32、Pillow 的 Python 3。本机私有 SDK 位于 `D:\codex\scratch\local-ai-dotnet10`，Python 位于 `%LOCALAPPDATA%\Programs\Python\Python312\python.exe`，可通过 `-Python` 显式指定。`deploy-winui.ps1` 默认依次运行工作区与图标两套私有桌面验收并生成两份回执。它覆盖九种尺寸、密度和已保存比例状态、同名历史按 Id 恢复、原生文件上传、移走原图后重启和保存搭配。三页手动输入高度共用 `ManualInputRatio`，拖动或恢复自动布局后须从另一页切回并重开验证。旧版的三个比例按聊天、视频、汉化的顺序迁移为一个值。自动检查不能替代实窗审美判断和用户判断。物理鼠标拖动仍须单独验收，控件自动化只证明相应操作入口和持久化结果。仅验应用内标识时使用 `tests\verify-workspace-frame.ps1 -IconsOnly`。
