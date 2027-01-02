using System.Text.Json;

namespace QwenLocalChat.Core;

public enum SetupTask { Chat, Image, Video, Game, Page, Memory, Client }
public enum SetupState { Present, Missing, Unset, Empty, Invalid, Unknown }
public enum SetupPart
{
    Engine, Model, Workflow, Python, Comfy, Weight, Node, Bridge, Config, Package,
    Generator, Reference, Tools, Script, Translator, Font, TranslationConfig
}

public sealed record SetupItem(SetupPart Part, SetupState State, string Name, long? Bytes = null);
public sealed record SetupImagePaths(string Launcher, string Generator, string Reference);
public sealed record SetupDraft(AppPaths Paths, ModelServiceConfig Text, ModelServiceConfig Fill,
    VideoModelProfile Video, string ToolRoot, string Python, string Translator, bool MemoryEnabled, bool UseBundledEditors = false);
public sealed record LocalSetupReport(IReadOnlyList<SetupItem> Items, long? ModelBytes, CacheBudget? Cache);

// Only inspect the chosen task. No folder discovery, command execution, API store or service starts.
public static class LocalSetup
{
    public static LocalSetupReport Inspect(SetupDraft draft, SetupTask task, Func<SetupImagePaths> image,
        CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var items = new List<SetupItem>();
        long? modelBytes = null;
        CacheBudget? cache = null;
        void Check(SetupPart part, string? path, bool folder = false) =>
            items.Add(InspectPath(part, path, folder));

        switch (task)
        {
            case SetupTask.Chat:
            case SetupTask.Client:
                CheckModel(draft.Text);
                break;
            case SetupTask.Game:
            case SetupTask.Page:
                CheckModel(draft.Fill);
                Check(SetupPart.Python, draft.Python);
                Check(SetupPart.Tools, draft.ToolRoot, true);
                var scripts = HanhuaReviewTools.Root(draft.ToolRoot, draft.UseBundledEditors);
                foreach (var script in task == SetupTask.Page
                    ? new[] { "ocr_extract_local.py", "fill_ocr_local.py", "typeset_ocr_local.py" }
                    : new[] { "one_click_rm.py", "one_click_unity.py" })
                    Check(SetupPart.Script, Child(scripts, "tools", script));
                if (draft.UseBundledEditors)
                    foreach (var script in task == SetupTask.Page
                        ? new[] { "image_text_review.py", "image_proof.py" }
                        : new[] { "rm_text_review.py", "context_terms.py", "one_click_game_text.py", "one_click_electron.py",
                            "unity_manage.py", "story_external.py", "vision_window.py" })
                        Check(SetupPart.Script, Child(scripts, "tools", script));
                if (task == SetupTask.Page)
                {
                    Check(SetupPart.Translator, draft.Translator, true);
                    Check(SetupPart.Python, Child(draft.Translator, ".venv", "Scripts", "python.exe"));
                    Check(SetupPart.Font, Child(draft.Translator, "fonts", "msyh.ttc"));
                    var config = InspectPath(SetupPart.TranslationConfig, Child(draft.ToolRoot, "mit_config.json"));
                    items.Add(draft.UseBundledEditors && config.State == SetupState.Missing
                        ? InspectPath(SetupPart.TranslationConfig, Child(scripts, "mit_config.json"))
                        : config);
                }
                break;
            case SetupTask.Image:
                var paths = image();
                Check(SetupPart.Python, paths.Launcher);
                Check(SetupPart.Generator, paths.Generator);
                Check(SetupPart.Reference, paths.Reference);
                break;
            case SetupTask.Video:
                var root = draft.Video.Service.ComfyUiRoot;
                Check(SetupPart.Comfy, Child(root, "main.py"));
                Check(SetupPart.Python, Child(root, ".venv", "Scripts", "python.exe"));
                CheckWorkflow(draft, items, token);
                break;
            case SetupTask.Memory:
                var server = draft.Paths.McpServerScript;
                Check(SetupPart.Bridge, server);
                Check(SetupPart.Config, draft.Paths.MemosConfigFile);
                var project = Path.GetDirectoryName(Path.GetDirectoryName(server));
                foreach (var package in new[] { "@modelcontextprotocol/sdk", "@memtensor/memos-local-plugin" })
                    Check(SetupPart.Package, Child(project, "node_modules", package, "package.json"));
                items.Add(FindNode());
                break;
        }
        return new(items, modelBytes, cache);

        void CheckModel(ModelServiceConfig service)
        {
            string Resolve(string path, Func<string, string> resolve) =>
                string.IsNullOrWhiteSpace(path) ? "" : resolve(draft.Paths.ProjectRoot);
            try { Check(SetupPart.Engine, Resolve(service.ServerExecutable, service.ResolveServerExecutable)); }
            catch (Exception ex) when (PathError(ex)) { items.Add(new(SetupPart.Engine, SetupState.Invalid, "")); }
            try
            {
                var path = Resolve(service.ModelPath, service.ResolveModelPath);
                if (path.Length == 0) { Check(SetupPart.Model, ""); return; }
                if (!path.EndsWith(".gguf", StringComparison.OrdinalIgnoreCase))
                {
                    items.Add(new(SetupPart.Model, SetupState.Invalid, path));
                    return;
                }
                // Do not let an untrusted file name turn a manual check into 99,999 disk probes.
                var parts = TextModelProfileImport.GgufParts(path).Take(257).ToArray();
                if (parts.Length > 256) { items.Add(new(SetupPart.Model, SetupState.Unknown, path)); return; }
                long size = 0;
                var complete = true;
                foreach (var part in parts)
                {
                    token.ThrowIfCancellationRequested();
                    var item = InspectPath(SetupPart.Model, part);
                    items.Add(item);
                    if (item.State != SetupState.Present) complete = false;
                    else size = checked(size + item.Bytes!.Value);
                }
                if (!complete) return;
                modelBytes = size;
                cache = CacheBudget.FromModel(parts[0], service);
            }
            catch (Exception ex) when (PathError(ex) || ex is FormatException or InvalidOperationException or OverflowException)
            {
                items.Add(new(SetupPart.Model, SetupState.Invalid, ""));
            }
        }
    }

