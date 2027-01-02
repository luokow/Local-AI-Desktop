using System.Text.Json;
using System.Text.Json.Nodes;

namespace QwenLocalChat.Core;

public sealed record AppPaths(
    string LocalChatRoot,
    string ProjectRoot,
    string RuntimeRoot,
    string SettingsFile,
    string SessionsFile,
    string VideoSessionsFile,
    string LogsRoot,
    string DiagnosticsRoot,
    string ModelServiceConfigFile,
    string ModelStartLockFile,
    string ModelLifecycleLogFile,
    string ModelLogFile,
    string McpServerScript,
    string VideoServiceConfigFile,
    string ModelProfilesFile,
    string VideoModelProfilesFile,
    string MemosConfigFile)
{
    public static AppPaths Discover()
        => Discover(AppContext.BaseDirectory);

    /// <summary>
    /// Discovers paths for an application launched from <paramref name="applicationBaseDirectory"/>.
    /// </summary>
    public static AppPaths Discover(string applicationBaseDirectory)
        => Discover(applicationBaseDirectory, initialize: true);

    // Resolve the exact same workspace as startup without copying templates or touching
    // settings before AppInstance has chosen a single owner.
    public static string? InstanceKey(string applicationBaseDirectory)
    {
        string root;
        try { root = Discover(applicationBaseDirectory, initialize: false).LocalChatRoot; }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidOperationException or ArgumentException)
        {
            // A recovery screen has no data stores to own. Registering an interim
            // AppInstance key and changing it after reconnect breaks reactivation.
            return null;
        }
        return InstanceKeyForRoot(root);
    }

    public static string InstanceKeyForRoot(string localChatRoot)
    {
        var canonical = Path.TrimEndingDirectorySeparator(localChatRoot).Replace('/', Path.DirectorySeparatorChar).ToUpperInvariant();
        var bytes = System.Text.Encoding.UTF8.GetBytes(canonical);
        return "QwenLocalChat.MainWindow." + Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes));
    }

    private static AppPaths Discover(string applicationBaseDirectory, bool initialize)
    {
        var overrideRoot = Environment.GetEnvironmentVariable("QWEN_LOCAL_CHAT_ROOT");
        if (!string.IsNullOrWhiteSpace(overrideRoot))
        {
            var localChatRoot = System.IO.Path.GetFullPath(overrideRoot);
            var projectRoot = new DirectoryInfo(localChatRoot).Parent?.FullName
                ?? throw new InvalidOperationException($"无法确定项目根目录：{localChatRoot}");
            return Create(localChatRoot, projectRoot, System.IO.Path.Combine(projectRoot, "runtime"));
        }

        string? applicationRoot = null;
        for (var current = new DirectoryInfo(applicationBaseDirectory); current is not null; current = current.Parent)
        {
            if (Directory.Exists(System.IO.Path.Combine(current.FullName, "Resources", "runtime")))
            {
                applicationRoot ??= current.FullName;
                if (File.Exists(System.IO.Path.Combine(current.FullName, "release-manifest.json"))
                    && File.Exists(System.IO.Path.Combine(current.FullName, "QwenLocalChat.WinUI.exe")))
                {
                    applicationRoot = current.FullName;
                    break;
                }
            }

            if (current.Name.Equals("local-chat", StringComparison.OrdinalIgnoreCase)
                && current.Parent is not null
                && Directory.Exists(System.IO.Path.Combine(current.Parent.FullName, "llama")))
            {
                var projectRoot = current.Parent.FullName;
                return Create(current.FullName, projectRoot, System.IO.Path.Combine(projectRoot, "runtime"));
            }
        }

        if (applicationRoot is null)
            throw new InvalidOperationException("找不到 Local AI 开发工作区或安装目录的 Resources\\runtime 模板。");
        var userRootOverride = Environment.GetEnvironmentVariable("LOCAL_AI_USER_ROOT");
        var userRoot = string.IsNullOrWhiteSpace(userRootOverride)
            ? System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Local AI")
            : System.IO.Path.GetFullPath(userRootOverride);
        return DiscoverInstalled(applicationRoot, userRoot, initialize);
    }

    /// <summary>
    /// Builds the per-user installation layout. Program files stay below
    /// <paramref name="applicationRoot"/>. Sessions, settings and mutable runtime config
    /// live below <paramref name="userRoot"/>.
    /// </summary>
    public static AppPaths DiscoverInstalled(string applicationRoot, string userRoot)
        => DiscoverInstalled(applicationRoot, userRoot, initialize: true);

    private static AppPaths DiscoverInstalled(string applicationRoot, string userRoot, bool initialize)
    {
        applicationRoot = System.IO.Path.GetFullPath(applicationRoot);
        userRoot = System.IO.Path.GetFullPath(userRoot);
        var packagedRuntime = System.IO.Path.Combine(applicationRoot, "Resources", "runtime");
        if (!Directory.Exists(packagedRuntime))
            throw new DirectoryNotFoundException($"安装包缺少 Resources\\runtime 模板：{packagedRuntime}");

        var localChatRoot = System.IO.Path.Combine(userRoot, "local-chat");
        var runtimeRoot = System.IO.Path.Combine(userRoot, "runtime");
        var workspacePointer = System.IO.Path.Combine(userRoot, "workspace.txt");
        if (TryReadLegacyWorkspace(workspacePointer, out var legacyLocalChatRoot))
        {
            var legacyProjectRoot = new DirectoryInfo(legacyLocalChatRoot).Parent?.FullName
                ?? throw new InvalidOperationException($"无法确定旧工作区项目根目录：{legacyLocalChatRoot}");
            return Create(
                legacyLocalChatRoot,
                legacyProjectRoot,
                System.IO.Path.Combine(legacyProjectRoot, "runtime"),
                System.IO.Path.Combine(legacyProjectRoot, "scripts", "mcp-server.mjs"));
        }
        if (initialize)
        {
            Directory.CreateDirectory(localChatRoot);
            Directory.CreateDirectory(runtimeRoot);
            SeedRuntimeDefaults(packagedRuntime, runtimeRoot, userRoot);
            SeedInstalledSettings(localChatRoot, userRoot);
            Environment.SetEnvironmentVariable(HanhuaCommand.WorkRootEnv, System.IO.Path.Combine(userRoot, "hanhua-work"));
        }
        return Create(
            localChatRoot,
            applicationRoot,
            runtimeRoot,
            System.IO.Path.Combine(applicationRoot, "Resources", "scripts", "mcp-server.mjs"));
    }

    private static AppPaths Create(string localChatRoot, string projectRoot, string runtimeRoot, string? mcpServerScript = null)
    {
        localChatRoot = System.IO.Path.GetFullPath(localChatRoot);
        projectRoot = System.IO.Path.GetFullPath(projectRoot);
        runtimeRoot = System.IO.Path.GetFullPath(runtimeRoot);
        return new AppPaths(
            localChatRoot,
            projectRoot,
            runtimeRoot,
            System.IO.Path.Combine(localChatRoot, "data", "settings.json"),
            System.IO.Path.Combine(localChatRoot, "data", "sessions.json"),
            System.IO.Path.Combine(localChatRoot, "data", "video-sessions.json"),
            System.IO.Path.Combine(localChatRoot, "logs"),
            System.IO.Path.Combine(localChatRoot, "diagnostics"),
            ResolveModelServiceConfigPath(runtimeRoot),
            System.IO.Path.Combine(runtimeRoot, "locks", "model-service-start.lock"),
            System.IO.Path.Combine(runtimeRoot, "logs", "model-service-lifecycle.jsonl"),
            System.IO.Path.Combine(localChatRoot, "diagnostics", "llama-local-chat.log"),
            mcpServerScript ?? System.IO.Path.Combine(projectRoot, "scripts", "mcp-server.mjs"),
            System.IO.Path.Combine(runtimeRoot, "video-service.json"),
            System.IO.Path.Combine(runtimeRoot, "model-profiles.json"),
            System.IO.Path.Combine(runtimeRoot, "video-model-profiles.json"),
            System.IO.Path.Combine(runtimeRoot, "config.yaml"));
    }

    private static string ResolveModelServiceConfigPath(string runtimeRoot)
    {
        var overridePath = Environment.GetEnvironmentVariable("MODEL_SERVICE_CONFIG_PATH");
        return string.IsNullOrWhiteSpace(overridePath)
            ? System.IO.Path.Combine(runtimeRoot, "model-service.json")
            : System.IO.Path.GetFullPath(overridePath);
    }

    private static void SeedRuntimeDefaults(string packagedRuntime, string userRuntime, string userRoot)
    {
        foreach (var (sourceName, destinationName) in new[]
        {
            ("model-service.example.json", "model-service.json"),
            ("model-profiles.example.json", "model-profiles.json"),
            ("video-model-profiles.example.json", "video-model-profiles.json"),
            ("video-service.example.json", "video-service.json"),
            ("config.example.yaml", "config.yaml"),
        })
        {
            var source = System.IO.Path.Combine(packagedRuntime, sourceName);
            var destination = System.IO.Path.Combine(userRuntime, destinationName);
            if (!File.Exists(source) || File.Exists(destination)) continue;
            CopyTemplate(source, destination, userRoot);
        }
    }

    private static void SeedInstalledSettings(string localChatRoot, string userRoot)
    {
        var dataRoot = System.IO.Path.Combine(localChatRoot, "data");
        Directory.CreateDirectory(dataRoot);
        var settingsPath = System.IO.Path.Combine(dataRoot, "settings.json");
        if (File.Exists(settingsPath)) return;
        var hanhuaData = Directory.CreateDirectory(System.IO.Path.Combine(userRoot, "hanhua"));
        File.WriteAllText(settingsPath, JsonSerializer.Serialize(new
        {
            startup_model = "none",
            hanhua_pack_root = hanhuaData.FullName,
            hanhua_use_bundled_editors = true,
        }, new JsonSerializerOptions { WriteIndented = true }) + Environment.NewLine);
    }

    private static void CopyTemplate(string source, string destination, string userRoot)
    {
        if (!source.EndsWith(".json", StringComparison.OrdinalIgnoreCase))
        {
            File.Copy(source, destination);
            return;
        }

        var root = JsonNode.Parse(File.ReadAllText(source))
            ?? throw new InvalidOperationException($"运行模板为空：{source}");
        ReplaceRelativeModelPaths(root, userRoot);
        File.WriteAllText(destination, root.ToJsonString(new JsonSerializerOptions { WriteIndented = true }) + Environment.NewLine);
    }

    private static void ReplaceRelativeModelPaths(JsonNode node, string userRoot)
    {
        if (node is JsonObject obj)
        {
            foreach (var property in obj.ToArray())
            {
                if (property.Key.Equals("model_path", StringComparison.Ordinal)
                    && property.Value is JsonValue value
                    && value.TryGetValue<string>(out var configured)
                    && IsRelativeModelPath(configured))
                {
                    obj[property.Key] = System.IO.Path.Combine(userRoot, configured.Replace('/', System.IO.Path.DirectorySeparatorChar));
                }
                else if (property.Value is not null)
                {
                    ReplaceRelativeModelPaths(property.Value, userRoot);
                }
            }
        }
        else if (node is JsonArray array)
        {
            foreach (var item in array)
                if (item is not null) ReplaceRelativeModelPaths(item, userRoot);
        }
    }

    private static bool IsRelativeModelPath(string configured)
        => !System.IO.Path.IsPathRooted(configured)
            && (configured.StartsWith("models/", StringComparison.OrdinalIgnoreCase)
                || configured.StartsWith("models\\", StringComparison.OrdinalIgnoreCase));

    private static bool TryReadLegacyWorkspace(string pointerPath, out string localChatRoot)
    {
        localChatRoot = "";
        if (!File.Exists(pointerPath)) return false;
        var configured = File.ReadAllText(pointerPath).Trim();
        if (string.IsNullOrWhiteSpace(configured)) return false;
        var full = System.IO.Path.GetFullPath(configured);
        if (!Directory.Exists(full))
            throw new MissingWorkspaceException(pointerPath, configured);
        localChatRoot = full;
        return true;
    }
}
