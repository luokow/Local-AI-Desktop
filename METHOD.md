# Local AI 设置页验收

设置页使用[工作区实窗验收流程](local-chat/docs/workspace-ui-sop.md)；标准宽度、宽幅布局和控件行为以[现行界面基线](local-chat/docs/winui-ui-baseline.md)为准。

1. 从侧栏底部打开「设置」，切过所有分区。普通窗口、窄窗、宽窗、系统最大化与还原后，从整个设置窗口的左右边缘分别量到卡片边缘。标题和卡片应对齐，两侧留白应均衡。再到「阅读与布局」切换「设置页宽幅布局」，确认在足够宽的窗口里内容实际变宽。
2. 核对视频档案参数展开后的卡片宽度，给数字框键盘焦点，检查数值可见、步进按钮可用。滚动到底部，检查保存按钮与设置项之间的空间。控件细节见[设置布局检查](local-chat/tests/verify-settings-layout.ps1)。
3. 从对话、视频、汉化分别进入设置，核对各自默认页；在「通用」找到唯一的「启动与驻留」。修改启动页后切换分区，再回来保存并重开，检查选择是否保留。取消勾选全部工作区后，应能直接回到「通用」恢复任意一项。
4. 从[已安装版本验收脚本](local-chat/tests/verify-installed-release.ps1)按需选择 `-Group settings-layout`，安装后按[日常安装](local-chat/docs/local-ai-maintenance-sop.md#日常安装)快速复查。[设置页专项](local-chat/tests/WorkspaceWindowProbe/settings_layout.py)保存各分区的测量和最大化视频设置截图。回放 1.0.3 的几何问题时可使用[1.0.6 的设置页专项](https://github.com/luokow/Local-AI-Desktop/blob/v1.0.6/local-chat/tests/WorkspaceWindowProbe/settings_layout.py)，旧版宽窗右侧的多余留白应触发失败。

2026 年 10 月从抽屉改为整页时的设计取舍、坏样本和脚本细节见[当时的验收卡](https://github.com/luokow/Local-AI-Desktop/blob/350ad4d36ac65635f46faa51e1cc5341cc78ad23/METHOD.md)。

# 启动反馈与完整首屏

## 当前方法

先核对点击后的第一处反馈，再看完整主窗口何时可操作。只在主实例进入时启动小标识，复用侧栏的图标和同一份外观配置。使用 [UpdateLayeredWindow](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-updatelayeredwindow) 显示透明图标，让 WinUI 同时准备完整工作区。[系统动画偏好](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-systemparametersinfow)决定是否浮动。主窗口首次合成并解除隐藏后立即撤下标识，任何标识加载故障都不应阻止主页出现。

## 已否决

| 方法 | 否决原因 | 何时可以重开 |
|---|---|---|
| 先显示空白主窗口，再放入页面 | 无法确认点击后能做什么，容易露出异色或空白 | 有可操作、稳定的首帧并通过窗口外检查 |
| 先展示输入框，分批添加可见按钮 | 使用者仍感到弹出前等待过长，主窗口也会显得不完整 | 可见控件的首次显示不再分批，且重测等待有明确收益 |
| 仅以窗口出现或隐藏期间获得焦点为准 | 无法说明窗口显示后能响应键入 | 仅用于分解计时 |

## 轮次

1.0.12.28 曾通过分批调度让用户在工具栏之前开始输入。复验时，旧版纸墨主题的六次采样都能看到侧栏底色，却都没有完整的侧栏命令和顶部工具。1.0.12.29 改为单独的主题标识，主窗口六次首张采样均已完整。只把未打开的工作区和隐藏编辑器等放到首次需要时再加载。

## Spike

按[实窗验收流程](local-chat/docs/workspace-ui-sop.md#启动标识与完整首屏)运行 `--early-input` 和无钩子的 `--require-mark` 快捷方式采样。空会话和带历史各自交替启动，检查标识、首次主窗口画面、首次可输入、选区、旧草稿恢复和总耗时。非聊天启动和失效路径不得闪现聊天页。另验快速重开、系统关闭动画和自选图标，未实测的分支单列。