    private static SetupItem FindNode()
    {
        foreach (var directory in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator))
        {
            if (!Path.IsPathFullyQualified(directory)) continue;
            var item = InspectPath(SetupPart.Node, Child(directory, "node.exe"));
            if (item.State == SetupState.Present) return item;
        }
        // Process.Start also has other lookup locations. PATH alone cannot prove absence.
        return new(SetupPart.Node, SetupState.Unknown, "node.exe");
    }

    private static string Child(string? directory, params string[] parts) =>
        string.IsNullOrWhiteSpace(directory) ? "" : Path.Combine(directory, Path.Combine(parts));

    private static bool PathError(Exception e) =>
        e is IOException or ArgumentException or UnauthorizedAccessException or NotSupportedException or System.Security.SecurityException;

    // Skip remote paths, mapped drives, links and cloud placeholders. An unavailable target is not zero bytes.
    internal static bool LocalPath(string path)
    {
        if (!Path.IsPathFullyQualified(path) || Path.GetPathRoot(path) is not { Length: 3 } drive
            || !char.IsAsciiLetter(drive[0]) || drive[1] != ':' || path.AsSpan(2).Contains(':')) return false;
        if (new DriveInfo(drive).DriveType is not (DriveType.Fixed or DriveType.Removable or DriveType.Ram)) return false;
        var parent = drive;
        foreach (var component in Path.GetFullPath(path)[3..].Split(Path.DirectorySeparatorChar, StringSplitOptions.RemoveEmptyEntries))
        {
            parent = Path.Combine(parent, component);
            var attrs = File.GetAttributes(parent);
            const FileAttributes recallOnAccess = (FileAttributes)(0x40000 | 0x400000);
            if ((attrs & (FileAttributes.ReparsePoint | FileAttributes.Offline | recallOnAccess)) != 0)
                return false;
        }
        return true;
    }

    private static SetupItem InspectPath(SetupPart part, string? path, bool directory = false)
    {
        if (string.IsNullOrWhiteSpace(path)) return new(part, SetupState.Unset, "");
        try
        {
            if (!LocalPath(path)) return new(part, SetupState.Unknown, path);
            if (File.GetAttributes(path).HasFlag(FileAttributes.Directory) != directory)
                return new(part, SetupState.Invalid, path);
            if (directory) return new(part, SetupState.Present, path);
            var size = new FileInfo(path).Length;
            return new(part, size == 0 ? SetupState.Empty : SetupState.Present, path, size);
        }
        catch (Exception ex) when (ex is FileNotFoundException or DirectoryNotFoundException)
        { return new(part, SetupState.Missing, path); }
        catch (Exception ex) when (PathError(ex)) { return new(part, SetupState.Unknown, path); }
    }

    private static void CheckWorkflow(SetupDraft draft, List<SetupItem> items, CancellationToken token)
    {
        var name = draft.Video.WorkflowPath;
        try
        {
            var path = new VideoModelProfileCatalogStore(draft.Paths.ProjectRoot, draft.Paths.VideoModelProfilesFile)
                .ResolveWorkflowPath(name);
            var workflow = InspectPath(SetupPart.Workflow, path);
            if (workflow.State != SetupState.Present) { items.Add(workflow); return; }
            if (workflow.Bytes > 4 * 1024 * 1024) { items.Add(workflow with { State = SetupState.Unknown }); return; }
            using var file = File.OpenRead(path);
            var bytes = new byte[(int)workflow.Bytes!.Value];
            file.ReadExactly(bytes);
            using var json = JsonDocument.Parse(bytes.AsMemory(bytes.AsSpan().StartsWith("\uFEFF"u8) ? 3 : 0));
            var graph = json.RootElement;
            if (graph.TryGetProperty("prompt", out var prompt)) graph = prompt;
            if (graph.ValueKind != JsonValueKind.Object || !graph.EnumerateObject().Any()) throw new JsonException();
            items.Add(workflow);
            var weights = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var node in graph.EnumerateObject())
            {
                token.ThrowIfCancellationRequested();
                if (node.Value.ValueKind != JsonValueKind.Object || !node.Value.TryGetProperty("inputs", out var input)
                    || input.ValueKind != JsonValueKind.Object) continue;
                foreach (var entry in input.EnumerateObject())
                {
                    string[] dirs = entry.Name switch
                    {
                        "unet_name" => ["diffusion_models", "unet"], "clip_name" => ["text_encoders", "clip"],
                        "vae_name" => ["vae"], "ckpt_name" => ["checkpoints"], "lora_name" => ["loras"], _ => []
                    };
                    if (dirs.Length == 0 || entry.Value.ValueKind != JsonValueKind.String) continue;
                    var leaf = entry.Value.GetString()!;
                    if (!weights.Add(dirs[0] + "/" + leaf)) continue;
                    if (weights.Count > 32) { items.Add(new(SetupPart.Weight, SetupState.Unknown, "")); return; }
                    if (Path.IsPathRooted(leaf) || leaf.Contains(':') || leaf.Split('/', '\\').Any(p => p is "" or "." or ".."))
                    { items.Add(new(SetupPart.Weight, SetupState.Invalid, "")); continue; }
                    var choices = dirs.Select(dir => InspectPath(SetupPart.Weight,
                        Child(draft.Video.Service.ComfyUiRoot, "models", dir, leaf))).ToList();
                    items.Add(choices.FirstOrDefault(c => c.State == SetupState.Present)
                        ?? choices.FirstOrDefault(c => c.State != SetupState.Missing) ?? choices[0]);
                }
            }
            if (weights.Count == 0) items.Add(new(SetupPart.Weight, SetupState.Unknown, ""));
        }
        catch (Exception ex) when (PathError(ex) || ex is InvalidOperationException or JsonException)
        { items.Add(new(SetupPart.Workflow, SetupState.Invalid, name)); }
    }
}
