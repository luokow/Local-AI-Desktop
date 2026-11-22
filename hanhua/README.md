# 汉化工具包

Local AI「汉化」页调度的 Python 脚本和一键 bat。WinUI 客户端只拼命令，不自己翻句。

本机正在用的目录仍是 `D:\grok\内嵌汉化`。这里入库是为了记下脚本改动；游戏资源、Translator++、LinguaGacha、manga-image-translator 不进仓库。

## 会做什么

- RPG Maker MV/MZ：复制一份 `*-cn`，抽日文，翻成简体，写回副本。
- 本机翻句：RPG 的本地 bat 仍打 `127.0.0.1:18135` 的 chat Qwen。图片和 Unity 填字走 Sakura（`sakura-galtransl-7b-v3-7`）。Local AI 会把 `HANHUA_LOCAL_PORT` 设成填字档；没设时客户端仍落到 18135。一批 8 句。
- 阿里云翻句：读本机 MTool 配置，不把密钥写进这个仓库。
- 图片：检测和嵌字走 manga-image-translator 的 Lama。填字只填已经抽出的字。
- 在 Local AI 选择 Unity 游戏目录，点「开始汉化」。工具会预读本地场景、剧情包、共享资源、语言表、StreamingAssets 文本，以及 Mono 游戏脚本的日文常量。能按条目 ID 对齐的简中译文会直接复用，其余待填词条交给页面所选的翻译引擎。重复准备会沿用已有词库。
- Naninovel 的明确英日场景本地化 TextAsset 会按编译记录标记提取完整日文台词；英文注释、内部命令不会进入词库，富文本和字面 `\n` 保持原样以匹配游戏显示键。
- 预读发现旧版 UnityPy 时会自动升级到 `1.25.4` 或更高的稳定版本；这是 Unity 6000.x Addressables 的必要读取依赖，离线时会明确报出安装失败，而不会把整批剧情包误记为“无文本”。
- 准备回执中的“剩余”按已发现的原文和术语统计。游戏目录下的 `BepInEx/Translation/zh-CN/Text/00_preextract_sources.json` 记录原文来自哪些文件、哪些资源仍未完整解析，方便检查漏字原因。
- 使用 TextMesh Pro 的部分 Unity 2018、2019 游戏需要后备字体来显示简体中文字。首次准备时会从 XUnity 作者的发布页获取对应的字体包并缓存到本机，之后可以复用。游戏原有的专用后备字体配置会保留。
- 工具会识别场景里的 Fungus 对白和选项，保留分页、停顿和变量标记，并按能够确认的字体引用补入缺少的汉字。游玩中首次出现的英文对白会在翻译后自动存入词库。
- 准备后点「启动汉化版」。Mono 和 IL2CPP 游戏通过 XUnity 向本机补译进程发送新出现的文字；本机补译进程使用页面上选择的翻译引擎。旧版游戏先点一次「开始汉化」更新启动器。直接双击游戏目录里的「点我启动汉化版.bat」使用本机翻译，需要本机翻译模型服务可用。新绘制的画面是否即时刷新取决于游戏控件。待译记录和运行日志在游戏的 `BepInEx/config`。
- 排查一句漏译时，在工具包目录运行 `python tools/one_click_unity.py --trace "游戏目录" "完整原文"`，可只读查询资源来源、游玩记录、当前生效的精确词库键和上次启动日志状态。屏幕最终显示需到游戏中核对。
- 从源码重建此插件时，使用运行过的 IL2CPP 游戏副本生成的 BepInEx 引用。命令为 `dotnet build tools/vendor/unity/bruteforce/BruteForceFix.csproj -p:GameBepInEx="游戏副本的绝对路径/BepInEx"`，工具包从项目内的 `bin/BruteForceFix.dll` 安装。

## 一键入口

| 文件 | 用途 |
| --- | --- |
| `点我翻译游戏.bat` | 阿里云 qwen-mt |
| `点我用本地Qwen翻译游戏.bat` | 本机 18135，先开 Local AI |
| `点我测试本地Qwen.bat` | `こんにちは` 探活 |
| `点我用本地Qwen翻已抽出的图字.bat` | 只填 OCR 字 |
| `点我把已填图字嵌回去.bat` | 嵌字，先关 Local AI |
| `点我把自配切到本地Qwen.bat` / `点我把自配切回阿里云.bat` | 只改 MTool 自配两字段 |
| `点我启动Qwen适配.bat` | LinguaGacha 走阿里云 MT 时才需要的 18765 适配 |
| `点我汉化Unity游戏.bat` | 装 XUAT、抽字、Sakura 预填。先开 Local AI |
| `点我填Unity已抽出的词库.bat` | 只补填已抽出的 Unity 词库 |

把游戏文件夹拖到对应 bat 上。Unity 插件和译文保存在所选游戏目录，可定位的剧情字段在游戏关闭时写回；原文件备份保存在游戏目录的 `.localai-native-backup` 和 `.localai-native-font-backup`。

## 离线测试

```powershell
cd hanhua\tools
python test_local_qwen.py
python -m unittest test_unity_xuat.py
```
