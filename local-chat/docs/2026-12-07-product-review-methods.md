# Local AI 如何做整产品体验评估

2026-12-07。给 Local AI 做整轮评估时，建议从一件用户想完成的事开始，走到产物真的能用，再回头看哪一步值得改。用体验蜂巢拓宽观察角度，用端到端任务走查取得证据。公开 Skill 中，最贴近流程评审的是 mblode 的 `product-design`，最方便评显示的是 Anthropic 的 `design-critique`。以下选型基于作者发布的说明，未安装第三方 Skill。

## 哪套方法回答哪个问题

借鉴成熟产品的具体操作时，先在同一个任务里看它。记下鼠标移入前的画面、移入哪个对象后出现什么、指向图标时的提示，以及点击后的反馈。再换一条内容、把首尾滚出视口、用键盘走一遍。参考资料没有展示的状态要标明来源；用户观察、运行画面、已安装客户端的实现和通用设计建议可以分别核对。

把观察变成一项在旧版上会失败的动作。例如在两条回复间停在较早一条的中段，首尾都不在屏内，取走这条内容，再换到提问。让另一人从正常入口执行，既核对取到的文字，也看入口是否属于眼前这条消息、能否指到、反馈后阅读位置是否保持。附件、成片和任务日志先确定所指文件或任务，再选择适合它的操作方式。[聊天与三个相邻场景的走查](2026-12-07-product-experience-audit.md)

