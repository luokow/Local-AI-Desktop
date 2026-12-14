# Electron 游戏汉化验收

12 月 12 日补验了[安装版汉化页和原生 Game.exe](../../../../artifacts/electron-release-20261212/验收记录.md)。1.0.12.30 配合本机外部工具包通过两种布局的验证。日文游戏全量写回中只有两条为校订译文，其他均为测试标记。下文保留 12 月 11 日开发版检查范围。

2026 年 12 月 11 日，从 Local AI 使用的汉化脚本入口核验了两款真实游戏。下面的结果对应本地开发版本。当前安装的桌面应用沿用原版本。

## 选择已有中文的游戏

选择《Perverted Knight Commander》后，预检返回“游戏已自带简体中文”。脚本核对了菜单的实际语言顺序和默认值，并把六章剧情逐章与日文对照。这个版本包含 202 项菜单和 1,474 个可识别的剧情字段。识别结束后直接返回原目录，无需启动模型或创建副本。相同结构但中文条件不足时，只报告该格式支持预检。

## 选择日文 ASAR 游戏

第二款游戏的包名为 `hinano-game`。针对该版本，脚本识别了标题菜单四个静态标签、1,733 段剧情正文，合计 1,715 条不同的原文。菜单中的动态计数、脚本指令、角色标识和媒体资源保持原值。普通入口使用选定的本机或云端翻译引擎。传入本地校订译表时，只写回表内原文。生成副本前检查输出位置，写回后读回资源并核对完整性，成功时报告实际写入数。

同一个原版渲染器通过了三次页面操作。原文版点击“はじめから”进入日文开场。本机 Sakura 模型翻译了相同的两条原文，原样写回独立副本后，点击“从一开始”进入中文开场。交付的校订样例将菜单定为“开始游戏”，点击后显示“圣兰女子学园。正门旁的交流休息厅里，洒满了午后柔和的阳光。”三次都使用隔离的 Chromium，没有发出外网请求。[原文操作](../../../../scratch/electron-vn-accept-20261211/original.json) · [本机模型译文](../../../../scratch/electron-vn-accept-20261211/local-model-translations.json) · [模型版操作](../../../../scratch/electron-vn-accept-20261211/raw-model-render.json) · [校订样例操作](../../../../scratch/electron-vn-accept-20261211/final-chinese.json)

交付样例共 74 个文件。归档外 73 个文件与原件哈希一致。归档内核对了全部 566 个文件的内容哈希，564 个完全相同，另两个分别是菜单脚本和剧情 JSON。原游戏归档 SHA-256 为 `0ac13d2b9c22050c0f3673a21718d393a66d600238d2dfaedf27dda643a2f6b3`。[逐项校验结果](../../../../scratch/electron-vn-accept-20261211/archive-verification.json) · 本机校订样例目录为 `%LOCALAPPDATA%\CodexTaskArtifacts\electron-20261211\hinano-简中样例`

本次验收到一个可点击的标题菜单和第一段开场。整作翻译质量、原生游戏 EXE 启动、已安装 WinUI 客户端以及云端服务均未实测。Sakura 的菜单直译“从一开始”也说明短菜单仍需按界面语境校订。

## 复验入口

当前版 15 项 Python 测试、4 项 C# 定向测试通过。WinUI 构建结果为 0 个警告、0 个错误。发布脚本清单包含两个新增 Python 脚本，本轮只核对了清单和源码哈希。旧的 RPG Maker、Unity 与图片工具包仍可使用原来的文件集合。

从汉化工具的 `tools` 目录可运行 `python -B -m unittest test_one_click_electron test_hinano_asar_inspect`。真实样本预检使用 `one_click_electron.py --inspect-only --progress-jsonl <游戏目录>`。核验校订译表时使用 `--translations <译表.json> --output-dir <新目录>`。真实页面脚本使用任务已有的 Puppeteer 和 Chromium，分别核对菜单文本、实际鼠标点击和出现的开场句。[页面复验脚本](../../../../scratch/electron-vn-accept-20261211/render-check.cjs) · [两条校订译文](../../../../scratch/electron-vn-accept-20261211/checked-translations.json)
