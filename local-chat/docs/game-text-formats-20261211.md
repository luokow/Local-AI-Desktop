# 游戏正文识别与汉化验收

2026 年 12 月 11 日。打开 Local AI 的「汉化」页，选择「游戏」，选中单款游戏目录并点「开始汉化」。以下格式会先检查支持写回的资源，再把待译原文交给页面所选的翻译引擎。新适配器把译文写到同级的 `游戏名-简中` 副本，回执显示实际写入数和去重后的待译数。

| 类型 | 可以处理的内容 | 验收样本 |
| --- | --- | --- |
| Electron / TyranoScript | 已验证布局的独立菜单与剧情、TyranoScript 明文或旧版 ASAR 内的对白和文字选项；跳转、脚本、资源路径不参与翻译 | 官方 TyranoScript 示例的明文和打包版各提取 135 条；点击打包版开场，原版渲染器显示了校订的中文对白。本机另一个日文 ASAR 提取 1,715 条。《Perverted Knight Commander》核对 202 项菜单和六章 1,474 个剧情字段后提示已有简中。[官方示例](https://github.com/ShikemokuMK/tyranoscript/blob/4868f30bca2d9bfdfd8239d9d1471e0ce7381730/data/scenario/scene1.ks) · [两款本机游戏验收](electron-game-hanhua-validation-20261211.md) |
| Ren’Py | 明文 `.rpy` 中的角色对白、旁白、菜单及选项分支。按位置检查原作已有的 `tl/chinese` 翻译，保留文本标签与插值 | 官方《The Question》识别 75 条。使用本机安装版的汉化页面和固定的本地测试翻译服务，验证了选目录、四批翻译请求、副本生成和读回。本机《NotaSuccubus》对照已有中文层，仍识别出 153 条候选。[官方脚本](https://github.com/renpy/renpy/blob/master/the_question/game/script.rpy) |
| Godot 4 | 明文场景内的标签、按钮和提示，以及项目已加载的 CSV 语言表中能对应到可见控件的键。独立、未加密的 PCK v2 / v3 可处理包内实际使用的明文场景 | 官方 GUI Translation Demo 提取 14 条。Godot 4.5 加载原项目与副本，标题由“CSV Example”变为“CSV 示例”，按钮由“Push Me!”变为“点我播放”。另用官方 PCKPacker 生成独立 v3 游戏包，写回后由引擎从包内加载，菜单由“New Game”变为“开始游戏”。v2 通过结构和写回回归测试。[官方示例](https://github.com/godotengine/godot-demo-projects/tree/master/gui/translation) · [Godot PCK 格式实现](https://github.com/godotengine/godot/blob/4.5/core/io/file_access_pack.cpp) |
| Unreal Engine | 独立的优化格式 `.locres` v2 / v3，按语言槽和实际键读取文本。在副本里使用回执指定的日语或英语槽 | 公开 v3 英语样本提取 894 条。将 `Pause Menu` 写为“暂停菜单”，用项目上游的独立工具重新导出，931 个键中读到了准确的译文。[LocRes 原始样本](https://github.com/akintos/UnrealLocres/tree/b71d735da6aa47ce649bb590eeacf0ce05db1dfd/LocresLibTests/Data) |
| WOLF RPG Editor | 当前游戏通过 `lastLoadedTrsFile` 加载的 MTool JSON 译表，可补空白或仍为原文的普通日语条目 | 本机样本的译表有 7,264 项，检查后可确认的待译正文为 0。该结论仅覆盖当前译表。 |

## 发行包边界

Electron 游戏可自定义数据结构。只有定位到受支持的菜单表、剧情字段或场景标签才启动翻译。带新版完整性校验的通用 Tyrano ASAR 和只有 WOLF 二进制资源的版本，当前会提示相应限制。

本机《花火》的游戏目录带有中英对白和旁白文本，Ren’Py 脚本为编译版。《Train45》的可执行文件内嵌 Godot 资源包，项目设置里已注册中文语言表。选择《Train45》时，工具提示先切换游戏语言，并跳过自动写回。Ren’Py 编译脚本、Godot 3/4 内嵌包，以及 Unreal Pak 和 IoStore 的后续支持范围与游戏画面见[发行包验收](game-release-validation-20261212.md)。

Godot 官方示例验收时，编辑器的批量字体导入在本机中途退出。使用同版本引擎从四个原始 TTF 建好字体缓存后，原项目与汉化副本的场景均加载成功，错误数均为零。此步骤只用于准备官方示例。

## 复验

在汉化工具包目录运行以下命令。第一条从正常识别入口读取游戏；第二条可用少量人工校订译文验证独立副本，JSON 的键必须来自当前游戏确认的待译原文。正文提取数量、译文实际读回、游戏画面已显示译文，是三个不同的验收结果。

```powershell
python tools/one_click_game_text.py --inspect-only --progress-jsonl "游戏目录"
python tools/one_click_game_text.py "游戏目录" --translations "校订译表.json" --output-dir "新副本目录"
```
