# Local AI 项目约定

提出开发建议、增改用户入口或改变默认行为前，先看[产品方向和取舍](docs/product-direction.md#本机使用定位)与[确定范围](docs/local-ai-maintenance-sop.md#确定范围)。从旧版继续维护时，先按[核对维护快照](docs/local-ai-maintenance-sop.md#核对维护快照)对照当前项目。新增和优化功能逐项先[对照成熟产品查漏](docs/local-ai-maintenance-sop.md#对照成熟产品查漏)。先核实这件事平时在哪个客户端、哪个入口做。其他工具里的高频任务不能推定为 Local AI 的需求。优化日常聊天时，先看没有历史、没有记忆、没点名功能的普通提问和自然追问。换个话题也能获益，再用本机对照核实省下的等待、重复说明和返工。

为视频选片或验收动作时，按[成片动作复核](docs/workspace-ui-sop.md#成片动作复核)核对实际镜头。

维护和更新从[总 SOP](docs/local-ai-maintenance-sop.md)按本轮范围选择检查，沿用一份更新记录。普通安装版走 `tools/build-release-installer.ps1` 和 `tests/verify-installed-release.ps1`。下文 `deploy-winui.ps1` 的注册与两套回执仅用于开发版。区分候选已验、实际已安装和公开发布。

本机日常更新完成静态核对后，由本轮维护者按[更新后保留与清理](docs/local-ai-maintenance-sop.md#更新后保留与清理)盘点本轮及积压副本。保留当前版和上一可回退版的直接恢复入口，逐项检查过期安装包、源码压缩包、整包备份、展开程序、旧验收图、隔离构建缓存、测试副本和版本化运行库。归档后另验。磁盘空间再次下降时也从这里查。安装失败、等待验收和仍在使用的版本原样保留。

本机日常更新先按[定版前检查](docs/local-ai-maintenance-sop.md#候选验收与续测)处理已有换包疑点，再按[实际改动和关联风险选测](docs/local-ai-maintenance-sop.md#按改动选择验收)。对照日常已装版与交付包，沿调用方、数据读写和用户操作查漏。纯 UI 美化只验受影响的页面、主题、状态和直接相关操作。单项用 `-Group`，可按[组内选测表](docs/local-ai-maintenance-sop.md#组内按风险选测)指定 `组名.子项`。动效、遮挡或输入卡变更要查切页后的实际命中和操作结果。共享逻辑、旧数据兼容等能界定影响时，合并受影响场景，按[候选验收与续测](docs/local-ai-maintenance-sop.md#候选验收与续测)在 candidate.json 沿用上版源码和摘要，按业务操作选测，写明范围、理由和关联检查。按[定版选测交付](docs/local-ai-maintenance-sop.md#定版选测交付)直接用 `-Scoped` 的 `scoped.json`，对照原选项、展开项与回执。不要从旧任务复制选测、交付和安装复核脚本。按需保留组外专项。补测只扩大范围，不删失败项。

本机日常更新在安装前完成候选验收，涉及兼容或迁移时先验旧数据副本和恢复。按[日常安装](docs/local-ai-maintenance-sop.md#日常安装)用 `-ShellOnly`，有定版汇总时用同一证据目录和 `-LocalUpdate`。安装后仅静态核对版本、清单、快捷方式、原工作区指针和数据，不启动应用或模型，不复测。用户另行明确要求安装版实测时单独处理。核心架构变化或影响覆盖全局时保留 26 组。影响不明、顺序或并发敏感、明确要求连续通过时在候选用 `-Continuous`，公开发布沿用原流程。换版撤回旧候选记录，同版中断先验失败项，分清选测、全组覆盖、连续验收和安装复查。

界面、工作区历史、主题或快捷方式改动先遵循 [workspace-ui-sop.md](docs/workspace-ui-sop.md)。新增页面、菜单、确认窗口、编辑区和工厂调用也适用。先按[关联项检查](docs/workspace-ui-sop.md#关联项检查)从实际操作追到最终窗口、处理程序和结果，沿用公共样式，复核界面清单差异，补本次入口及同类对照的实窗证据。实现前列出受影响的页面、状态和主题，并保留一个用户可观察的反例。增改工作区先按[新增工作区](docs/workspace-ui-sop.md#新增工作区)从实际导航核对所有模块。共用度量读取 `WorkspaceLayoutMetrics`，历史资格读取 `WorkspaceHistoryPolicy`，预设题图与应用标识读取 `AppearanceCatalog`。各工作区的会话、恢复与新建必须以真实持久化数据和稳定 `Id` 为准。验收使用 `tests/WorkspaceWindowProbe` 的私有根，不触碰用户已注册客户端数据。

部署前关闭客户端。复验使用 `powershell.exe`，需要 .NET 10 SDK 和装有 pywin32、Pillow 的 Python 3。本机私有 SDK 位于 `D:\codex\scratch\local-ai-dotnet10`，Python 位于 `%LOCALAPPDATA%\Programs\Python\Python312\python.exe`，可通过 `-Python` 显式指定。`deploy-winui.ps1` 默认依次运行工作区与图标两套私有桌面验收并生成两份回执。它覆盖九种尺寸、密度和已保存比例状态、同名历史按 Id 恢复、原生文件上传、移走原图后重启和保存搭配。各页手动输入高度共用 `ManualInputRatio`，拖动或恢复自动布局后须从另一页切回并重开验证。旧版的三个比例按聊天、视频、汉化的顺序迁移为一个值。自动检查不能替代实窗审美判断和用户判断。物理鼠标拖动仍须单独验收，控件自动化只证明相应操作入口和持久化结果。仅验应用内标识时使用 `tests\verify-workspace-frame.ps1 -IconsOnly`。
