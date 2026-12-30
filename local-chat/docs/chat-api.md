# 在 Local AI 中使用 API 服务

## 给不同工作区添加连接

从当前稿的模型菜单打开「管理 API 连接」，也可以打开设置，在对应模块点「API 连接」。先按服务商控制台核对地区、地址、模型和权限，再填密钥。生图、视频、汉化可以「保存并选用」或「仅保存」。从其他工作区进设置时只保存，回到目标稿再选。对话的用法见[第一次设置](#第一次设置)。

| 工作区 | 可用的接口 | 发给服务商的内容 |
| --- | --- | --- |
| 对话 | [文字接口与预设](#预设和参数) | 当前输入和允许的近期问答。切换模型会改变可延续的上下文 |
| 生图 | [OpenAI Images 生成](https://developers.openai.com/api/reference/resources/images/methods/generate)和[编辑](https://developers.openai.com/api/reference/resources/images/methods/edit)，要求返回 `data[0].b64_json` 格式的 PNG | 提示词、画幅、模型和本次选择的原画或参考图。每张独立请求，最多四张参考图，合计不超过 50 MB。局部保护、步数、CFG 和种子留在本机 |
| 视频 | [百炼万相 3.0](https://help.aliyun.com/zh/model-studio/wan3-video-generation-api-reference)，手填模型 ID | 单镜头文字、声音开关、时长、档位、比例和种子。可用首帧、首尾帧或最多十张参考图。音频、视频参考和本机分镜流程请切回本机 |
| 汉化 | [Qwen-MT](https://help.aliyun.com/zh/model-studio/qwen-mt-api) 或支持按要求返回译文列表的 Chat Completions | 分批发送提取的文字和相关术语。游戏文件和原图留在本机。提取、嵌字和游戏适配仍需相应的本机工具 |

例如，生图可填 `https://api.openai.com/v1`，再从可用列表选择图片模型。百炼北京工作空间的视频地址格式是 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1`，Qwen-MT 地址以 `/compatible-mode/v1` 结束。请替换工作空间 ID，并使用同地区的密钥。模型目录有时不完整，能列出名称也不保证账户有生成权限。不要把密钥写进网址、服务名或模型 ID。

四个工作区分别保存连接。一个服务内可添加多个模型，服务地址、协议和密钥修改后，同一服务的其他模型也会受影响。新连接按当前 Windows 账户加密保存，迁移到另一账户要重新输入。汉化原有的云端 JSON 保持独立，选用新连接无需写入该 JSON。任务使用随应用提供的兼容脚本，不会替换自选工具目录。

### 继续、停止和恢复

- 从「最近」打开原稿可直接修改。「接着聊」复制会话和草稿，「接着拍」取已选成片的末帧，只有草稿时沿用草稿，「接着译」沿用原件、类别与术语，「接着画」沿用选定的原画或素材。新稿不自动提交。跨稿使用服务前核对当前连接。
- 生图、视频和汉化在发送前显示目标与发送范围。获取模型列表会携带该服务的密钥访问目录。确认生成、翻译或试发前先核对服务商的计费与留存规则。停止等待后，服务商仍可能完成任务并计费。
- 视频草稿切到 API 后，宽高用作参考，画幅旁标出实际提交的档位和比例。例如，512 × 288 的本机草稿会显示并提交 480P、16:9。成片显示实际尺寸。步数、LoRA 和本机工作流不随请求发送，切回本机可沿用原设置。
- 汉化任务同名时，最近记录和「接着译」会优先显示能区分来源的目录。悬停可看完整路径，也可用原路径搜索。遇到文件占用时，先核对最近记录，待占用解除后再新建草稿。
- 视频首帧、尾帧和参考图只发送 JPEG 副本，按照片方向摆正，透明处铺白，原件保留。每边 240–8000 像素，长宽比不超过 8，每张不超过 20 MB，发送图片合计不超过 45 MB。开启随机种子时，固定值可留待以后使用。发送前的确认框会标明本次用哪种种子。
- 视频收到任务编号后，可以在原稿「查询任务」取回结果。查询不会重新生成。若没有收到编号，先在服务商处核对。结束跟踪会移除本机查询入口，远端任务和费用不受影响。保留需要的结果后再结束跟踪、换地址或删除服务。
- 删除当前稿选用的模型或整项服务后，本稿切回本机。其他稿保留原记录，若连接已失效，需要重新选择。服务同名也不会自动改投。删除本机连接不会撤销服务商的密钥。

## 第一次设置

1. 打开「对话 → … → API 连接」，或「设置 → 文本模型 → API 连接」。已有服务时点「添加服务」。给服务起一个容易区分的名字，例如“工作账号”和“个人账号”。
2. 选择与服务端匹配的预设。核对主机、地区和接口版本，填入 API Key，只填密钥本身，不加 `Bearer`。点「测试连接并获取模型」，筛选后从列表中选一个模型，也可直接填写控制台给出的模型 ID。地址和名称都可能显示在界面上，请勿在其中填写密钥。
3. 点「保存并用于此对话」。保存和切换本身都不发送请求。切换会保留输入框里的草稿。核对模型栏中的服务、模型和草稿，再点「发给 API」或使用发送快捷键（默认 Enter，可改用 Ctrl+Enter）。续写也会向当前连接发送请求。服务方可能按用量收费、留存请求，具体以账户约定为准。

**一把密钥用多个模型**时，先选「已存服务」，点「添加模型」。从目录选择或手填新模型 ID，再填需要的参数，密钥沿用原服务。同一服务不重复保存同一个 ID。若在同一网站使用两把密钥，请分别「添加服务」。直接改现有服务的地址、协议或密钥会影响它的全部模型。

**切换已有连接**时，右键输入框旁的模型按钮，选择带有服务序号、名称、模型和主机的行。选择只作用于当前对话。也可在设置里依次选中服务和模型再保存。新对话仍用本机。「切回本机」保留已存服务。若连接表单有未保存的修改，程序会保留当前选择和填写内容，请先保存或点「放弃更改」，再切回本机。选择「取消」关闭表单，保留已保存的选择。切换目标前可用「放弃更改」清掉未保存的表单和临时密钥。

## 测试连接与选择模型

**只想取列表**时，先选服务、核对地址，再填密钥。已保存的服务如未改地址和协议，可留空沿用。「模型 ID」可以先不填。点「测试连接并获取模型」，程序会带上此服务的密钥读取目录，并自动翻页。不会发起模型推理。服务只提供公开目录时，即使取得了列表，也不能据此确认密钥有效、余额充足或有权调用某个模型。

- 在「筛选模型」输入 ID 的一部分，展开「服务商模型列表」并选择，才会填入 ID。清空筛选不会清掉已填的 ID。若想保留原模型，请用「添加模型」打开空表单。已经在原模型上选了另一个 ID 时，先点「放弃更改」，再点「添加模型」。直接修改原模型的 ID 后，保存按钮上方会提醒你将替换原模型。若这个 ID 已经存过，放弃更改后从「已存模型」中选择。
- 同一服务用已存密钥取得完整列表后，在「已存模型」间切换、放弃修改或点「添加模型」，都会保留列表和筛选。切换时会清除上次的目录选中项和试发确认，不会再次请求列表。
- 目录返回空、只拿到部分、认证被拒或网关没有列表接口时，仍可按控制台手填。遇到 401 或 403 先核对地区、地址、协议和密钥权限。Azure 请核对部署名称。收到列表不会更改当前对话、保存设置或自动发消息。
- 只在点按钮时读取目录。等待时可继续填模型 ID、输出上限和温度，列表到达时会保留手填内容。试发前改动这些参数，需要重新确认。改密钥、地址或协议，切换服务和关闭编辑器后，之前的列表失效。点「停止测试」可停止等待。已经到达服务商的请求可能继续处理或计费。

**要确认某个模型确实能回复**时，填好或选中 ID，点「测试模型…」。核对服务序号、主机、密钥来源、模型和费用提示，可直接取消。只有点「发送测试消息」才会发出一条固定的 `Reply only with OK.`，不附带对话、草稿、记忆或文件。使用表单里的参数，最多请求 128 个输出词元，填写更小的上限则沿用小值。服务商可能计费。收到有效文字回复才显示测试成功，程序不展示或保存回复。部分推理模型可能因输出上限较小而未给出正文。确认能用后，仍需点「保存并用于此对话」。

### 模型目录范围

服务目录只按明确的能力字段排除不支持文本输出的项目。缺少此类字段的项目保留原 ID。同一 ID 只显示一次，区分大小写。列表只留在本次表单中。一次最多读取 20 页、10,000 个唯一 ID，单页上限 8 MiB，合计上限 24 MiB，目录请求共用 20 秒。超过页数或记录数会提示列表不完整。读取失败、响应过大或格式不符时可手填。

| 服务 | 读取方式及限制 |
|---|---|
| [OpenAI](https://developers.openai.com/api/reference/resources/models/methods/list/)、[DeepSeek](https://api-docs.deepseek.com/api/list-models) 和兼容网关 | 保留原地址前缀，读取 `/models` 的 `data[].id`。自定义网关仍用所选协议的鉴权头。 |
| [Claude](https://platform.claude.com/docs/en/api/models/list) 与 [Gemini](https://aistudio.google.com/api-reference/models/list-models) | 分别使用 `after_id` 和 `pageToken`。Gemini 从资源名去掉 `models/`，保留可用 `generateContent` 的项目。 |
| [Azure OpenAI v1](https://learn.microsoft.com/en-us/rest/api/microsoft-foundry/azureopenai/models) | 可列出的模型名称可能与资源中实际部署名称不同。 |
| [OpenRouter](https://www.openrouter.ai/docs/api/api-reference/models/list-models-filtered-by-user-provider-preferences-privacy-settings-and-guardrails) 与 [Grok Responses](https://docs.grok.com/developers/rest-api-reference/inference/models) | 标准地址分别读取按账号筛选的 `/api/v1/models/user` 和语言模型 `/v1/language-models`。 |
| [百炼](https://help.aliyun.com/zh/model-studio/list-models) | 在识别到的[官方兼容地址](https://help.aliyun.com/zh/model-studio/base-url)上，同一主机读取 `/api/v1/models`，按文本生成能力筛选并按页码翻页。公共域名和具体账号是否能访问该接口以实际回执为准。 |

不跟随重定向，不猜测另一台服务器替代当前地址，也不会在获取目录失败后自动试发。

## 预设和参数

地址可修改，服务按所选协议组装请求。HTTPS 地址不包含用户名、密码、查询参数或 `#` 片段。HTTP 仅支持本机的 `127.0.0.1`、`[::1]` 或 `localhost`。自定义网关请保留所需版本路径。接受完整的 Chat、Messages、Responses 接口地址或可补后缀的基地址。

| 预设 | 密钥放置位置 | 路径与输出上限 |
|---|---|---|
| 自定义 Chat（Bearer）及下列兼容预设 | `Authorization: Bearer …` | `/chat/completions`，`max_tokens` |
| [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create/) | `Authorization: Bearer …` | `/chat/completions`，`max_completion_tokens` |
| [OpenAI Responses](https://developers.openai.com/api/reference/resources/responses/methods/create/) 和 [xAI Grok Responses](https://docs.grok.com/developers/model-capabilities/text/generate-text) | `Authorization: Bearer …` | `/responses`，发送 `input`、`store=false`，上限为 `max_output_tokens` |
| [Anthropic Claude Messages](https://platform.claude.com/docs/en/api/messages/create) | `x-api-key`，另发 `anthropic-version: 2023-06-01` | `/messages`，`max_tokens` 必填，留空时客户端填 4096 |
| [Google Gemini](https://ai.google.dev/api/generate-content) | [`x-goog-api-key`](https://ai.google.dev/gemini-api/docs/api-key) | 填含版本的基地址，模型 ID 单独填。请求走 `generateContent` 或 `streamGenerateContent`，输出上限为 `generationConfig.maxOutputTokens` |
| [Azure OpenAI v1](https://learn.microsoft.com/en-us/azure/ai-foundry/openai/latest) | `api-key` | 填资源地址或含 `/openai/v1` 的基地址，模型填部署名称。走 `/chat/completions`，`max_completion_tokens` |
| 自定义 Chat（x-api-key） | `x-api-key` | 保留 Chat 请求体和 `max_tokens`，适用于要求此请求头的兼容网关 |

兼容预设包括 [DeepSeek](https://api-docs.deepseek.com/)、[Kimi 中国大陆](https://platform.kimi.com/docs/get-api-key)、[Kimi 国际](https://platform.moonshot.ai/docs/guide/start-using-kimi-api)、[通义千问](https://help.aliyun.com/zh/model-studio/base-url)、[智谱 GLM](https://docs.bigmodel.cn/cn/api/introduction)、[硅基流动](https://docs.siliconflow.cn/docs/api/chat-completions-post) 和 [OpenRouter](https://www.openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion)。Kimi 按账号所在站点选择。通义千问预填百炼北京公共地址，使用专属业务空间或其他地域时，改成该空间的兼容地址。填错地址可能把密钥交给错误的服务，请在输入密钥前再次核对。

每个模型独立设置最大输出、温度和流式收取。最大输出用正整数。温度范围为 0 至 2，Claude 上限为 1。除上表所列的 Claude 默认输出上限外，留空即不传相应字段。部分模型对温度有额外限制，遇到参数错误先留空。流式可跟随本机聊天设置或单独开启、关闭。不支持 OAuth 登录、工具调用、附件或任意额外请求头。预设不代表账号有权使用特定模型。

## 旧会话和密钥

- 仅发送本次输入和当前对话在同一连接上的近期连续文字问答。若先问 A，再问 B，切回 A 不会把中间 B 的回答带过去。对话指令、本机记忆、项目约定、引用和附件不发给 API。回复保存在本机会话中，日志沿用原开关。聊天连接与汉化服务独立。
- 手动改过的回答只保存在本机。追问时，程序从最近一轮往前取上下文，遇到改过的回答就停，这一轮和更早的问答都不会发送。完全撤销改稿后，原问答可按原连接继续使用。想让服务处理改稿，请把要发送的文字贴到输入框再发送。
- 密钥与配置保存在工作区的 `local-chat/data/chat-api.bin`，由当前 Windows 用户的系统保护机制加密。程序不显示原密钥。地址和协议未变时，密钥留空表示沿用。改协议或地址后须重新输入密钥。服务改名保留原问答归属。
- 修改密钥、地址或协议后，该服务所有模型都开启新的问答范围。修改某个模型的 ID、输出上限、温度或流式设置只影响这个模型。保存和切换成功后，本对话使用选中的模型，其他受影响的对话需要重新选择，历史仍可查看。正在回复或排队时，先等请求完成，或停止回复、取消排队。原连接失效时请重新选择，程序不会自动改投同名模型。
- 出现「连接可用，但此对话未切换」时，服务已存好，当前对话的选择没有写入。恢复会话文件的写入权限后，核对已选项再点「保存并用于此对话」，无需新建或重填密钥。若取消，原连接仍有效时，下一问仍会发给原连接。发送前请核对模型栏。
- 「删除模型」只移除该项。最后一个模型请选「删除服务」，确认后该服务的全部模型和密钥一并移除，对话保留。删除当前使用的连接后，本对话切回本机。其他使用它的对话需要重新选择，即使重新添加同名服务或模型也一样。若同一密钥保存在其他服务或历史备份中，那些副本不受影响。要彻底停用密钥，请在服务商控制台撤销。
- 1.0.14.107 的单连接可继续使用。仅查看、取消或使用原配置不会改写旧文件。首次实际修改后采用新版格式。回到旧版前先另存当前工作区，然后在原 Windows 用户下成套恢复升级前的工作区和应用程序，避免只换程序或单独覆盖会话文件。
