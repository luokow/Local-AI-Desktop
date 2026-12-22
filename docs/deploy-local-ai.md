# 从源码部署 Local AI 客户端

使用 Windows 安装包，请先看[安装版说明](../local-chat/docs/windows-installer.md)。下面的硬件和工具要求用于从源码构建当前分支的客户端。

这份说明给第一次克隆仓库的人。做完后应能打开 WinUI 客户端、加载本机 GGUF、在回环地址上聊天。  
GGUF 权重、`llama-server` 和运行数据不入库，必须按下面步骤放到仓库旁边的固定目录。

官方上游：

- 推理： [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp)（Windows x64 CUDA 12 发行包）
- 聊天权重： [HauhauCS/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive](https://huggingface.co/HauhauCS/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive)（Apache-2.0）
- 汉化填字权重： [SakuraLLM/Sakura-GalTransl-7B-v3.7](https://huggingface.co/SakuraLLM/Sakura-GalTransl-7B-v3.7)（CC-BY-NC-SA-4.0，禁止商用）

不要用 Ollama（默认 `11434`）。客户端只连 `127.0.0.1:18135`。

## 1. 机器要求

| 项 | 聊天可用 | 说明 |
|---|---|---|
| 系统 | Windows 11，SDK `10.0.26100` | WinUI 目标框架 `net10.0-windows10.0.26100.0` |
| GPU | NVIDIA，CUDA 12 | 显存按你选的 GGUF 和上下文来；不够就在设置里降低 `context_size` / `parallel_slots`，或换更小量化 |
| 磁盘 | 聊天 GGUF 约 5.3 GiB；加填字再约 5.8 GiB | 不含 ComfyUI 视频权重 |
| 开发 | [.NET 10 SDK](https://dotnet.microsoft.com/download/dotnet/10.0)、Windows 开发人员模式 | 用于 `deploy-winui.ps1` 注册 loose AppX |

聊天、填字、漫画 OCR/嵌字、视频各自会占 GPU。设置里默认开启互斥，也可关掉。

## 2. 仓库里有什么、没有什么

克隆后应看到 `local-chat/`、`scripts/`、`runtime/*.example.json`、`hanhua/`。  
**不会**出现：

- `models/*.gguf`
- `llama/bin/llama-server.exe`
- `runtime/model-service.json`、`runtime/model-profiles.json`（本机生成）
- `local-chat/data/` 聊天记录

客户端靠相对路径找项目根：必须存在名为 `local-chat` 的目录，并且**上一级有 `llama` 目录**（哪怕先建空目录）。

建议布局：

```
Local-AI-Desktop/
  local-chat/          ← 源码与 deploy-winui.ps1
  llama/bin/           ← 解压 llama.cpp CUDA 包，这里要有 llama-server.exe
  models/              ← GGUF
  runtime/             ← 配置（由示例复制）
  scripts/
  hanhua/              ← 可选，汉化页 Python 脚本
```

## 3. 克隆并生成配置

```powershell
git clone https://github.com/luokow/Local-AI-Desktop.git
cd Local-AI-Desktop
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\bootstrap-local-ai.ps1
```

脚本会：

1. 创建 `llama\bin`、`models`、`runtime\locks`、`runtime\logs`
2. 若尚不存在，把示例复制为：
   - `runtime\model-service.json`
   - `runtime\model-profiles.json`
   - `runtime\video-model-profiles.json`
3. 检查 `llama-server.exe` 和聊天 GGUF 是否已就位

已有本机配置时不会覆盖。

系统 HTTP 代理会劫持 `127.0.0.1`。本机进程应设：

```powershell
$env:NO_PROXY = '127.0.0.1,localhost'
```

## 4. 下载 llama.cpp

1. 打开 [llama.cpp Releases](https://github.com/ggml-org/llama.cpp/releases)
2. 下载 **Windows x64 (CUDA 12)** 的 zip（资源名类似 `llama-bXXXX-bin-win-cuda-12.4-x64.zip`）
3. 解压到 `llama\bin`，保证存在：

```
llama\bin\llama-server.exe
llama\bin\ggml-cuda.dll
```

本仓库验证过的构建是 **b10208**。Qwen3.5 架构需要能识别 `qwen35` 的 llama.cpp；过旧的构建会报 `unknown model architecture`。CUDA 12 与发行包自带的 `cublas`/`cudart` DLL 放在同一目录即可，不必另装完整 CUDA Toolkit。

不要把 CPU 包或 Vulkan 包当成 GPU 聊天后端。

## 5. 下载模型

### 聊天（必做）

| | |
|---|---|
| 用途 | Local AI 聊天页 |
| Hugging Face | [HauhauCS/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive](https://huggingface.co/HauhauCS/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive) |
| 文件 | `Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf` |
| 体积 | 5 627 044 224 字节（约 5.24 GiB） |
| SHA-256 | `2CA636D9E81D3D23CA9B60C234FE185D30EC082EEBA69CE770FDB0C76559A4F5` |
| 许可 | Apache-2.0 |
| 放到 | `models\Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf` |
| 档案 id | `qwen-local` |
| API 别名 | `qwen3.5:9b-uncensored-local` |
| 示例档案 | 见 `runtime/model-profiles.example.json`（上下文、GPU 层、并发可在设置里改） |

下载示例：

```powershell
curl.exe -L --fail --retry 5 -o models\Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf `
  "https://huggingface.co/HauhauCS/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive/resolve/main/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf"
Get-FileHash models\Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf -Algorithm SHA256
```

也可用 `huggingface-cli download`。校验必须与上表 SHA-256 一致。同一 Hugging Face 仓库还有 Q6_K、Q8_0 等量化，换文件后改档案里的 `model_path`。聊天默认不加载 `mmproj`。上下文和并发在设置里改，保存后重启模型。

#### 本机 Prism 27B 档案

仓库示例采用标准 llama.cpp 和上表的 9B 模型，配置为 32768 上下文、单并发。本机已有一套可选档案，使用 Prism 的 `llama-prism/bin/llama-server.exe` 和 `Ternary-Bonsai-2-27B-Abliterated-PTQ1_0.gguf`，配置为 8192 上下文、单并发。两档复用同一个回环端口 `127.0.0.1:18135`。Prism 二进制与 GGUF 由本机单独管理，bootstrap 只初始化标准档案。

客户端读取 `runtime/model-profiles.json`。启用 MemOS 共用文本服务时，也要核对 `runtime/model-service.json` 的服务程序、端口和模型别名与当前档案一致。更换档案后，用 `/health` 和 `/v1/models` 确认服务状态和实际加载的模型。

比较速度时逐个运行两档，使用同一批提示、8192 上下文、单并发、相同生成长度及推理模式。分别记录首次请求和预热后的首字延迟、生成速度、峰值显存。切换到视频时另外记录聊天资源释放时间和视频后端就绪时间。

### 汉化填字（可选）

| | |
|---|---|
| 用途 | 游戏/图字填字，**不要**拿来当聊天模型 |
| Hugging Face | [SakuraLLM/Sakura-GalTransl-7B-v3.7](https://huggingface.co/SakuraLLM/Sakura-GalTransl-7B-v3.7) |
| 文件 | `Sakura-Galtransl-7B-v3.7.gguf`（官方说明：无后缀 = Q6_K） |
| 体积 | 6 254 196 608 字节 |
| SHA-256 | `E1AE01B1735CFDCD00A3C7E2E5E06FF3A2756CC0D7592F4B4F5945638A8629F2` |
| 许可 | CC-BY-NC-SA-4.0，禁止商用 |
| 放到 | `models\sakura-galtransl-7b-v3.7\Sakura-Galtransl-7B-v3.7.gguf` |
| 档案 id | `sakura-galtransl-7b-v3-7` |

同一仓库还有更小的 `Sakura-Galtransl-7B-v3.7-IQ4_XS.gguf`，换文件后改 `model_path`。

填字走填字档案自己的回环地址，不必和聊天口相同。客户端把该端口写入 `HANHUA_LOCAL_PORT`；脚本没收到时仍连 `127.0.0.1:18135`。模型别名不可包含 `qwen-mt`（否则会走 MT 协议、剥掉 `system`）。不要起 `qwen_mt_proxy.py` / 端口 `18765`。

### 视频（可选）

聊天不依赖 ComfyUI。要开视频页才需要：

- 本机 [ComfyUI](https://github.com/comfyanonymous/ComfyUI) 听 `127.0.0.1:8188`
- MiniMax H3 工作流节点与权重（见 `runtime\workflows\minimax-h3-api.json` 里的文件名）
- 把 `runtime\video-model-profiles.json` 里的 `comfyUiRoot` / `outputDirectory` 改成你的绝对路径（输出目录必须在 ComfyUI 根之内）

本机视频部署在 ComfyUI `v0.31.1`（`fe4195f7f4275f2626cbafc703acc3ddde1e5490`）上使用了一份 [Local AI 补丁](../integrations/comfyui/fe4195f7-local-ai.patch)。补丁让客户端能读取 `/api/jobs` 的采样进度，并修补显存不足时任务无法写入失败终态的问题。重装同一版本时，从 Local AI 仓库根目录运行：

```powershell
.\integrations\comfyui\Apply-LocalAiPatch.ps1 -ComfyUiRoot C:\ComfyUI
.\integrations\comfyui\Apply-LocalAiPatch.ps1 -ComfyUiRoot C:\ComfyUI -Check
```

第一条命令也会安装 MiniMax H3 断点续跑节点 `LocalAiH3CheckpointSampler`。可在已有补丁的检出中重跑；第二条命令同时核对上游提交、补丁和节点文件。安装后重启 ComfyUI，客户端会从服务的 `/object_info` 检查节点是否可用。

默认互斥开启时，开始视频会停掉当前聊天模型。

## 6. 构建并打开客户端

先打开 **设置 → 隐私和安全性 → 开发人员选项 → 开发人员模式**。

```powershell
cd local-chat
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy-winui.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\create-desktop-shortcut.ps1
```

`deploy-winui.ps1` 会跑核心测试、注册 loose AppX，并核对两份 DLL 哈希。成功后把哈希、源码提交、工作树状态和 .NET SDK 版本写入 `local-chat\diagnostics\winui-deploy.json`。脚本可能关掉当前检出注册的 AppX 窗口，请先保存工作并结束正在运行的汉化。

桌面会出现 `Local AI.lnk`。打开后：

1. 不要点右上角「启动」当下一步——那只是手动拉显卡
2. 切到「聊天」，输入一句话发送；第一次会按需启动 `llama-server`
3. 底部状态变为已启动或已复用，且回复开始流出，即部署成功

服务只绑 `127.0.0.1:18135`。健康检查：`http://127.0.0.1:18135/health`（记得绕过系统代理）。

## 7. 配置文件（本机生成，勿提交）

| 文件 | 作用 |
|---|---|
| `runtime\model-profiles.json` | 文本档案列表；聊天默认 `qwen-local` |
| `runtime\model-service.json` | 当前正在用的那一份启动参数（与所选档案同步） |
| `runtime\video-model-profiles.json` | 视频档案；聊天也要有一份合法 JSON，否则窗口起不来 |
| `local-chat\data\settings.json` | 生成参数、汉化路径；首次运行自动写 |

改 GGUF 路径、端口、上下文、并发后，在设置里保存并**重启模型**。也可以在「设置 → 文本模型」里选一个只含单个 `.gguf` 的目录，客户端会生成新档案。

## 8. 可选功能

**汉化页**使用设置中的汉化工具包和 Python 3.12。选择 Unity 游戏文件夹，点「开始汉化」预读本地资源，再点「启动汉化版」。选用本机引擎时，页面会启动填字模型。游玩期间，支持的文字组件自动将新句送到本机补译进程，并保存译文供下次使用。升级旧游戏时，先关闭游戏，再点一次「开始汉化」。

**MemOS 与 Codex**。要让 Codex 跨会话检索和保存记忆，可在已配置本地记忆库、向量模型的工作区中接入 MemOS。使用 Node.js 22，在仓库根目录运行以下命令。首次安装依赖需要联网。

```powershell
npm ci
npm test
.\scripts\start-codex-with-memos.ps1
```

`memos_recall` 检索记忆，`memos_remember` 保存记忆。其余工具用于健康检查和列出最近记忆。持久化 MCP 配置见 [Codex 配置片段](../codex-mcp-fragment.toml)，共享服务与数据访问约束见[安全说明](../SECURITY_REVIEW.md)。

Codex 的普通检索使用本地向量、全文检索和排序。即使有多条候选，也会跳过生成模型的二次筛选，因此可能多返回相关度较低的记录。Local AI 的聊天记忆仍使用原筛选设置。可在模型关闭时运行 `npm run accept:lifecycle:recall`，核对命中和检索前后的监听状态。

Codex 通过 `memos_remember` 写入时可以启动共享模型。写入与整理完成后，单独的计时进程会在空闲 5 分钟时检查原模型进程、别名、连接和生成状态。新写入从结束时重新计时。共用该端口的 Local AI 客户端开着、状态不明或请求进行中时暂缓关闭，稍后复查。Local AI 已经接手的模型和原本由其他客户端启动的模型由相应客户端管理，保留用户的退出选择。计时进程随模型退出或交接而结束。排查时查看 `runtime/logs/model-service-lifecycle.jsonl` 的 `start`、`reuse`、`release`、`handoff` 和 `stop`，按端口和进程核对。

**Local AI 的聊天记忆。** 开启 MemOS 后，聊天客户端通过 `memos_recall` 取回历史。问到具体项目、作品等对象的约定时，先在该客户端最近 50 条可见记录里筛选明确的用户原话，结合对象、所问事项和先后顺序选取。问最初、日常和本周例外分别处理。本周按本机日历从周一开始，过期后仍可保留同句里的长期约定。只要求确认收到的陈述仍写入，跳过本轮旧约定检索。

从 1.0.14.50 起，在新对话首条消息中点名对象、明确只问一种文件格式或一个地点，程序能确定唯一记录时，可以直接返回用户原话中的值。例如说过“以后月报统一交 Excel 文件，本周临时交 CSV”，问今后的月报和问本周的月报会分别取值。客户端核对记录编号和原文片段。最近 50 条不足以证明最初约定，或检测到撤回、待定、多项冲突时，跳过直接引用。同一对话的追问、有附件或引用、重新生成、关闭记忆等情况仍按原流程回答。直接引用仍需启动本地服务。

问单个项目的约定时，如果最近窗口覆盖全部可见记录，且只能找到其他对象或无关问题，就不提供其他项目的内容。此时若明确指定无依据时只写“不清楚”等短答，符合条件时可直接照答。其余没有明确匹配的情况继续用原有相关度检索。若命中多条完整原始问答且能核实时间，按从早到晚的顺序提供给模型。单条、截断、时间冲突或混合来源沿用原始上下文。更早的记录、相近名称和复杂转述仍可能漏掉或混淆。模型也可能读到正确约定却答错。以上处理仅限 Local AI 聊天，其他 MCP 调用方沿用原有逻辑。更新后可用 `npm test` 复验撤回、待定和正常对照，另在空白工作区用已安装客户端核对新对话里的完整首答。

**Local AI 和 Codex 分库。** 记忆服务在首次操作前根据连接时的客户端身份选择数据库。即使两个客户端使用同一工作区，Local AI 聊天也使用 `runtime/local-ai-memory/data/memos.db`，Codex 继续使用 `runtime/data/memos.db`。两边的记忆、技能目录和记忆日志分开，本地模型、向量模型缓存和只读配置可以共用。旧库保留在原处，不自动复制历史。新库不可用时，聊天不会改读 Codex 的库。此处区分正常客户端的读写路径，不能阻止有本地文件权限的程序直接读取数据库。保存聊天日志是另一个开关。

在仓库根目录运行 `npm run accept:memory:isolation` 验证双向隔离。检查会在临时目录用相同的基础路径和会话编号分别写入不同标记，重启两个客户端后核对近期记录、自己的召回结果及对方标记是否泄漏。需要本地模型与离线向量缓存。只查物理路径、身份和新库不可用时的处理，可运行 `node scripts/memory-isolation.mjs --paths-only`，不调用模型生成。

普通聊天刚答完就开新对话时，同一连接的检索会等已经收到的写入完成初步保存。Local AI 的 `memos_remember` 取得原始记录编号即返回 `evolution_flushed: false`，不再让下一次写入等待上一条的自动整理。后台按序整理，退出时最多给这一队列 4 秒，未完成的整理可能中断。检索等写入的上限沿用 `llm.timeoutMs`。如果客户端尚未发出写入、写入失败或超时，本轮可能拿不到新内容。Codex 和健康检查不受影响。

要检查跨会话更正，在已配好本地模型和离线向量缓存的仓库根目录运行 `npm run accept:lifecycle:correction`。该项使用与聊天客户端相同的 MCP 客户端名，在临时记忆库里给甲、乙两个项目约定 PDF，再把甲改成 Word，最后写入甲仅本次使用纯文本的要求。它会按本地配置调用共享模型，不需要打开日常记忆开关。

重开记忆服务后，先检查客户端使用的上下文是否按写入顺序带回四条依据，再让本机模型回答下次的默认格式，预期甲用 Word、乙用 PDF。另起一次检索和问答，追问更正前甲的格式，预期为 PDF。这个检查覆盖记忆接口和模型回答，不检查桌面端实际导出，也不要求删除旧记录。

## 9. 常见失败

| 现象 | 处理 |
|---|---|
| 找不到 `local-chat` 项目根 | 确认 `llama` 目录与 `local-chat` 同级 |
| `unknown model architecture: qwen35` | 换更新的 llama.cpp CUDA 构建 |
| 健康检查 502 / 连不上 18135 | 设 `NO_PROXY=127.0.0.1,localhost`，不要走系统代理 |
| CUDA OOM | 停其它占 GPU 的进程；或在设置里降低上下文 / 并发，或换更小量化 |
| 窗口能开但一发送就失败 | `model-service.json` 的 `model_path` 是否指向真实 GGUF；`llama-server.exe` 是否在 `llama\bin` |
| 填字把 system 吃掉 | 别名含 `qwen-mt`，或误开了 18765 适配 |

## 10. 验收（聊天最小集）

- [ ] `llama\bin\llama-server.exe` 存在
- [ ] 聊天 GGUF SHA-256 与第 5 节一致
- [ ] `runtime\model-service.json` 与 `runtime\model-profiles.json` 已从示例生成
- [ ] `deploy-winui.ps1` 成功，桌面有 `Local AI.lnk`
- [ ] 发送一句中文，流式回复出现
- [ ] `Get-NetTCPConnection -LocalPort 18135` 仅 `127.0.0.1`
