using System.Globalization;
using System.Security.Cryptography;

namespace QwenLocalChat.Core;

// Keep the secret out of record formatting, public properties and JSON exports.
public sealed class ChatApiConnection
{
    internal ChatApiConnection(ChatApiProfile profile, string apiKey)
        => (Profile, ApiKey) = (profile, apiKey);

    public ChatApiProfile Profile { get; }
    internal string ApiKey { get; }
    internal ApiUsageTarget? Usage { get; init; }

    internal ChatApiConnection AsTrial(ChatApiProfile? limited = null) => new(limited ?? Profile, ApiKey)
    {
        Usage = Usage is { } usage ? usage with { Trial = true, SessionId = null } : null
    };
}

/// <summary>Per-workspace encrypted catalogs. Session and queue state contain public profiles only.</summary>
public sealed partial class ChatApiStore
{
    private readonly string _path;
    private readonly WorkspaceKind _workspace;

    public ChatApiStore(string localChatRoot) : this(localChatRoot, WorkspaceKind.Chat) { }

    public ChatApiStore(string localChatRoot, WorkspaceKind workspace)
    {
        if (!Enum.IsDefined(workspace)) throw new ArgumentOutOfRangeException(nameof(workspace));
        _workspace = workspace;
        _path = Path.Combine(Path.GetFullPath(localChatRoot), "data", WorkspaceIdentity.Key(workspace) + "-api.bin");
    }

    public static bool Supports(WorkspaceKind workspace, ChatApiProtocol protocol) => workspace switch
    {
        WorkspaceKind.Chat => protocol is >= ChatApiProtocol.ChatCompletions and <= ChatApiProtocol.Responses,
        WorkspaceKind.Video => protocol == ChatApiProtocol.DashScopeVideo,
        WorkspaceKind.Image => protocol == ChatApiProtocol.OpenAIImages,
        WorkspaceKind.Hanhua => protocol is ChatApiProtocol.QwenMt or ChatApiProtocol.TranslationChat,
        _ => false,
    };

    public ChatApiProfile Require(string scopeId) => LoadAll().SingleOrDefault(p => p.ScopeId == scopeId) ??
        throw new InvalidOperationException(Pick("该连接已更改或删除，请重新选择 API 或切回本机。",
            "This connection changed or was removed. Select an API again or switch to local."));

    public LocalChatSettings TranslationSettings(LocalChatSettings settings, string scopeId, string? bundledRoot = null)
    {
        if (_workspace != WorkspaceKind.Hanhua) throw new InvalidOperationException();
        _ = Require(scopeId);
        return TranslationReviewSettings(settings, bundledRoot) with { HanhuaEngine = HanhuaEngineCodec.ToJson(HanhuaEngine.Aliyun),
            HanhuaCloudConfig = _path, HanhuaApiScope = scopeId };
    }

    public LocalChatSettings TranslationReviewSettings(LocalChatSettings settings, string? bundledRoot = null)
    {
        if (_workspace != WorkspaceKind.Hanhua) throw new InvalidOperationException();
        // A missing installed worker must not redirect a managed API request into
        // the user's work folder. Source builds can still use their configured tools.
        var pack = bundledRoot ?? HanhuaReviewTools.BundledRoot;
        if (bundledRoot is null && !Directory.Exists(pack)
            && !File.Exists(Path.Combine(AppContext.BaseDirectory, "release-manifest.json"))
            && !Directory.Exists(Path.Combine(AppContext.BaseDirectory, "Resources", "runtime")))
            pack = settings.HanhuaPackRoot;
        var tools = Path.Combine(pack, "tools");
        if (!File.Exists(Path.Combine(tools, "workspace_api.py")))
            throw new InvalidOperationException(Pick("汉化包不支持此连接，请选用本版随附的汉化包。",
                "This translation pack does not support managed APIs. Select the bundled pack."));
        // Reading saved local evidence does not require an active service or its key.
        return settings with { HanhuaApiPack = pack, HanhuaCloudConfig = "", HanhuaApiScope = null, HanhuaApiPolicy = null };
    }

