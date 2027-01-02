namespace QwenLocalChat.Core;

public static class HanhuaCommand
{
    public const string PackRootEnv = "HANHUA_PACK_ROOT";
    public const string MitRootEnv = "HANHUA_MIT_ROOT";
    public const string LocalModelEnv = "HANHUA_LOCAL_MODEL";
    public const string LocalPortEnv = "HANHUA_LOCAL_PORT";
    public const string CloudConfigEnv = "HANHUA_CLOUD_CONFIG";
    public const string ApiScopeEnv = "HANHUA_API_SCOPE";
    public const string UnityEngineEnv = "HANHUA_UNITY_ENGINE";
    public const string GlossaryEnv = "HANHUA_GLOSSARY";
    public const string WorkRootEnv = "LOCAL_AI_HANHUA_WORK_ROOT";
    public const string UnityRuntimeMarker = ".hanhua-unity-runtime.json";
    public const string ElectronRuntimeMarker = ".hanhua-electron-runtime.json";

    public static string? ResolveFillModel(LocalChatSettings settings, string? localModel = null)
    {
        if (!string.IsNullOrWhiteSpace(localModel))
            return localModel.Trim();
        return string.IsNullOrWhiteSpace(settings.HanhuaFillProfileId) ? null : settings.HanhuaFillProfileId.Trim();
    }

    public static string? Validate(LocalChatSettings settings, HanhuaKind kind, string? gamePath = null)
    {
        if (string.IsNullOrWhiteSpace(settings.HanhuaPackRoot) || string.IsNullOrWhiteSpace(settings.HanhuaPythonExe))
            return "请先在设置里填写汉化工具包和 Python 路径。";
        if (!File.Exists(settings.HanhuaPythonExe))
            return "设置里的 Python 可执行文件不存在。";
        if (!Directory.Exists(settings.HanhuaPackRoot))
            return "设置里的汉化工具包目录不存在。";
        var tools = Path.Combine(HanhuaReviewTools.Root(settings), "tools");
        if (kind == HanhuaKind.Game && settings.HanhuaApiPack is null && settings.HanhuaUseBundledEditors
            && HanhuaEngineCodec.Parse(settings.HanhuaEngine) == HanhuaEngine.LocalQwen
            && gamePath is not null && !LooksLikeUnity(gamePath) && !UsesTextInspector(settings, gamePath))
        {
            if (HanhuaReviewTools.MissingBundledRpgScript is { } script)
                return System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "en"
                        ? $"Bundled RPG tools are missing {script}. Check the installation or select the tool folder in Translation settings."
                        : $"随应用的 RPG 工具缺少 {script}。请检查安装，或在汉化设置中改回工具目录。";
            return null;
        }
        if (kind == HanhuaKind.Game)
        {
            if (!File.Exists(Path.Combine(tools, "one_click_rm.py")))
                return "汉化工具包缺少 tools/one_click_rm.py。";
            if (!File.Exists(Path.Combine(tools, "one_click_unity.py")))
                return "汉化工具包缺少 tools/one_click_unity.py。";
        }
        if (kind == HanhuaKind.Image)
        {
            if (string.IsNullOrWhiteSpace(settings.HanhuaMitRoot))
                return "图片汉化需要在设置里填写 manga-image-translator 目录。";
            if (!Directory.Exists(settings.HanhuaMitRoot))
                return "设置里的 manga-image-translator 目录不存在。";
            if (!File.Exists(Path.Combine(tools, "ocr_extract_local.py"))
                || !File.Exists(Path.Combine(tools, "fill_ocr_local.py"))
                || !File.Exists(Path.Combine(tools, "typeset_ocr_local.py")))
                return "汉化工具包缺少图片脚本。";
        }
        if (HanhuaEngineCodec.Parse(settings.HanhuaEngine) == HanhuaEngine.Aliyun)
        {
            var cloud = LocalChatSettings.CoalesceHanhuaPath(settings.HanhuaCloudConfig);
            if (cloud.Length > 0 && !File.Exists(cloud))
                return "设置里的云端配置文件不存在。";
        }
        return null;
    }

