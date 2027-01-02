namespace QwenLocalChat.Core;

// This read-only view describes the local draft, never the last successful task or an API connection.
public sealed class LocalSetupText(bool english)
{
    private string T(string zh, string en) => english ? en : zh;
    public string Label(SetupTask task) => task switch
    {
        SetupTask.Chat => T("本机对话", "Local chat"),
        SetupTask.Image => T("本机生图", "Local images"),
        SetupTask.Video => T("本机视频", "Local video"),
        SetupTask.Game => T("本机游戏汉化", "Local game translation"),
        SetupTask.Page => T("本机图片汉化", "Local image translation"),
        SetupTask.Memory => T("可选长期记忆", "Optional memory"),
        _ => T("其他软件接入本机对话", "Use chat in another app")
    };

    public string Summary(LocalSetupReport report)
    {
        var required = report.Items.Where(i => i.Part != SetupPart.Reference).ToArray();
        var missing = required.Count(i => i.State is not (SetupState.Present or SetupState.Unknown));
        var unknown = required.Count(i => i.State == SetupState.Unknown);
        var found = required.Length - missing - unknown;
        return T($"已找到 {found} 项，缺失或有误 {missing} 项，未知 {unknown} 项。未试用。",
            $"Found {found}, missing or invalid {missing}, unknown {unknown}. No trial run.");
    }

    public string Files(LocalSetupReport report) => string.Join("\n",
        report.Items.OrderBy(i => i.State == SetupState.Present).Select(item =>
        {
            var label = item.Part switch
            {
                SetupPart.Engine => T("引擎文件", "Engine file"),
                SetupPart.Model => T("模型文件", "Model file"),
                SetupPart.Workflow => T("工作流", "Workflow"),
                SetupPart.Python => "Python",
                SetupPart.Comfy => "ComfyUI",
                SetupPart.Weight => T("默认目录权重", "Default weight location"),
                SetupPart.Node => "Node.js (PATH)",
                SetupPart.Bridge => "MemOS MCP",
                SetupPart.Config => T("记忆配置", "Memory config"),
                SetupPart.Package => T("本地依赖", "Local package"),
                SetupPart.Generator => T("生图引擎", "Image generator"),
                SetupPart.Reference => T("仅参考图需要", "Reference images only"),
                SetupPart.Tools => T("汉化工具包", "Translation tools"),
                SetupPart.Script => T("脚本", "Script"),
                SetupPart.Font => T("嵌字字体", "Typesetting font"),
                SetupPart.TranslationConfig => T("工具包默认配置", "Default tool config"),
                _ => "manga-image-translator"
            };
            var state = item.State switch
            {
                SetupState.Present => T("找到", "Found"),
                SetupState.Unset => T("未设置", "Unset"),
                SetupState.Missing => T("缺少", "Missing"),
                SetupState.Empty => T("空文件", "Empty"),
                SetupState.Invalid => T("有误", "Invalid"),
                _ => T("未知", "Unknown")
            };
            return $"{state}   {label}   {item.Name}".TrimEnd();
        }));