    public IReadOnlyList<ChatApiProfile> LoadAll()
        => ReadCatalog().SelectMany(service => service.Models.Select(service.Profile)).ToArray();

    public ChatApiConnection Open(ChatApiProfile expected) => Open(expected, null);

    public ChatApiConnection OpenForChat(ChatApiProfile expected, ConversationSession owner)
    {
        if (_workspace != WorkspaceKind.Chat || expected.ScopeId != owner.ApiScopeId)
            throw new InvalidOperationException("This chat no longer uses the selected connection.");
        return Open(expected, owner.Id, !owner.IsTemporary);
    }

    public ChatApiConnection Open(ChatApiProfile expected, string? sessionId)
        => Open(expected, sessionId, true);

    private ChatApiConnection Open(ChatApiProfile expected, string? sessionId, bool recordUsage)
    {
        // Re-read just before dispatch. A name or sibling edit changes the service revision,
        // but has no effect on the submitted route, credential scope, or model options.
        var (service, model) = Resolve(ReadCatalog(), expected, editing: false);
        return new ChatApiConnection(service.Profile(model), service.ApiKey)
        {
            Usage = recordUsage ? new(Path.GetDirectoryName(_path)!, _workspace, sessionId) : null
        };
    }

    public ChatApiProfile SaveModel(ChatApiProfile? expected, bool addModel, string name,
        ChatApiProtocol protocol, string address, string model, string key, ChatApiOptions options,
        ApiModelEvidence? evidence = null)
        => Locked(() => SaveCurrent(ReadCatalog(), expected, addModel, name, protocol, address, model, key, options, evidence));

    public void RemoveModel(ChatApiProfile expected) => Remove(expected, wholeService: false);
    public void RemoveService(ChatApiProfile expected) => Remove(expected, wholeService: true);
    public void ClearUnreadable() => ClearCore(onlyUnreadable: true);

    // Compatibility for single-connection callers. Never guess a target in a catalog.
    public ChatApiProfile? Load() => SingleProfile(ReadCatalog());

    public ChatApiProfile Save(string address, string model, string key)
        => Locked(() =>
        {
            var catalog = ReadCatalog();
            var old = SingleProfile(catalog);
            var name = old is null || old.ServiceName == old.Endpoint.Authority ? "" : old.ServiceName;
            return SaveCurrent(catalog, old, false, name, old?.Protocol ?? ChatApiProtocol.ChatCompletions,
                address, model, key, old?.Options ?? new());
        });

    public void Clear() => ClearCore(onlyUnreadable: false);

    private static ChatApiProfile? SingleProfile(List<Service> catalog)
    {
        if (catalog.Count == 0) return null;
        if (catalog.Count != 1 || catalog[0].Models.Count != 1)
            throw new InvalidOperationException(Pick("有多个 API 模型，请先选择要操作的服务和模型。",
                "There are multiple API models. Select a service and model first."));
        return catalog[0].Profile(catalog[0].Models[0]);
    }

    private static (Service Service, ModelEntry Model) Resolve(List<Service> catalog, ChatApiProfile expected, bool editing)
    {
        ArgumentNullException.ThrowIfNull(expected);
        var service = catalog.Find(item => item.ServiceId == expected.ServiceId);
        var model = service?.Models.Find(item => item.ScopeId == expected.ScopeId);
        if (service is null || model is null || expected.Endpoint is not { IsAbsoluteUri: true }
            || service.Endpoint.AbsoluteUri != expected.Endpoint.AbsoluteUri
            || service.Protocol != expected.Protocol || model.Model != expected.Model || model.Options != expected.Options
            || editing && service.Revision != expected.Revision)
            throw new InvalidOperationException(Pick("API 连接已更改或清除，请重新选择连接。",
                "The API connection has changed or was cleared. Select the connection again."));
        return (service, model);
    }