    public static string? ValidateElectron(LocalChatSettings settings, string gamePath)
    {
        var missing = Validate(settings, HanhuaKind.Game);
        if (missing is not null) return missing;
        var tools = Path.Combine(HanhuaReviewTools.Root(settings), "tools");
        if (!File.Exists(Path.Combine(tools, "one_click_electron.py")))
            return "汉化工具包缺少 tools/one_click_electron.py。";
        var root = ResolveElectronCandidateRoot(gamePath);
        if (root is not null
            && File.Exists(Path.Combine(root, "resources", "app.asar"))
            && !File.Exists(Path.Combine(tools, "hinano_asar_inspect.py")))
            return "汉化工具包缺少 tools/hinano_asar_inspect.py。";
        return null;
    }

    public static string ImageWorkPath(string packRoot, string jobId)
    {
        return Path.Combine(WorkRoot(packRoot), "_local_ai", jobId);
    }

    private static string WorkRoot(string packRoot)
    {
        var configured = Environment.GetEnvironmentVariable(WorkRootEnv);
        return string.IsNullOrWhiteSpace(configured)
            ? Path.Combine(packRoot, "work")
            : Path.GetFullPath(configured);
    }

    public static bool LooksLikeUnity(string path)
        => ResolveUnityRoot(path) is not null;

    /// <summary>Recognizes the Electron layout supported by one_click_electron.py.
    /// The check deliberately requires the app's game i18n table so arbitrary Node or Electron folders
    /// cannot be handed to a text rewriter.</summary>
    public static bool LooksLikeElectronGame(string path)
        => ResolveElectronRoot(path) is not null;

    public static string? ResolveElectronRoot(string path)
        => ResolveGameRoot(path, IsElectronGameRoot);

    public static string? ResolveUnityRoot(string path)
        => ResolveGameRoot(path, IsUnityRoot);

    // Prefer the selected folder. Only accept a child when it is the sole match.
    private static string? ResolveGameRoot(string path, Func<string, bool> matches)
    {
        if (string.IsNullOrWhiteSpace(path)) return null;
        var root = Path.GetFullPath(path);
        if (!Directory.Exists(root)) return null;
        if (matches(root)) return root;
        try
        {
            var hits = Directory.EnumerateDirectories(root).Where(matches).Take(2).ToList();
            return hits.Count == 1 ? hits[0] : null;
        }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
    }

    public static bool UnityHasDump(string path)
    {
        var root = ResolveUnityRoot(path);
        if (root is null)
            return false;
        var folder = Path.Combine(root, "BepInEx", "Translation", "zh-CN", "Text");
        if (!Directory.Exists(folder))
            return false;
        return Directory.EnumerateFiles(folder, "*.txt").Any(path => new FileInfo(path).Length > 0);
    }

    public static bool UsesTextInspector(LocalChatSettings settings, string path)
    {
        if (LooksLikeUnity(path)) return false;
        if (LooksLikeElectronCandidate(path)) return true;
        if (!Directory.Exists(path) || !HasTextTool(settings)) return false;
        // Preserve normal MV/MZ launches, including a selection one level above the game.
        static bool HasRpgData(string folder) =>
            File.Exists(Path.Combine(folder, "data", "System.json")) ||
            File.Exists(Path.Combine(folder, "www", "data", "System.json")) ||
            (string.Equals(Path.GetFileName(folder), "data", StringComparison.OrdinalIgnoreCase) &&
             File.Exists(Path.Combine(folder, "System.json")));
        return !HasRpgData(path) && !Directory.EnumerateDirectories(path).Any(HasRpgData);
    }

    private static bool HasTextTool(LocalChatSettings settings)
        => File.Exists(Path.Combine(HanhuaReviewTools.Root(settings), "tools", "one_click_game_text.py"));

