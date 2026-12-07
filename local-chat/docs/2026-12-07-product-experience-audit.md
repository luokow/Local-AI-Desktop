# Local AI 产品体验盘点

2026-12-07。首轮盘点覆盖 Windows 安装与启动、对话、视频创作、游戏与图片汉化、七个设置页，以及跨工作区的输入、任务、阅读、文件和退出流程。后续沿用户任务做实窗走查，下面按时间倒序记录。

本文的成图、录像和运行回执保存在验收机的 `artifacts` 目录。通过 GitHub 阅读时，可用仓库内的[工作区验收说明](workspace-ui-sop.md)和[实窗用例](../tests/WorkspaceWindowProbe)复现相应流程。

## 第五轮，从一张日文图到导出的译图

用上一轮从原版游戏截取的技能树对话框验收。原图有四处可见文字：猫耳少女的姓名、一句对白，以及右侧的「はい」「いいえ」。1.0.12.6 只能选择图片目录，实测须把原图单独放进文件夹。打开第一版译图后，姓名和对白都能读，否定选项却写成了「咿咿欸」。识别记录保留了正确的「いいえ」，错误出现在填字阶段。原图只有四处文字，完成状态还显示了“补译 5/4”。[日文原图](../../../../artifacts/local-ai-image-journeys-20261207/image/baseline-source-one-image/skill-tree-dialogue-jp.png) · [旧版译图](../../../../artifacts/local-ai-image-journeys-20261207/image/baseline-run/pipeline-output/skill-tree-dialogue-jp.png) · [旧版任务记录](../../../../artifacts/local-ai-image-journeys-20261207/image/baseline-run/receipt.json)

图片工作区现可直接选择单张，也能按目录批量处理。用同目录两张图片验证，实际只提交所选的那张。1.0.12.7 用空术语表跑完这张图用了 72 秒。打开系统保存框另存的 1224 × 936 PNG，读到「猫耳少女」「打开技能树吧。」「是」「否」，四处都在自己的框内，保存文件与渲染结果字节一致。选下一张图后，上一张留在原来的历史任务，回去仍可另存。[最终译图](../../../../artifacts/local-ai-image-journeys-20261207/image/final-delivery/技能树对话-译图.png) · [实机任务记录](../../../../artifacts/local-ai-image-journeys-20261207/image/final-delivery/receipt.json) · [切换素材与回到历史](../../../../artifacts/local-ai-image-journeys-20261207/image/candidate-history-ui/receipt.json)

改动同时修正了两条规则。日文否定回答「いいえ」会交给模型翻译，已经保存的正常译法保留。进度的分子和分母都取自本次待处理的识别候选。这个例子里，主识别正确找到了四处文字，补充识别又从山丘图案读出「そうだな．．．」。导出图的上半地图和人物头像均与原图逐像素一致；这条额外候选进入了译表，在成图上没有新增对白。[识别区域](../../../../artifacts/local-ai-image-journeys-20261207/image/installed-final-run/work/_local_ai/c1f35528c783/bubble_recall.json) · [打开成图核对](../../../../artifacts/local-ai-image-journeys-20261207/image/installed-final-run/visual-check.json)

另从隔离的两条聊天记录实际走完删除、清空、退出和重开。删除后剩下的会话成为当前项；清空该会话后，问答被移除，未发送草稿仍可接着写。原有操作满足这个场景，补入了可重复运行的验收。[聊天记录实测](../../../../artifacts/local-ai-image-journeys-20261207/other/conversation-history/receipt.json)

旧任务另用 1.0.12.6 的成图和完整译表做了副本，保留原有错译「咿咿欸」，用最终安装包内的汉化脚本点“补翻译”。35 秒后回执显示“已译 1/1 条识别候选；嵌字完成 1 页”。打开这张续翻图，旧的「嗯」仍在，下一行变成「不」，姓名和对白沿用原译。实际变更清单只有「いいえ」，其余四个已存候选的译文都保留。[续翻回执](../../../../artifacts/local-ai-image-journeys-20261207/image/catch-up/receipt.json) · [续翻成图](../../../../artifacts/local-ai-image-journeys-20261207/image/catch-up/work/_local_ai/2f1320059a92/out/skill-tree-dialogue-jp.png)