    private Uri ParseServiceEndpoint(string address, ChatApiProtocol protocol)
    {
        if (!Supports(_workspace, protocol))
            throw new ArgumentException(Pick("请选择支持的 API 协议。", "Choose a supported API protocol."));
        var endpoint = ChatApiProtocolInfo.ParseEndpoint(address, protocol);
        if (ChatApiProtocolInfo.ParseEndpoint(endpoint.AbsoluteUri, protocol).AbsoluteUri != endpoint.AbsoluteUri)
            throw new ArgumentException(Pick("服务地址无法稳定解析，请核对路径。", "Check the service URL. Its path is ambiguous."));
        return endpoint;
    }

    private static string ResolveServiceKey(Service? previous, Uri endpoint, ChatApiProtocol protocol,
        string key, out bool sameRoute)
    {
        sameRoute = previous is not null && previous.Endpoint.AbsoluteUri == endpoint.AbsoluteUri
            && previous.Protocol == protocol;
        if (key == "")
        {
            if (previous is null || !sameRoute)
                throw new ArgumentException(Pick("新建服务、更换协议或更换地址时，请输入该服务的 API Key。",
                    "Enter the API key when creating a service or changing its protocol or address."));
            key = previous.ApiKey;
        }
        ValidateKey(key);
        return key;
    }

    private ChatApiProfile SaveCurrent(List<Service> catalog, ChatApiProfile? expected, bool addModel, string name,
        ChatApiProtocol protocol, string address, string model, string key, ChatApiOptions options,
        ApiModelEvidence? evidence = null)
    {
        if (expected is null && addModel)
            throw new ArgumentException(Pick("请先选择要添加模型的服务。", "Select a service before adding a model."));
        var previous = expected is null ? null : Resolve(catalog, expected, editing: true).Service;
        var endpoint = ParseServiceEndpoint(address, protocol);
        name = ServiceLabel(name, endpoint);
        model = ChatApiProtocolInfo.ValidateModel(model, protocol);
        ArgumentNullException.ThrowIfNull(options);
        ChatApiProtocolInfo.ValidateOptions(options, protocol);
        key = ResolveServiceKey(previous, endpoint, protocol, key, out var sameRoute);

        var models = previous?.Models.ToList() ?? [];
        var index = expected is null || addModel ? models.Count : models.FindIndex(item => item.ScopeId == expected.ScopeId);
        if (models.Where((_, i) => i != index).Any(item => item.Model == model))
            throw new ArgumentException(Pick("此服务已有同名模型，请选择该模型或输入其他模型 ID。",
                "This service already has that model. Select it or enter another model ID."));

        var rotateService = previous is null || !sameRoute || previous.ApiKey != key;
        var rotateModel = rotateService || index == models.Count || models[index].Model != model
            || models[index].Options != options;
        if (rotateService) ProtectVideoTrial(models);
        else if (rotateModel && index < models.Count) ProtectVideoTrial([models[index]]);
        var sameModel = !rotateService && index < models.Count && models[index].Model == model;
        var prior = sameModel ? models[index].Evidence : new ApiModelEvidence();
        var facts = evidence ?? (rotateModel ? new ApiModelEvidence(prior.Declaration) : prior);
        if (!rotateModel && facts != prior)
        {
            // Another window may have recorded a newer list or trial on this same saved scope.
            var declaration = prior.Declaration != null && (facts.Declaration == null ||
                prior.Declaration.ListedAt > facts.Declaration.ListedAt) ? prior.Declaration : facts.Declaration;
            facts = new(declaration, facts.Received | prior.Received,
                prior.LastReceivedAt > facts.LastReceivedAt ? prior.LastReceivedAt : facts.LastReceivedAt ?? prior.LastReceivedAt);
        }
        if (!rotateModel && previous is not null && previous.ServiceName == name)
        {
            if (facts != prior)
            {
                previous.Models[index] = models[index] with { Evidence = facts };
                WriteEvidence(catalog, []);
            }
            return previous.Profile(previous.Models[index]);
        }

        if (rotateService)
        {
            for (var i = 0; i < models.Count; i++)
            {
                if (i == index) continue;
                // A protocol change must also support all of the untouched siblings.
                var sibling = models[i];
                if (ChatApiProtocolInfo.ValidateModel(sibling.Model, protocol) != sibling.Model)
                    throw new ArgumentException(Pick("其他模型与所选协议不兼容。", "Another model is incompatible with this protocol."));
                ChatApiProtocolInfo.ValidateOptions(sibling.Options, protocol);
                models[i] = sibling with { ScopeId = NewId(), Evidence = new() };
            }
        }
        var entry = new ModelEntry(model, rotateModel ? NewId() : models[index].ScopeId, options) { Evidence = facts };
        if (index == models.Count) models.Add(entry);
        else models[index] = entry;
        var updated = new Service(previous?.ServiceId ?? NewId(), NewId(), name, protocol, endpoint, key, models);
        if (previous is null) catalog.Add(updated);
        else catalog[catalog.IndexOf(previous)] = updated;
        if (facts != prior || rotateModel && facts != new ApiModelEvidence())
            WriteEvidence(catalog, previous?.Models ?? []);
        WriteCatalog(catalog);
        return updated.Profile(entry);
    }