    public static HanhuaLaunch TextInspect(LocalChatSettings settings, string gamePath)
        => HasTextTool(settings)
            ? Python(settings, "one_click_game_text.py", ["--progress-jsonl", "--inspect-only", Path.GetFullPath(gamePath)])
            : ElectronInspect(settings, gamePath);

    public static HanhuaLaunch Game(
        LocalChatSettings settings,
        HanhuaEngine engine,
        string gamePath,
        string? localModel = null,
        int? localPort = null, string? glossary = null)
    {
        if (LooksLikeUnity(gamePath))
            return UnityCommand(settings, engine, gamePath, null, localModel, localPort, glossary);
        if (HasTextTool(settings) && UsesTextInspector(settings, gamePath))
        {
            var arguments = new List<string> { "--progress-jsonl", Path.GetFullPath(gamePath) };
            if (engine == HanhuaEngine.LocalQwen) arguments.Add("--local");
            var runner = Python(settings, "one_click_game_text.py", arguments);
            return WithGlossary(engine == HanhuaEngine.LocalQwen
                ? AttachLocalPort(WithFillModel(runner, settings, localModel), localPort)
                : WithCloudConfig(runner, settings), glossary);
        }
        if (LooksLikeElectronCandidate(gamePath))
            return Electron(settings, engine, gamePath, localModel, localPort, glossary);
        var launch = Python(
            settings,
            "one_click_rm.py",
            engine == HanhuaEngine.LocalQwen
                ? ["--local", "--progress-jsonl", gamePath]
                : ["--progress-jsonl", gamePath], includeMit: true);
        var configured = engine != HanhuaEngine.LocalQwen ? WithCloudConfig(launch, settings) : WithFillModel(launch, settings, localModel, localPort);
        return WithGlossary(configured, glossary, localRpg: engine == HanhuaEngine.LocalQwen && settings.HanhuaApiPack is null);
    }

    public static HanhuaLaunch Electron(LocalChatSettings settings, HanhuaEngine engine, string gamePath,
        string? localModel, int? localPort, string? glossary)
    {
        var root = ResolveElectronRoot(gamePath) ?? Path.GetFullPath(gamePath);
        var arguments = new List<string> { "--progress-jsonl" };
        if (engine == HanhuaEngine.LocalQwen) arguments.Add("--local");
        arguments.Add(root);
        var launch = Python(settings, "one_click_electron.py", arguments);
        var configured = engine == HanhuaEngine.LocalQwen
            ? AttachLocalPort(WithFillModel(launch, settings, localModel), localPort)
            : WithCloudConfig(launch, settings);
        return WithGlossary(configured, glossary);
    }

    /// <summary>
    /// Reads the supported Electron game's text tables without creating a copy or
    /// contacting a local or cloud translation service. The UI uses this before
    /// a local launch so an already-localized game does not displace the chat
    /// model merely to discover that no translation is needed.
    /// </summary>
    public static HanhuaLaunch ElectronInspect(LocalChatSettings settings, string gamePath)
    {
        var root = ResolveElectronCandidateRoot(gamePath) ?? Path.GetFullPath(gamePath);
        return Python(settings, "one_click_electron.py", ["--progress-jsonl", "--inspect-only", root]);
    }

    /// <summary>
    /// Identifies Electron candidates for the read-only inspector. A candidate
    /// is not a promise of support. The Python inspector remains the authority
    /// for unpacked layouts and the explicitly supported ASAR package.
    /// </summary>
    public static bool LooksLikeElectronCandidate(string path)
        => ResolveElectronCandidateRoot(path) is not null;

    public static string? ResolveElectronCandidateRoot(string path)
        => ResolveGameRoot(path, IsElectronCandidateRoot);

    public static HanhuaLaunch Unity(
        LocalChatSettings settings,
        HanhuaEngine engine,
        string gamePath,
        bool fill,
        string? localModel = null,
        int? localPort = null, string? glossary = null)
    {
        return UnityCommand(settings, engine, gamePath, fill ? "--fill" : "--install-only", localModel, localPort, glossary);
    }