    public string Guide(SetupTask task, SetupDraft draft) => task switch
    {
        SetupTask.Chat => T(
            "安装版含 CPU 引擎。可从 huggingface.co/Qwen 选兼容的 GGUF，同一量化版的所有分片放在一起。用「从 GGUF 新增」选任一片，或保留现有档案。核对模型后回到本机对话发一句简短测试，看到完整回答才算试用成功。",
            "The installer includes the CPU engine. Get a compatible GGUF from huggingface.co/Qwen. Keep all shards of one quantization together. Use Add from GGUF on any shard or keep the current profile. Verify the model in local chat with a short question and check the complete answer."),
        SetupTask.Video => T(
            "从 github.com/Comfy-Org/ComfyUI 准备含 .venv 的本机目录，用「从目录新增」。按工作流核对权重与节点。内置 H3 可查 Hugging Face 的 Comfy-Org/MiniMax-H3 和 Kijai/MiniMax-H3-experimental。另配的模型目录需在 ComfyUI 核对。用短片验证，确认输出文件可播放。",
            "Get ComfyUI with a .venv from github.com/Comfy-Org/ComfyUI and use Add from folder. Match weights and nodes to the workflow. For bundled H3, see Comfy-Org/MiniMax-H3 and Kijai/MiniMax-H3-experimental on Hugging Face. Verify custom model folders in ComfyUI. Try a short clip and play the output."),
        SetupTask.Image => T(
            "从 python.org 获取带 py.exe 的 Python 3。向本机引擎提供方取得匹配的 Qwen Image 2.1 程序与权重。%LOCALAPPDATA%\\Local AI\\image-runtime.txt 指向含 generate.py 的本机目录。权重和驱动未核。先用一句描述生成并打开 PNG。参考图另需模型目录里的 mmproj-Qwen3VL-8B-Instruct-F16.gguf。",
            "Get Python 3 with py.exe from python.org. Obtain the matching Qwen Image 2.1 runtime and weights from your local engine provider. %LOCALAPPDATA%\\Local AI\\image-runtime.txt points to the local folder containing generate.py. Weights and drivers are unverified. Generate and open a PNG from text. References also require mmproj-Qwen3VL-8B-Instruct-F16.gguf in the model folder."),
        SetupTask.Game or SetupTask.Page => T(
            "首次使用可选安装目录的 Resources\\hanhua 和 python.org 的 Python 3.12。已有工具目录可保留，脚本来源选“随应用”即可使用本版的本机 RPG 和图片复核工具。在文本模型加入 GGUF 后核对汉化填字档案。这里仅检查本机路线，不更改当前引擎。",
            "For a new installation, select Resources\\hanhua and Python 3.12 from python.org. To keep a custom folder, choose Bundled for local RPGs and image review. Add a GGUF in text models and check the translation profile. This checks the local route only and leaves your selected engine unchanged.") + "\n" +
            (task == SetupTask.Page
                ? T("图片另需 github.com/zyddnys/manga-image-translator 的程序和模型。若用了备用配置，请另行核对。用单图核对识别、翻译和嵌字结果。",
                    "Images also require github.com/zyddnys/manga-image-translator and its models. Check fallback configs separately. Check recognition, translation and typesetting on one image.")
                : T("这里查通用工具。Electron 和 Unity 可能另需脚本或插件，Unity 首次使用可能下载插件。用测试副本检查一条对白及控制符。",
                    "These are common tools. Electron and Unity may need extra scripts or plugins. Unity may download plugins on first use. Check a dialogue line and its control codes on a test copy.")),
        SetupTask.Memory => (draft.MemoryEnabled ? T("当前已开启。", "Currently enabled. ") : T("当前已关闭。", "Currently off. ")) +
            T("可从 nodejs.org 取得 Node.js 22。沿用已配置的 MemOS 工作区，按 Local AI 源码 docs/deploy-local-ai.md 准备 npm 依赖、配置和向量模型。另行核对版本、外部依赖和模型。需要时用一条测试约定验证新会话能否召回。",
                "Get Node.js 22 from nodejs.org. Use a configured MemOS workspace and follow docs/deploy-local-ai.md in Local AI sources for npm packages, config and embeddings. Verify versions, external packages and models separately. If desired, test recall of a sample preference in a new chat."),
        _ => T("仅供同机可信软件使用。确认已保存的档案、进程和模型后，在兼容 OpenAI 的客户端填上方 /v1 地址与模型别名。先查 GET /v1/models，再用无敏感内容的短问验证 POST /v1/chat/completions。不要填写云端密钥。仅复用现有文本服务，不共享四区权限、记忆或限额。其他软件的请求会占用同一资源，服务停止或换档后需重新核对。",
            "For trusted apps on this PC only. Verify the saved profile, process and model first. In an OpenAI-compatible client use the /v1 URL and alias above. Check GET /v1/models and test POST /v1/chat/completions with a harmless short question. Never enter a cloud key. Only the text service is shared, without workspace permissions, memory or quotas. Other requests use the same resources. Recheck after a stop or profile switch.")
    };