    private void Remove(ChatApiProfile expected, bool wholeService)
        => Locked(() =>
        {
            var catalog = ReadCatalog();
            var (service, model) = Resolve(catalog, expected, editing: true);
            ProtectVideoTrial(wholeService ? service.Models : [model]);
            if (wholeService) catalog.Remove(service);
            else
            {
                if (service.Models.Count == 1)
                    throw new InvalidOperationException(Pick("这是此服务的最后一个模型。请改用删除服务。",
                        "This is the last model. Delete the service instead."));
                service.Models.Remove(model);
                service.Revision = NewId();
            }
            if (catalog.Count == 0) File.Delete(_path);
            else WriteCatalog(catalog);
            return true;
        });

    private void ClearCore(bool onlyUnreadable)
        => Locked(() =>
        {
            try
            {
                var catalog = ReadCatalog();
                if (onlyUnreadable)
                    throw new InvalidOperationException(Pick("没有损坏的 API 配置可清除，请重新打开连接列表。",
                        "No damaged API configuration was found. Reopen the connection list."));
                if (SingleProfile(catalog) is null) return false;
                ProtectVideoTrial(catalog[0].Models);
            }
            catch (UnreadableCatalogException)
            {
                // The user explicitly chose recovery. Read/access errors and newer formats do not qualify.
            }
            File.Delete(_path);
            return true;
        });

    private T Locked<T>(Func<T> update)
    {
        try
        {
            using var lease = PresetFile.LockForUpdate(_path);
            return update();
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or CryptographicException)
        {
            throw new IOException(Pick("无法更新 API 连接，请检查当前 Windows 账户、工作区权限和文件占用后重试。",
                "Could not update API connections. Check your Windows account, workspace access and file locks."));
        }
    }

    private static string NewId() => Guid.NewGuid().ToString("N");

    private static string ServiceLabel(string? name, Uri endpoint)
    {
        if (name is not null && name.Any(char.IsControl))
            throw new ArgumentException(Pick("服务名称不能包含换行或控制字符。", "Use a service name without control characters."));
        return string.IsNullOrWhiteSpace(name) ? endpoint.Authority : name.Trim();
    }

    private static void ValidateKey(string? key)
    {
        if (string.IsNullOrEmpty(key) || key.Any(c => c is < '!' or > '~'))
            throw new ArgumentException(Pick("API Key 请使用可打印的英文字符，不含空格或换行。",
                "Use a printable ASCII API key without spaces or line breaks."));
    }

    private static string Pick(string chinese, string english)
        => CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "en" ? english : chinese;
}