    public static HanhuaLaunch UnityPlay(LocalChatSettings settings, HanhuaEngine engine, string gamePath,
        string? localModel = null, int? localPort = null, string? glossary = null)
        => UnityCommand(settings, engine, gamePath, "--play", localModel, localPort, glossary);

    public static HanhuaLaunch UnityPrefill(LocalChatSettings settings, HanhuaEngine engine, string gamePath,
        string? localModel = null, int? localPort = null, string? glossary = null)
        => UnityCommand(settings, engine, gamePath, "--prepared-fill", localModel, localPort, glossary);

    private static HanhuaLaunch UnityCommand(LocalChatSettings settings, HanhuaEngine engine, string gamePath,
        string? action, string? localModel, int? localPort, string? glossary)
    {
        var root = ResolveUnityRoot(gamePath) ?? Path.GetFullPath(gamePath);
        string[] args = action switch
        {
            "--play" => [action, root],
            null => ["--progress-jsonl", root],
            _ => ["--progress-jsonl", action, root],
        };
        var launch = Python(settings, "one_click_unity.py", args);
        var environment = new Dictionary<string, string>(launch.Environment)
        {
            [UnityEngineEnv] = HanhuaEngineCodec.ToJson(engine),
        };
        launch = launch with { Environment = environment };
        var configured = engine != HanhuaEngine.LocalQwen ? WithCloudConfig(launch, settings) : AttachLocalPort(WithFillModel(launch, settings, localModel), localPort);
        return WithGlossary(configured, glossary);
    }

    public static HanhuaLaunch ImageOcr(LocalChatSettings settings, string sourcePath, string workPath)
        => Python(settings, "ocr_extract_local.py", ["--progress-jsonl", sourcePath, workPath], includeMit: true);

    public static HanhuaLaunch ImageOcrCatchUp(LocalChatSettings settings, string sourcePath, string workPath)
        => Python(settings, "ocr_extract_local.py", ["--progress-jsonl", "--missing-only", sourcePath, workPath], includeMit: true);

    public static HanhuaLaunch ImageFill(
        LocalChatSettings settings,
        HanhuaEngine engine,
        string workPath,
        string? localModel = null,
        int? localPort = null, string? glossary = null)
    {
        var launch = Python(
            settings,
            "fill_ocr_local.py",
            engine == HanhuaEngine.Aliyun
                ? ["--mt", "--progress-jsonl", workPath]
                : ["--progress-jsonl", workPath], includeMit: true);
        return WithGlossary(engine == HanhuaEngine.Aliyun ? WithCloudConfig(launch, settings) : WithFillModel(launch, settings, localModel, localPort), glossary);
    }

    public static HanhuaLaunch ImageFillCatchUp(
        LocalChatSettings settings,
        HanhuaEngine engine,
        string workPath,
        string? localModel = null,
        int? localPort = null, string? glossary = null)
    {
        var arguments = new List<string> { "--leftover", "--progress-jsonl", workPath };
        if (engine == HanhuaEngine.Aliyun)
            arguments.Insert(0, "--mt");
        var launch = Python(settings, "fill_ocr_local.py", arguments);
        return WithGlossary(engine == HanhuaEngine.Aliyun ? WithCloudConfig(launch, settings) : WithFillModel(launch, settings, localModel, localPort), glossary);
    }

    public static HanhuaLaunch ImageTypeset(LocalChatSettings settings, string workPath)
        => Python(settings, "typeset_ocr_local.py", ["--progress-jsonl", workPath], includeMit: true);

    public static HanhuaLaunch ImageTypesetCatchUp(LocalChatSettings settings, string workPath)
        => Python(settings, "typeset_ocr_local.py", ["--progress-jsonl", "--changed-only", workPath], includeMit: true);