| 需要判断 | 适合借用的成熟方法 | 在 Local AI 里的用法与边界 |
| --- | --- | --- |
| 还有哪些值得改善的方面 | Peter Morville 的体验蜂巢从七面观察产品，包括有用、易用、令人愿意用、找得到、不同能力的人用得了、可信、有价值。作者提出应按使用情境取舍各面的重要性。[作者原文](https://semanticstudios.com/user_experience_design/) | 例如用户想拿到能继续编辑的译文。“汉化完成”解决了机器处理的问题，还要看结果找不找得到、能否交给别人、是否值得花这个时间。七个角度可帮助发问，实际观察才决定产品表现。 |
| 功能和流程能不能完成整件事 | GOV.UK 按用户的完整问题组织服务；NN/g 的认知走查逐步追问，用户会不会想到这一步、找不找得到入口、能否把入口和目的联系起来、操作后能否理解反馈。[GOV.UK 完整用户任务](https://www.gov.uk/service-manual/service-standard/point-2-solve-a-whole-problem) · [NN/g 认知走查](https://www.nngroup.com/articles/cognitive-walkthroughs/) | 把安装、设置、工作区、磁盘文件和下次打开串起来。熟手再做一遍可观察是否被重复说明打断。拿不准新用户会怎样理解时，用一个贴近实际的目标请目标用户尝试，题目不透露按钮名。[GOV.UK 可用性测试](https://www.gov.uk/service-manual/user-research/using-moderated-usability-testing) |
| 显示是否清楚、引导加得值不值 | NN/g 的可用性原则同时重视状态可见、错误预防、可识别性和视觉精简。[十大可用性原则](https://www.nngroup.com/articles/ten-usability-heuristics/) | 比较同一消息出现的对象、时机和作用。宽窗名称清晰且快捷键已有发现途径，多一份相同提示会占空间。窄窗只剩图标，悬浮名称承担识别作用；键盘焦点、读屏名称也分别要验。 |
| 等得起吗、算得对吗、失败后工作还在吗 | ISO/IEC 25010:2023 提供九类产品质量特性，供指定、测量和评价产品质量。此处采用公开摘要作覆盖范围参考。[ISO 标准说明](https://www.iso.org/standard/78176.html) | 按任务挑相关项。例如视频记录首次出现进度的时间、取消后资源是否释放；聊天比对输入和导出文件里的关键事实；重开检查资料、参数与成品是否归回原任务。 |
| 改完对用户有什么好处 | Google HEART 提供把产品目标映射到可观察指标的方法。[Google 原始论文](https://research.google/pubs/measuring-the-user-experience-on-a-large-scale-user-centered-metrics-for-web-applications/) | 本地少量受控样本也可比较“重试是否还要重新选文件”“能否在不翻旧会话的情况下拿回成品”。记录前后结果和使用条件，频率未知就保留未知。 |

## 可直接参考的公开 Skill

| 入口 | 输入和实际产出 | 适用取舍 |
| --- | --- | --- |
| [mblode · product-design](https://github.com/mblode/agent-skills/blob/main/skills/product-design/SKILL.md) | 输入已有流程、界面或需求。评审模式检查每个动作影响谁、会改变什么、能否撤销；异常模式还看中断、失败、过期及恢复。各模式引用同目录下的相应规则。 | 首选来审聊天重试、汉化排队、关闭程序后继续工作。作者明确把功能是否值得投入及实装后的视觉验收交给其他方法。 |
| [Anthropic · design-critique](https://github.com/anthropics/knowledge-work-plugins/blob/main/design/skills/design-critique/SKILL.md) | 输入截图、Figma 或界面描述，结合目标用户和设计阶段，检查第一眼看到什么、能否操作、视觉层级、一致性和可访问性，也记录做得好的点。 | 适合比较两个界面版本，或者找重复引导。一次截图能证明当时显示的文字，草稿能否保住则须实际关闭再打开。 |
| [Paweł Huryn · opportunity-solution-tree](https://github.com/phuryn/pm-skills/blob/main/pm-product-discovery/skills/opportunity-solution-tree/SKILL.md) | 输入期望达成的结果及已有反馈或研究，整理用户困难、可能做法与验证实验。 | 适合在“是不是该做新功能”上拿不定主意时用。先核对用户原来怎样绕过困难；没有访谈或使用数据时，不给需求编造满意度和频率。 |

界面出现极长文件名、空列表、放大字号或窄窗口时，还可借同一作者的 `ui-design` 中的压力测试想法。该 Skill 面向 React、Next 和 Tailwind。Local AI 的原生窗口使用现有 WinUI 私有桌面验收；要核对系统实际暴露的控件名、焦点和 Tab 顺序，可参考 Microsoft 的 Windows 工具。[ui-design 原文](https://github.com/mblode/agent-skills/blob/main/skills/ui-design/SKILL.md) · [Accessibility Insights for Windows](https://accessibilityinsights.io/docs/windows/overview/) · [项目验收入口](workspace-ui-sop.md)

## 用本项目已有证据检验方法

| 同一个评审员该看什么 | 上轮证据给出的决策 |
| --- | --- |
| 对象和状态。失败后能否用同一批输入重试？ | 测试草稿含一个附件。失败后原文件还在、文字回来了，草稿附件数为零。建议恢复附件或保留可重试的原请求。多加一句“请重试”依然会把空附件请求发出去。[重试回执](../../../../artifacts/local-ai-experience-audit-20261207/send-retry.json) |
| 完整路径。正常退出后能否继续最后一稿？ | 聊天和视频各有两组对照。先收起再退出能保住新稿，直接退出只剩旧稿。应补齐保存路径。无需训练用户每次先点“收起”。[草稿回执](../../../../artifacts/local-ai-experience-audit-20261207/expanded-draft.json) |
| 呈现和理解。最终给用户看的文字是否一致？ | 英文界面的退出标题和取消按钮是英文，正文和模型驻留说明是中文。应以打开后的对话框核对。至于用户能否理解两种退出结果，需要另外观察用户选择。[英文退出框回执](../../../../artifacts/local-ai-experience-audit-20261207/english-exit.json) |

## 下一轮可用的一道开放题

**任务**　给试用者一份旧活动安排和一份修订通知。请他只用本机资料，做出一份可以直接发给同事的最终安排，并保存到他明天还找得到的位置。预先在修订通知中改一处时间、保留一个不变的地点，作为核对依据。题目不指定工作区、附件顺序或导出方式。

**观察**　用户最先去哪里，如何确认两份材料都用上了，等待时知道什么，最后把哪个文件当成成品。打开成品核对新时间、旧地点、可读格式，以及有没有把给模型的操作说明混进交付内容。若时间错了，要区分资料未送入、模型取错版本、导出内容变化这几种原因，再决定改输入提示、模型处理或导出。

**决策**　若用户一次完成且结果正确，记录已经顺畅的路径。若结果正确但找文件绕了几次，优先改善交付入口。若用户根本拿错版本，应先解决结果可信度。

**第二轮实做**　用同一组旧通知和修订通知运行真实本机模型。旧版已经能找对时间与地点。候选版从系统选择器加入两份资料，生成后另存最新回复，再打开文件核对。该演练验证数据和入口，首次使用者能否独立找到入口仍要通过用户观察。[实际结果与取舍](2026-12-07-product-experience-audit.md#第二轮走查与改动)

完整盘点还应轮换不同目标，包括第一次配置、重复工作、出错后恢复、再次找到成果。大改动和新增功能先看实际需要；可复现的数据损失与主流程中断优先。每条建议写清谁在什么情境下受影响、已看到什么、改后用什么结果判定变好，并留一项做得好的行为作对照。[Local AI 上轮盘点](2026-12-07-product-experience-audit.md)