本机安装版本为 **1.0.12.7**，九个安装文件与最终候选包一致。205 项核心测试通过；仓库与本机自选汉化工具包各通过 174 项图片工具回归。[安装文件](../../../../artifacts/local-ai-image-journeys-20261207/installed-final.json) · [核心测试](../../../../artifacts/local-ai-image-journeys-20261207/core.log) · [图片工具测试](../../../../artifacts/local-ai-image-journeys-20261207/hanhua-tools-final-full-repo.log)

## 第四轮，拿到成片和可玩的中文游戏

| 实际任务 | 遇到的阻碍与处理 |
| --- | --- |
| 把一张纸船图做成视频 | 1.0.12.4 在隔离 Windows 桌面的“选择首帧图片”报无效窗口句柄，无法提交素材。同一套视频选图、参考视频和音频入口现使用当前窗口的系统选择器，保留各自的文件类型和单选、多选方式。用修复后的候选版实际提交橙色纸船，MiniMax H3 在本机生成 H.264 文件，完整解码得到 124 帧、256×256、24 fps、5.167 秒。[首轮成片抽帧](../../../../artifacts/local-ai-delivery-20261207/video/first-render-frames.jpg) · [解码数据](../../../../artifacts/local-ai-delivery-20261207/video/first-render-decode.json) |
| 在游戏汉化设置选运行环境 | 旧版从设置选择 Python 文件也报同一窗口错误。文本模型、汉化模型、Python 和云端配置复用绑定当前窗口的选择器，各入口使用自己的扩展名。安装版从空字段取消一次，重新选中 Python 后保存并启动真实汉化任务。[任务回执](../../../../artifacts/local-ai-delivery-20261207/game/local-ai5b/local-ai-translation-receipt.json) |
| 接着翻另一个也叫 Game 的游戏 | 移走旧游戏的原目录后，再选另一个同名游戏，旧脚本误用了前一款的中文副本。现在按来源记录恢复副本与译表，同名私人目录会保留。旧原件离线时从中文副本继续，保留已经翻过的内容，只把本次仍能抽到的待译句交给模型。接回原件还能找到原任务。[旧版失败](../../../../artifacts/local-ai-delivery-20261207/game-output-before.log) · [安装版回归](../../../../artifacts/local-ai-delivery-20261207/deployment/installed-tests.log) · [自选工具包回归](../../../../artifacts/local-ai-delivery-20261207/deployment/external-tests.log) |
| 启动刚汉化的 RPG Maker 游戏 | 使用作者公开的技能树示例，从客户端选目录，运行本机 Sakura 模型。上次中断时已保存 40 条不同于原文的译文，续跑处理其余 703 条。首轮完整结果中，712 条不同于原文的译文写入游戏的 917 处，另外 31 条的模型返回与原文相同。旧报告把这 31 条都称为“空着/被拦”。修正后的报告分别统计同文与缺失响应。对同一位猫耳少女触发对话，画面从「スキルツリーを開くよ。」变为「要打开技能树咯。」，两项选择从「はい／いいえ」变为「是／否」。交付副本包含 246 个图片与音频文件，可整目录移动。[原作](https://github.com/unagiootoro/SkillTreeSample) · [原版画面](../../../../artifacts/local-ai-delivery-20261207/game/original/source-dialogue.png) · [中文版画面](../../../../artifacts/local-ai-delivery-20261207/game/translated/translated-dialogue.png) |
| 保存聊天，稍后单独使用最后一条回复 | 在系统保存框分别把完整聊天和最新回复保存到含中文与空格的目录，重新读取两个 Markdown 文件，完整聊天保留上下文，最新回复只有正文。这个流程沿用原操作，并加入安装版回归。[1.0.12.6 导出回执](../../../../artifacts/local-ai-delivery-20261207/installed-validation-1.0.12.6/continued/export_roundtrip/receipt.json) |

同一款游戏在结果文案修正后从选目录重走了一遍。此前写入的 712 条译文仍在，只对其余 31 条重试。这次任务显示“已写入 0 条译文，覆盖游戏中 0 处。31 条与原文相同。”其中包括“地震”“命中率”等中日同形词。统计区分了模型返回情况，译法是否自然仍需要读上下文。[完整译表统计](../../../../artifacts/local-ai-delivery-20261207/game/translation-statistics.json) · [修正后的真实任务](../../../../artifacts/local-ai-delivery-20261207/game/resume-report-receipt.json)

纸船在 1.0.12.5 成片中能够播放，但同一张蓝底插图有一次在开场就变成了木桌上的写实纸船。从 MP4 自带的工作流查到，首帧节点连对了文件，文件指纹也一致。问题出在用户没插模板、只写动作时，程序仍加上真人实拍、衣料声，漏了模型要求的首帧对齐说明。1.0.12.6 按首帧、尾帧、首尾帧分别组装普通输入，明确设置的风格、声音、配乐和手写模板仍可使用。[修前工作流与首帧](../../../../artifacts/local-ai-delivery-20261207/video/installed/first-frame-forensics.json) · [模型官方关键帧说明](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/docs/VIDEO_PROMPT_WRITING_GUIDE_base_en.md)

固定素材、动作、种子和参数重跑，1.0.12.6 成片内的工作流首行已经正确指向第 0 秒的素材。提示词仍要求“浅色桌面”，开场仍被重绘成写实木桌。修改指令带来的效果和模型是否保住画面分别验收。[同种子修前修后第一帧](../../../../artifacts/local-ai-delivery-20261207/video/installed-1.0.12.6/first-frame-comparison.png) · [提示词、素材指纹与解码数据](../../../../artifacts/local-ai-delivery-20261207/video/installed-1.0.12.6/same-seed-comparison.json)

最后在同一安装版保留图片、模型、种子与参数，将动作描述改为“蓝色水面上的橙色纸船轻轻向右漂动，镜头固定，只有轻微水声。”开场保留了蓝底、折纸造型和构图。完整解码得到 124 帧 H.264 视频，256×256、24 fps、5.167 秒。客户端内置播放器实测前进 614 毫秒。这个结果验证了这张素材和这组提示词。[最终成片](../../../../artifacts/local-ai-delivery-20261207/video/final-paper-boat/local-ai-real-i2v-9ac91794455b.mp4) · [原图与两种动作描述的开场](../../../../artifacts/local-ai-delivery-20261207/video/final-paper-boat/source-and-output.png) · [逐帧解码](../../../../artifacts/local-ai-delivery-20261207/video/final-paper-boat/decode.json)

本机安装版已更新到 **1.0.12.6**。204 项核心测试和 10 项 RPG Maker 汉化回归通过。14 项安装版检查通过 13 项，其中包括全部 8 条工作区流程。退出确认框的原生标题栏配色仍待核实。同一隔离桌面上，1.0.12.4 与 1.0.12.6 在窗口激活、失焦、重新激活三种状态下都只抓到 15 色图像，无法据此判定标题栏颜色。[安装版各项回执](../../../../artifacts/local-ai-delivery-20261207/installed-validation-1.0.12.6/verified-journeys.json) · [当前版本抓取记录](../../../../artifacts/local-ai-delivery-20261207/printwindow-probe/receipt.json) · [旧版本对照](../../../../artifacts/local-ai-delivery-20261207/printwindow-previous4-probe/receipt.json)

## 第三轮，从第一次打开到第一份结果

上一轮“首次启动”检查了安装目录、应用启动和设置入口。这次从空白用户目录打开安装版，实际走完选模型、得到回复、关闭重开和找回对话的路径，另外挑了三个此前没有走完的中断场景。

本机安装版已更新至 **1.0.12.4**。204 项核心测试通过。正式安装目录中完成了开始菜单、首次启动、主题、布局、退出和七条工作区任务的私有桌面回归；安装后的八个主要程序和界面文件与候选包逐项一致。[安装版总回执](../../../../artifacts/local-ai-first-journeys-20261207/installed-validation/installed-6e6ec526530f44bdbc48e6828b68e9b5/receipt.json) · [核心测试](../../../../artifacts/local-ai-first-journeys-20261207/core-final.log) · [安装文件核对](../../../../artifacts/local-ai-first-journeys-20261207/installed-files.json)

| 用户正在做什么 | 实际遇到什么 | 产品改动和复验入口 |
| --- | --- | --- |
| 第一次提问 | 安装包自带推理引擎，模型需另选。旧版在加载设置时就因缺模型而中断。走通启动后，还发现展开模型档案会触发 WinUI 样式错误、关闭窗口。 | 缺模型时仍可写问题、进视频和汉化。发送会打开文本模型设置，可查看下载来源、用系统选择器直接选具体的 GGUF，同一文件夹可放多个模型。取消后问题仍在，导入后回到原草稿。用安装包自带引擎实测“只回复这两个字：春天。”，收到“春天”，重开可找回。[首次使用用例](../tests/WorkspaceWindowProbe/first_question.py) |
| 先改个习惯，再决定要用什么模型 | 修好首次启动后，在空白安装的“通用”里把对话排序改成“最近更新”，点击保存仍会报缺聊天模型。 | 保存偏好与启动模型各自在需要的时机检查文件。验收先保存新排序，重开核对选中值，然后继续完成第一问。[修复前的操作结果](../../../../artifacts/local-ai-first-journeys-20261207/general-before/receipt.json) |
| 写好视频提示词才发现环境缺项 | 旧版只显示缺少 ComfyUI 的错误，用户需要自己猜应去哪里配置。 | 缺所需目录时可从失败处进入视频设置，焦点在选择目录的按钮上。取消和选错目录都能返回；有效目录会保存为当前档案，回到视频页可继续用原提示词。用最小本地环境检查启动与重试，画质、模型权重及完整渲染另行验证。[视频首配用例](../tests/WorkspaceWindowProbe/video_first_setup.py) |
| 搬走旧工作区后继续昨天的工作 | 旧版在解析路径阶段中断，原会话和设置均打不开。 | 原盘接回可重试；移动过文件夹可选它的新位置，选错或取消会保留原路径。也可查看安装版的数据位置并确认切换。重连后能看见搬家前的草稿，重开继续可用。[工作区重连用例](../tests/WorkspaceWindowProbe/workspace_reconnect.py) |
| 已经聊了两轮，想修改第一问 | 在旧版编辑第一问后触发模型启动失败，重开时两轮记录都消失了。 | 生成期间保留原分支，收到新回答后才替换。从失败、生成中关闭、成功三个结局重开，分别核对保存的原问答或新分支。[编辑重生成用例](../tests/WorkspaceWindowProbe/edit_regeneration.py) |

这次由程序驱动真实 Windows 窗口和系统选择器。控件可达、结果落盘和重开可用都能复验。第一次使用的人能否凭文案独立发现这些入口，仍需观察真人操作。

首问使用约 491 MB 的 Qwen2.5 轻量模型。正式安装版从空白配置回答“1 加 1 等于几？”得到“1 加 1 等于 2。”，重开仍可读到原文。另一个要求只回“春天”的题目，候选版有一次答对，正式安装版却回了“春风暖。”。配置流程走通和模型遵循指令是两个可分别复核的结果。[安装版算术问答](../../../../artifacts/local-ai-first-journeys-20261207/first-use-arithmetic/receipt.json) · [安装版格式要求](../../../../artifacts/local-ai-first-journeys-20261207/installed-validation/installed-6e6ec526530f44bdbc48e6828b68e9b5/first_question/receipt.json)

## 第二轮走查与改动

本机已由 1.0.12.2 升级到 1.0.12.3。202 项核心测试通过。使用安装目录中的程序和隔离数据复验，开始菜单、首次启动、外观与设置、宽窄窗口、退出、聊天恢复、汉化队列和视频重连均通过。[安装版总回执](../../../../artifacts/local-ai-product-pass-20261207/installed-validation/installed-0a7b80bd5f934c348fb22b7e6eccea8e/receipt.json) · [核心测试记录](../../../../artifacts/local-ai-product-pass-20261207/core-final.log)

| 用户任务 | 1.0.12.3 的实际改动和验证 |
| --- | --- |
| 明天继续今天写的东西 | 聊天与视频的展开编辑器在正常退出时提交最后一稿。分别验证直接退出、先收起再退出；取消退出仍可接着编辑。只有草稿或附件的聊天也能从“最近”按原会话找回。[恢复用例](../tests/WorkspaceWindowProbe/task_recovery.py) |
| 发不出去，稍后重试 | 提问和附件作为一份提交恢复。如果用户已写下另一份草稿，可打开“输入参数与快捷键”取回具体提交，再切回原来的草稿。通过模拟模型启动失败及两份草稿交换后重开验证。[失败恢复](../tests/WorkspaceWindowProbe/chat_recovery_menu.py) |
| 用两份资料做出能直接交付的结果 | 通过当前窗口的系统选择器加入原安排和修订通知，实跑本地模型，用“更多 → 另存最新回复”写入 Markdown。读回的文件只有正确的时间、地点，原操作说明留在聊天中。完整对话仍可独立导出。资料超过限额时，受影响的文件名随本轮记录保存，可分清单文件限额、上下文部分截断和整份省略。[安装版真实模型任务](../../../../artifacts/local-ai-product-pass-20261207/meeting-installed/meeting.json) · [实际触发单文件限额](../../../../artifacts/local-ai-product-pass-20261207/meeting-read-limit/meeting.json) |
| 阅读并复用带层级的回复 | 有序清单沿用起始编号，子步骤保留层级，列表中的代码、引文、表格及后续段落保留各自形式。回归输入同时检查解析结果和纯文本复制。[阅读回归](../tests/QwenLocalChat.Tests/MarkdownPresentationRegressionTests.cs) |
| A 在汉化，准备 B 和 C | B 可以选目录、编辑、排队、更新或单独取消。队首目录消失会留下失败记录，再轮到 C。完成任务保存结果摘要，裁剪旧任务历史后仍能在原会话找到已有产物。[私有桌面队列演练](../../../../artifacts/local-ai-product-pass-20261207/hanhua-candidate/receipt.json) |
| 把成片移了位置，回来继续用 | 只有原会话记录的文件找不到时才出现“重新定位成片”。选回后恢复预览和位置，重新打开仍有效。取消与空会话均已实测。[成片回执](../../../../artifacts/local-ai-product-pass-20261207/video-candidate/receipt.json) |
| 看懂设置和退出的后果 | 历史轮数与召回数量注明保存后用于后续对话。上下文大小保留重启条件，记忆与日志开关保留即时生效说明，删去重复悬浮说明和展开编辑器中无操作价值的底栏文字。英文窗口的退出正文和模型服务说明已通过实际打开核对。[实窗回执](../../../../artifacts/local-ai-product-pass-20261207/recovery-candidate/receipt.json) |

全文历史搜索、设置搜索、素材版本树和全局任务中心仍属候选。现有证据已能说明用户会丢输入、丢附件或找不回已有成片，尚不能判断搜索索引应纳入哪些内容、跨工作区任务有多常需要同时查看。真实游戏的译文质量、视频模型的生成品质、读屏器和跨屏缩放仍需单独体验。

下一轮如何选任务、观察结果和选用公开 Skill，见[整产品体验评估方法](2026-12-07-product-review-methods.md)。

## 最先处理什么

**先保住用户刚写、刚选的内容，再把已经承诺的操作走通。** 前两项会造成实际返工，第三项关系到汉化能否连续安排工作。优先级依据是操作后果和恢复成本，未采集用户使用频率。

| 优先项 | 操作路径与观察 | 用户可观察的通过条件 |
| --- | --- | --- |
| 正常退出时保留展开编辑器的最后一稿 · 安装版复现 | 对话输入 A，展开后改成 B，直接点窗口关闭并选“仅退出”。重开得到 A。在视频提示词上也是 A。两页若先点“收起”再退出，都得到 B。展开层只在收起或提交时把文字写回，正常退出读取的是下面的编辑框。 | 在聊天和视频分别走两条退出路径，重开都能继续编辑 B。点“取消退出”则仍可在原处编辑。无须再加保存按钮。[编辑与退出逻辑](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L486) · [四组实测](../../../../artifacts/local-ai-experience-audit-20261207/expanded-draft.json) |
| 聊天发送失败后能原样重试 · 安装版复现 | 用一个有文字和附件的临时草稿提交，在测试模型启动失败后，原文字回到了输入框，附件变成零个。磁盘上的原文件仍在。用户直接重新发送，第二次请求就少了参考文件。 | 失败后同时恢复本次文字和附件。若用户已在写下一条，给原请求一个明确的重试入口，保住新草稿。[发送路径](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L1858) · [失败处理](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L2580) · [安装版记录](../../../../artifacts/local-ai-experience-audit-20261207/send-retry.json) |
| 汉化运行期间能够准备下一份任务 · 源码确认 | “新建汉化”提示另一项运行时会排队。A 运行后新建 B，选目录和开始按钮都受整个汉化面板的忙碌状态限制。即使 B 原本有目录，开始仍被禁用。提交逻辑里已有排队分支。 | A 的按钮仍能取消 A，B 能选目录、选择处理方式并加入队列。回到 A 时看得出谁在运行，回到 B 时能看见排位。已有同目录补译选择继续有效。[新建提示](../src/QwenLocalChat.WinUI/MainPage.Navigation.cs#L226) · [提交](../src/QwenLocalChat.WinUI/HanhuaPanel.xaml.cs#L742) · [按钮状态](../src/QwenLocalChat.WinUI/HanhuaPanel.xaml.cs#L1290) |

## 从用户的一次工作往前后看

| 场景 | 当前体验与改进方向 | 实现时的取舍 |
| --- | --- | --- |
| 安装、升级、找回旧数据 | 安装器沿用用户数据，源码版迁移用户也可沿用旧工作区。旧工作区移盘后，原路径不存在会导致初始化报错。可在这一个错误处提供“重新定位旧工作区”和“打开安装版自己的数据”，标出将使用的位置。 | 自动换成空库容易让人误以为记录丢了。普通升级仍应保持安静。[首次使用与升级](windows-installer.md) · [旧路径读取](../src/QwenLocalChat.Core/AppPaths.cs#L221) |
| 首次用某个功能 | 对话需要 GGUF，视频需要工作流和相应组件，图片汉化还需要图像翻译环境。用户第一次进入自己选的工作区时，可直接指出已检测到的第一个缺项，并跳到对应设置。 | 已配置或只使用聊天的人可直接工作。实时区分本机与云端，保留新汉化任务默认引擎和本任务引擎的独立选择。[安装说明](windows-installer.md#第一次使用) · [汉化设置](../src/QwenLocalChat.WinUI/RuntimeSettingsPanel.xaml#L669) |
| 切页、重开、找历史 | 三个工作区按稳定标识找回会话，同名也能区分。聊天草稿与附件会保存，但只有未发送草稿的会话进不了侧栏最近列表。历史搜索可支持片段和日期，命中后回到相应消息。 | 空占位继续过滤，保留置顶和启动页偏好。开始一条新会话与找旧会话应是两个明确的动作。[历史资格](../src/QwenLocalChat.Core/WorkspaceHistoryPolicy.cs) · [草稿持久化](../src/QwenLocalChat.Core/ConversationSessionStore.cs#L116) |
| 带多份资料提问 | 模型上下文不够时按选择顺序装入附件，截断当前文件后，后面的可能完全省略。输入区有读取预估；一份大文档在前、一页关键说明在后，是应优先覆盖的实际场景。 | 在预算不足时指出哪一份未送入，允许用户调整优先顺序。足够容纳时保持普通附件条。[附件拟合](../src/QwenLocalChat.Core/ChatAttachmentContextFitter.cs#L31) |
| 阅读长回复、复用内容 | 嵌套清单在解析后被改为同一类列表项，显示也统一缩进，子条件易被读成并列步骤。整条回复复制为纯文本。值得优先还原层级，再考虑给代码块提供单独复制。 | 现有的字号、阅读宽度、代码换行和宽表横滚可以保留。长回复目录需要用真实长文验证收益，短回复不用常驻工具。[列表解析](../src/QwenLocalChat.Core/MarkdownPresentation.cs#L167) · [阅读呈现](../src/QwenLocalChat.WinUI/MarkdownPresenter.cs#L289) · [复制](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L3345) |
| 改旧提问、清空、删除 | 编辑早期提问会提示删除后续对话，确认重新生成后先保存截断后的记录。清空或删除会话也会立即写入。这几类动作适合提供一次撤销，早期提问另可选“从这里另开对话”。 | 用户接着编辑或换会话时，撤销必须指回原记录。清空会话、删除文件、清理长期记忆各有不同作用范围。[编辑重生成](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L3287) · [清空与删除](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L2662) |
| 一边用软件一边等任务 | 视频队列已有顺序、运行记录和会话归属。同一排队会话重新提交会更新原位置。在其他工作区看一眼“1 个生成中，2 个等待”，点开能回到对应任务，比来回切换省事。 | 有待办时再显示，空闲时收起。保留每项任务各自的阶段，进度不可比时不合成总百分比。[视频队列](../src/QwenLocalChat.Core/VideoJobQueue.cs) · [运行记录](../src/QwenLocalChat.Core/VideoJobRuntimeStore.cs) |
| 整理素材、取回成片、再做一版 | 视频会话保存素材路径和最近成片，移动文件后缺少直接重连入口。如果做“按成片再做一版”，需要保存该次实际使用的参数。此时输入框里可能已经是下一稿。 | 由用户指定搬走的文件，保留原片。老记录只够复制草稿时，按钮应明确写为“复制当前草稿”。[会话保存内容](../src/QwenLocalChat.Core/VideoSession.cs) · [结果定位](../src/QwenLocalChat.WinUI/VideoGenerationPanel.xaml.cs#L1422) |
| 找较久以前的汉化成果 | 会话和运行记录分开保存。只有普通终态记录时，第 21 个任务可挤掉最早记录。有活动或可恢复任务时，保留逻辑会优先照顾这些任务。旧会话仍可选择，重开后“打开结果”却依赖已经被裁掉的任务记录。 | 建议在会话保留最后一次结果位置和最终状态，保留作业明细的数量可独立控制。此处影响的是应用里的入口，磁盘上的成果不因裁剪而删除。[作业保留规则](../src/QwenLocalChat.Core/HanhuaJobStore.cs#L49) · [会话恢复](../src/QwenLocalChat.WinUI/HanhuaPanel.xaml.cs#L387) |
| 导出、交付和故障反馈 | 聊天导出 Markdown 后自动调用资源管理器。即使定位文件失败，最终文案仍写“已在资源管理器中定位”。汉化逐行日志留在内存里，每个会话最多 400 行，重启读到的任务状态和当时的完整过程不同。 | 区分“文件已保存”和“已打开文件位置”。对失败任务可提供一键复制版本、阶段、错误和恢复条件，去掉密钥、提示词和完整私人路径。[导出](../src/QwenLocalChat.WinUI/MainPage.xaml.cs#L3177) · [汉化日志](../src/QwenLocalChat.WinUI/HanhuaPanel.xaml.cs#L1122) |
| 设置、外观和任务模板 | “通用”同页有自动保存项和需点保存的启动选项，当前说明已区分。文本模型页“上下文窗口修改需重启模型”同时出现在分组、卡片和悬浮说明。可以按“回车、模型、输出目录”等用词直达原控件，并就近保留一次生效条件。 | 保留外观按工作区保存的草稿、阅读布局的分级重置、快捷模块的保存与放弃，以及拖动以外的上下移按钮。自动应用模型重启会打断正在做的工作。[文本模型设置](../src/QwenLocalChat.WinUI/RuntimeSettingsPanel.xaml#L375) · [快捷模块](../src/QwenLocalChat.WinUI/StarterSettingsView.xaml.cs#L69) |
| 数据去向和清理 | 聊天会话、附加的 Markdown 日志和可选长期记忆有独立用途。关闭日志仍可恢复聊天会话；清空当前会话也不会清理已经写出的日志或记忆。汉化术语表界面已说明会随任务传给所选本机或云端引擎。 | 在用户清理记录、切云端或复制诊断时说明这一次会影响什么。平时首页无需常驻隐私说明。[聊天与数据说明](../README.md#使用方式) · [任务术语表](../src/QwenLocalChat.WinUI/HanhuaPanel.xaml#L117) |

## 显示、语言与可操作性

- **英文退出框确实混入中文。** 在英文安装版窗口中，标题是 “Exit Local AI”，按钮是 “Cancel”，正文和“仅退出”说明仍为中文。两套静态语言资源的覆盖检查通过；打开对话框时，运行逻辑以中文覆盖了资源值。后续应从真实操作读回最终文案，错误和确认页也纳入抽查。[退出文案来源](../src/QwenLocalChat.Core/AppCloseCoordinator.cs#L31) · [英文窗口记录](../../../../artifacts/local-ai-experience-audit-20261207/english-exit.json)
- **长文本编辑器有一条可直接删减的提示。** 底栏写着“编辑区域会随窗口居中显示”，用户从中得不到操作方式或保存后果。如果收窄窗口，应优先把这一行空间留给“收起”和“发送”。导航快捷键的悬浮提示、图标导航的可访问名称、历史标题截断时的完整名称则各有用途。[展开编辑器底栏](../src/QwenLocalChat.WinUI/MainPage.xaml#L554) · [侧栏布局](../src/QwenLocalChat.WinUI/MainPage.Navigation.cs#L21)
- **窄窗已有值得保留的做法。** 本轮从普通、最大化、还原、宽屏两种阅读宽度以及窄窗进入全部七个设置页，项目现有布局检查通过。英文标签较长时会改用页选择器；快捷模块除了拖动还有上下移动操作。视觉抽看了普通窗通用页与快捷模块页。布局通过只代表所测控件与几何关系。[七页实窗记录](../../../../artifacts/local-ai-experience-audit-20261207/settings-layout/receipt.json) · [英文窄窗选择器](../src/QwenLocalChat.WinUI/RuntimeSettingsPanel.xaml.cs#L261)
- **需要单独体验的情形。** 输入区持续生成时，边向上读边收到新文字；纯键盘从输入框到旧消息的编辑、复制，再返回原处；读屏能否听到失败与完成；高对比度和大字号下能否辨认焦点、读完两行以上的错误；双屏不同缩放时是否保持布局。项目有键盘调整卡片高度等支持。可用同一份长回复、长路径和失败消息逐项复验，自动化几何与静态资源检查都无法代替这些观察。[状态区](../src/QwenLocalChat.WinUI/MainPage.xaml#L284) · [状态文字行数](../src/QwenLocalChat.WinUI/App.xaml#L443) · [键盘调整高度](../src/QwenLocalChat.WinUI/WorkspaceResizeBar.xaml.cs#L35)

## 成熟软件参考与采用条件

| 参考入口 | 在 Local AI 值得借的部分 | 暂缓的复杂度 |
| --- | --- | --- |
| [Blender 工作恢复](https://docs.blender.org/manual/en/latest/troubleshooting/recover.html)、[Obsidian 快速切换](https://help.obsidian.md/plugins/quick-switcher) | 让已经写过的东西可恢复、可找到；恢复时带回用户看到的最后一稿。 | 自动恢复所有任务并占用显存，为每次输入建立版本树。 |
| [Premiere 素材重连](https://helpx.adobe.com/premiere/desktop/organize-media/file-organization/locate-and-link-offline-files.html)、[Lightroom 虚拟副本](https://helpx.adobe.com/lightroom-classic/desktop/manage-catalogs-and-files/photos.html) | 文件搬家后原位重连，用同一份素材试不同参数。 | 全盘按同名文件自动绑定，为每版复制大素材。 |
| [Adobe Media Encoder 队列](https://helpx.adobe.com/media-encoder/desktop/encoding-and-exporting/encode-export-video-audio.html)、[OBS 快速入门](https://obsproject.com/kb/Quick-Start-Guide) | 等待、运行、失败分别可辨；根据用户现在要做的事准备环境。 | 空闲时常驻任务中心，启动时要求三个工作区一次配齐。 |
| [VS Code 设置](https://code.visualstudio.com/docs/configure/settings)、[VS Code 辅助功能](https://code.visualstudio.com/docs/configure/accessibility/accessibility) | 按词找到原设置，键盘可达，有意义的任务状态才播报。 | 增加高级搜索语法，对流式输出逐字播报。 |
| [memoQ 质量检查](https://docs.memoq.com/12-0/en/Workspace/edit-qa-settings.html)、[Firefox 排障信息](https://support.mozilla.org/en-US/kb/use-troubleshooting-information-page-fix-firefox) | 本任务的术语冲突注明两处行号，允许继续；失败时提供恰好够用的诊断摘要。 | 跨游戏强制统一术语、常驻诊断面板、自动上传日志。 |

## 首轮盘点的证据边界

读取了当前工作树的实现、项目使用说明与验收入口，并在本机安装版 1.0.12.2 的私有桌面和临时数据目录做上述实测。真实模型的生成质量和速度、云端服务、真实游戏全流程、物理鼠标拖动、读屏器及跨屏缩放未在此轮运行。正式安装和升级路径按源码与项目文档盘点。没有产品代码改动。