    public static string? ImageReviewWork(string? output, string? work)
    {
        if (string.IsNullOrWhiteSpace(output) || !Directory.Exists(output)) return null;
        var result = new DirectoryInfo(output);
        if (!result.Name.Equals("out", StringComparison.OrdinalIgnoreCase) || result.Parent is not { } parent
            || result.Attributes.HasFlag(FileAttributes.ReparsePoint)
            || !string.IsNullOrWhiteSpace(work) && !HanhuaCatchUp.SameSource(work, parent.FullName)) return null;
        return Directory.Exists(Path.Combine(parent.FullName, "typeset_in"))
            && File.Exists(Path.Combine(parent.FullName, "translations.json")) ? parent.FullName : null;
    }

    public static HanhuaLaunch ReviewImage(LocalChatSettings settings, string work, int? localPort,
        string? localModel = null, string? glossary = null, string? focusPage = null, string? focusId = null)
    {
        var arguments = new List<string> { "--work", Path.GetFullPath(work) };
        if (!string.IsNullOrWhiteSpace(focusPage)) arguments.AddRange(["--focus-page", focusPage]);
        if (!string.IsNullOrWhiteSpace(focusId)) arguments.AddRange(["--focus-id", focusId]);
        var launch = Python(settings, "image_text_review.py", arguments, includeMit: true);
        return WithGlossary(AttachLocalPort(WithFillModel(launch, settings, localModel), localPort), glossary);
    }

    public static HanhuaLaunch ReviewImageLocations(LocalChatSettings settings, string work)
        => Python(settings, "image_text_review.py", ["--work", Path.GetFullPath(work), "--locations-json"], includeMit: true);

    public static HanhuaGpuNeed GpuNeed(HanhuaKind kind, HanhuaEngine engine, HanhuaPhase phase)
    {
        if (kind == HanhuaKind.Game)
        {
            if (phase is HanhuaPhase.Copy or HanhuaPhase.Extract)
                return HanhuaGpuNeed.None;
            return engine == HanhuaEngine.LocalQwen ? HanhuaGpuNeed.GalTransl : HanhuaGpuNeed.None;
        }
        return phase switch
        {
            HanhuaPhase.Ocr or HanhuaPhase.Typeset => HanhuaGpuNeed.Mit,
            HanhuaPhase.Fill => engine == HanhuaEngine.LocalQwen ? HanhuaGpuNeed.GalTransl : HanhuaGpuNeed.None,
            _ => HanhuaGpuNeed.None,
        };
    }

    public static IReadOnlyList<HanhuaPhase> Phases(HanhuaKind kind)
        => kind == HanhuaKind.Game
            ? [HanhuaPhase.Copy, HanhuaPhase.Extract, HanhuaPhase.Translate, HanhuaPhase.Inject]
            : [HanhuaPhase.Ocr, HanhuaPhase.Fill, HanhuaPhase.Typeset];

    public static IReadOnlyList<HanhuaPhase> UnityPhases { get; } = [HanhuaPhase.Copy, HanhuaPhase.Translate];

    public static IReadOnlyList<HanhuaPhase> UnityCatchUpPhases { get; } = [HanhuaPhase.Translate];

    private static bool IsUnityRoot(string root)
    {
        if (File.Exists(Path.Combine(root, "UnityPlayer.dll"))
            || File.Exists(Path.Combine(root, "GameAssembly.dll")))
            return true;
        try
        {
            return Directory.EnumerateDirectories(root, "*_Data").Any();
        }
        catch (IOException)
        {
            return false;
        }
        catch (UnauthorizedAccessException)
        {
            return false;
        }
    }

    private static bool IsElectronGameRoot(string root)
    {
        var game = Path.Combine(root, "resources", "app", "game");
        return File.Exists(Path.Combine(game, "src", "i18n.js"))
            && Directory.Exists(Path.Combine(game, "content", "vn"));
    }

    private static bool IsElectronCandidateRoot(string root)
    {
        if (IsElectronGameRoot(root)) return true;
        var resources = Path.Combine(root, "resources");
        return File.Exists(Path.Combine(resources, "app.asar"))
            || File.Exists(Path.Combine(resources, "app", "package.json"));
    }