    public string Probe(SetupProbeResult result) => result.Response switch
    {
        SetupResponse.AliasMatches => T("健康检查正常，服务列出了同名模型。进程身份与实际回答未验证。",
            "Health OK. The service lists this alias. Process identity and actual answers are unverified."),
        SetupResponse.AliasMissing => T("服务有响应，但模型别名不符。请核对端口和档案，勿直接复用。",
            "Service responded with a different alias. Check the port and profile before reuse."),
        SetupResponse.NodesPresent => T("服务有响应，档案所需节点可查。尚未验证权重、加载或出片。",
            "The service returned the required nodes. Weights, loading and rendering are unverified."),
        SetupResponse.NodeMissing => T("服务未列出所需节点 ", "Required node not listed ") + result.MissingNode,
        SetupResponse.Loading => T("服务暂不可用，可能仍在加载。", "Service unavailable. It may still be loading."),
        SetupResponse.Invalid => T("请核对回环地址、端口和档案。", "Check the loopback address, port and profile."),
        _ => T("未能确认服务。可能未启动、超时或接口不兼容，已有进程保持不变。",
            "Service unverified. It may be offline, slow or incompatible. Existing processes were left alone.")
    };

    private static string GiB(double n) => n > 0 && n < 0.01 * 1073741824 ? "<0.01 GiB" : $"{n / 1073741824:0.##} GiB";
    public string Resources(LocalResources r)
    {
        string Show(Capacity? c) => c is null ? T("未知", "Unknown") :
            T($"已用 {GiB(c.Used)}，可用 {GiB(c.Free)}", $"used {GiB(c.Used)}, available {GiB(c.Free)}");
        var gpu = r.Gpus.Count == 0 ? T("显存未知，未取得 NVIDIA 读数", "VRAM unknown. No NVIDIA reading")
            : string.Join("\n", r.Gpus.Select((v, i) => $"NVIDIA {i}   {Show(v)}"));
        return $"RAM   {Show(r.Ram)}\n{gpu}\n{T("工作区盘", "Workspace disk")} {r.Disk}   {Show(r.Storage)}\n"
            + T("系统快照含其他任务，磁盘按当前账户可用空间计。", "Includes other tasks. Disk space reflects your account quota.");
    }

    public string Estimate(ModelServiceConfig config, LocalSetupReport report)
    {
        var size = report.ModelBytes is { } bytes ? GiB(bytes) : T("未知", "unknown");
        var header = T($"模型文件共 {size}。", $"Model files total {size}. ");
        if (config.ContextSize is < 2048 or > 32768 || config.ParallelSlots is < 1 or > 8)
            return header + T("请先核对上下文和并发槽位。", "Check context and slot settings.");
        var cache = report.Cache ?? CacheBudget.Example;
        var (shared, share, full) = cache.Estimate(config.ContextSize, config.ParallelSlots);
        var scenario = report.Cache == null ? T("实际结构或参数未知，以下仅为示例。", "Unknown layout or options. Example only. ")
            : T("按 GGUF 元数据估算。", "Estimated from GGUF metadata. ");
        var formula = T($"{cache.Layers} 层 × {cache.Heads} 个 KV 头 × ({cache.KeyWidth} + {cache.ValueWidth}) × 2 字节（FP16）",
            $"{cache.Layers} layers × {cache.Heads} KV heads × ({cache.KeyWidth} + {cache.ValueWidth}) × 2 bytes (FP16)");
        var footprint = report.Cache != null && report.ModelBytes is { } fileBytes
            ? T($"文件体积加缓存约 {GiB((double)fileBytes + shared)}，", $"Files plus cache ≈ {GiB((double)fileBytes + shared)}. ")
            : "";
        return header + scenario + "\n" + formula + $" ≈ {cache.BytesPerToken / 1024d:0.##} KiB/token\n" +
            T($"默认共享 {config.ContextSize} token，缓存约 {GiB(shared)}。{config.ParallelSlots} 路同时用，均分约 {share} token/路。",
                $"Default shared pool of {config.ContextSize} tokens ≈ {GiB(shared)}. {config.ParallelSlots} concurrent slots would average {share} tokens each.") +
            (config.ParallelSlots == 1 ? "" : T($"若每路都要满长度，仅缓存就需约 {GiB(full)}，当前未这样分配。",
                $"Full length in each slot would need about {GiB(full)} of cache alone. This is hypothetical.")) +
            "\n" + footprint + T("文件大小与缓存都不能代表峰值。还受量化、混合架构、启动参数、GPU 分层和计算缓冲影响。可缩短上下文、减少同时任务或换较小模型，显存紧张时可减少 GPU 层并留足内存。",
                "File size and cache do not predict peak usage. Quantization, hybrid layers, launch flags, GPU offload and buffers matter. Try a shorter context, fewer simultaneous tasks or a smaller model. Fewer GPU layers may require more RAM.");
    }
}
