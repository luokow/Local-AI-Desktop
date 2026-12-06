# Local AI 设置页验收

设置页使用[工作区实窗验收流程](local-chat/docs/workspace-ui-sop.md)；标准宽度、宽幅布局和控件行为以[现行界面基线](local-chat/docs/winui-ui-baseline.md)为准。

1. 从侧栏底部打开「设置」，切过六个分区。普通窗口、窄窗、宽窗、系统最大化与还原后，从整个设置窗口的左右边缘分别量到卡片边缘。标题和卡片应对齐，两侧留白应均衡。再到「阅读与布局」切换「设置页宽幅布局」，确认在足够宽的窗口里内容实际变宽。
2. 核对视频档案参数展开后的卡片宽度，给数字框键盘焦点，检查数值可见、步进按钮可用。滚动到底部，检查保存按钮与设置项之间的空间。控件细节见[设置布局检查](local-chat/tests/verify-settings-layout.ps1)。
3. 从[已安装版本验收脚本](local-chat/tests/verify-installed-release.ps1)运行实窗检查。[设置页专项](local-chat/tests/WorkspaceWindowProbe/settings_layout.py)保存六个分区的测量和最大化视频设置截图。用同一专项回放 1.0.3，宽窗下右侧独占余量的旧版应失败。

2026 年 10 月从抽屉改为整页时的设计取舍、坏样本和脚本细节见[当时的验收卡](https://github.com/luokow/memos-local-codex/blob/350ad4d36ac65635f46faa51e1cc5341cc78ad23/METHOD.md)。