    private static HanhuaLaunch WithFillModel(HanhuaLaunch launch, LocalChatSettings settings, string? localModel, int? localPort = null)
    {
        var model = ResolveFillModel(settings, localModel);
        if (model is null)
            return launch;
        var env = new Dictionary<string, string>(launch.Environment, StringComparer.Ordinal)
        {
            [LocalModelEnv] = model,
        };
        return AttachLocalPort(launch with { Environment = env }, localPort);
    }

    public static HanhuaLaunch AttachLocalPort(HanhuaLaunch launch, int? localPort)
    {
        if (localPort is not (> 0 and <= 65535) || launch.Environment.ContainsKey(LocalPortEnv))
            return launch;
        var env = new Dictionary<string, string>(launch.Environment, StringComparer.Ordinal)
        {
            [LocalPortEnv] = localPort.Value.ToString(System.Globalization.CultureInfo.InvariantCulture),
        };
        return launch with { Environment = env };
    }

    public static HanhuaLaunch WithGlossary(HanhuaLaunch launch, string? glossary)
        => WithGlossary(launch, glossary, localRpg: false);

    private static HanhuaLaunch WithGlossary(HanhuaLaunch launch, string? glossary, bool localRpg)
    {
        var value = (glossary ?? "").Trim();
        // An independent script can predate scoped terms. Withhold notes before starting
        // any worker other than the two local RPG entry points that consume these rules.
        if (!localRpg && value.Contains("#@context ", StringComparison.Ordinal))
        {
            var lines = value.ReplaceLineEndings("\n").Split('\n');
            if (lines.Any(IsScoped)) value = string.Join("\n", lines.Where(line => !IsScoped(line))).Trim();
        }
        static bool IsScoped(string line) => line.TrimStart().StartsWith("#@context ", StringComparison.Ordinal);
        if (value.Length == 0) return launch;
        var env = new Dictionary<string, string>(launch.Environment, StringComparer.Ordinal) { [GlossaryEnv] = value };
        return launch with { Environment = env };
    }

    private static HanhuaLaunch WithCloudConfig(HanhuaLaunch launch, LocalChatSettings settings)
    {
        var path = LocalChatSettings.CoalesceHanhuaPath(settings.HanhuaCloudConfig);
        if (path.Length == 0)
            return launch;
        var env = new Dictionary<string, string>(launch.Environment, StringComparer.Ordinal)
        {
            [CloudConfigEnv] = Path.GetFullPath(path),
        };
        if (settings.HanhuaApiScope is { } scope) env[ApiScopeEnv] = scope;
        return launch with { Environment = env };
    }

    public static HanhuaLaunch UnityManagement(LocalChatSettings settings, string action, string root,
        string? query = null, string? glossary = null)
    {
        if (action is not ("--inspect" or "--copy" or "--restore" or "--trace" or "--terms-impact"))
            throw new ArgumentException(nameof(action));
        var args = new List<string> { action, Path.GetFullPath(root) };
        if (action == "--trace") args.Add(query ?? throw new ArgumentNullException(nameof(query)));
        return WithGlossary(Python(settings, "unity_manage.py", args), glossary);
    }

    public static string ReviewWork(LocalChatSettings settings, string output)
        => HanhuaReviewTools.WorkFolder(settings.HanhuaPackRoot, output);

    public static HanhuaLaunch ReviewScreenshot(LocalChatSettings settings, string glossary)
        => WithGlossary(Python(settings, "vision_window.py", ["--game"], includeMit: true), glossary);

    public sealed record StoryTarget(string Engine, string Source, string Destination);

    // This check only controls discovery. The child validates the actual scripts, dictionary
    // precedence, origin and every revision before review and again before writing.
    public static StoryTarget? ResolveStory(string source, string? output)
    {
        if (string.IsNullOrWhiteSpace(source) || !Directory.Exists(source)) return null;
        var root = Path.TrimEndingDirectorySeparator(Path.GetFullPath(source));
        if (ResolveUnityRoot(root) is { } unity)
        {
            var folder = Path.Combine(unity, "BepInEx", "Translation", "zh-CN", "Text");
            return new[] { "00_preextract.txt", "01_filled.txt", "08_unmatched.txt" }
                .Any(key => File.Exists(Path.Combine(folder, key))) ? new("unity", unity, unity) : null;
        }
        if (string.IsNullOrEmpty(output) && root.EndsWith("-简中", StringComparison.OrdinalIgnoreCase)
            && File.Exists(Path.Combine(root, "LocalAI-翻译结果.json")))
        {
            output = root;
            root = root[..^3];
        }
        var dest = string.IsNullOrEmpty(output) ? root + "-简中" : Path.TrimEndingDirectorySeparator(Path.GetFullPath(output));
        if (StringComparer.OrdinalIgnoreCase.Equals(root, dest) || !Directory.Exists(Path.Combine(root, "game"))
            || !Directory.Exists(Path.Combine(dest, "game")) || !File.Exists(Path.Combine(dest, "LocalAI-翻译结果.json")))
            return null;
        try
        {
            if (!Directory.Exists(Path.Combine(root, "renpy"))
                && !Directory.EnumerateFiles(Path.Combine(root, "game"))
                    .Any(f => Path.GetExtension(f).ToLowerInvariant() is ".rpy" or ".rpyc" or ".rpa"))
                return null;
        }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
        return new("renpy", root, dest);
    }

    public static HanhuaLaunch ReviewStory(LocalChatSettings settings, StoryTarget target, string glossary)
    {
        var args = new List<string> { "--engine", target.Engine, "--source", target.Source };
        if (target.Engine == "renpy") args.AddRange(["--review", target.Destination]);
        return WithGlossary(Python(settings, "story_external.py", args, includeMit: true), glossary);
    }

    public static HanhuaLaunch ReviewGame(LocalChatSettings settings, HanhuaEngine engine, string output,
        string? localModel, int? localPort, string glossary)
    {
        var args = new List<string> { "--review", Path.GetFullPath(output), "--work", ReviewWork(settings, output) };
        args.Add("--engine");
        args.Add(engine == HanhuaEngine.LocalQwen ? "local" : "mt");
        var local = engine == HanhuaEngine.LocalQwen;
        var launch = Python(settings, "rm_text_review.py", args, includeMit: true);
        return WithGlossary(local ? WithFillModel(launch, settings, localModel, localPort)
            : WithCloudConfig(launch, settings), glossary, localRpg: local && settings.HanhuaApiPack is null);
    }

    private static HanhuaLaunch Python(
        LocalChatSettings settings,
        string scriptName,
        IReadOnlyList<string> scriptArgs,
        bool includeMit = false)
    {
        var pack = Path.GetFullPath(settings.HanhuaPackRoot);
        var scripts = HanhuaReviewTools.Root(settings);
        var redirected = settings.HanhuaApiPack is not null || settings.HanhuaUseBundledEditors;
        var args = new List<string> { "-u", Path.Combine(Path.GetFullPath(scripts), "tools", scriptName) };
        if (redirected && scriptName == "one_click_rm.py")
            args.AddRange(["--output-root", pack]);
        args.AddRange(scriptArgs);
        var env = new Dictionary<string, string>(StringComparer.Ordinal)
        {
            ["PYTHONUTF8"] = "1",
            ["PYTHONIOENCODING"] = "utf-8",
        };
        if (includeMit && !string.IsNullOrWhiteSpace(settings.HanhuaMitRoot))
            env[MitRootEnv] = Path.GetFullPath(settings.HanhuaMitRoot);
        if (redirected)
        {
            // Child processes resolve models, dictionaries and checkpoints from user data.
            env[PackRootEnv] = pack;
            env[WorkRootEnv] = WorkRoot(pack);
            env["PYTHONDONTWRITEBYTECODE"] = "1";
        }
        return new HanhuaLaunch(
            Path.GetFullPath(settings.HanhuaPythonExe),
            args,
            pack,
            env);
    }
}
