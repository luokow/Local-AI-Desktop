using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed partial class ChatApiStore
{
    // Version 1 was the unversioned .107 single connection. Never rewrite it while reading.
    private const int CatalogVersion = 2;
    private sealed record ModelEntry(string Model, string ScopeId, ChatApiOptions Options)
    {
        internal ApiModelEvidence Evidence { get; init; } = new();
    }

    // A service is deliberately not a record: its key must never appear in ToString().
    private sealed class Service(string id, string revision, string name, ChatApiProtocol protocol,
        Uri endpoint, string apiKey, List<ModelEntry> models)
    {
        public string ServiceId { get; } = id;
        public string Revision { get; set; } = revision;
        public string ServiceName { get; } = name;
        public ChatApiProtocol Protocol { get; } = protocol;
        public Uri Endpoint { get; } = endpoint;
        internal string ApiKey { get; } = apiKey;
        public List<ModelEntry> Models { get; } = models;

        public ChatApiProfile Profile(ModelEntry model) => new(Endpoint, model.Model, model.ScopeId)
        {
            ServiceId = this.ServiceId, Revision = this.Revision, ServiceName = this.ServiceName,
            Protocol = this.Protocol, Options = model.Options, Evidence = model.Evidence,
            ContextWindowTokens = model.Evidence.Declaration?.ContextWindowTokens,
            AcceptsImages = model.Evidence.Declaration?.AcceptsImages
        };
    }

    public sealed class UnreadableCatalogException() : InvalidOperationException(Pick(
        "无法解密或读取 API 连接。请使用原 Windows 账户，或清除后重新配置。",
        "Could not unlock the API connections. Use the original Windows account or clear them and set them up again.")) { }

    private sealed class UnsupportedCatalogException() : InvalidOperationException(Pick(
        "此 API 配置由其他版本保存。请使用相应版本打开，原文件未更改。",
        "This API configuration uses another version. Open it with the matching app. The file was not changed.")) { }

    private List<Service> ReadCatalog()
    {
        try
        {
            var ciphertext = PresetFile.ReadBytes(_path);
            if (ciphertext is null) return [];
            var clear = UserProtection.Transform(ciphertext, protect: false);
            try
            {
                using var document = JsonDocument.Parse(clear);
                var root = document.RootElement;
                if (!root.TryGetProperty("Version", out var version))
                    return _workspace == WorkspaceKind.Chat ? AttachEvidence([ReadLegacy(root)]) : throw new JsonException();
                if (version.GetInt32() != CatalogVersion) throw new UnsupportedCatalogException();
                RequireFields(root, "Version", "Services");
                var services = new List<Service>();
                var ids = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                var scopes = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                foreach (var item in root.GetProperty("Services").EnumerateArray())
                {
                    var service = ReadService(item, scopes);
                    if (!Supports(_workspace, service.Protocol) || !ids.Add(service.ServiceId)) throw new JsonException();
                    services.Add(service);
                }
                if (services.Count == 0) throw new JsonException();
                return AttachEvidence(services);
            }
            finally { CryptographicOperations.ZeroMemory(clear); }
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            throw new IOException(Pick("无法读取 API 连接，请检查文件是否被占用或缺少读取权限。",
                "Could not read the API connections. Check whether the file is locked or access is denied."));
        }
        catch (UnsupportedCatalogException) { throw; }
        catch (Exception error) when (error is CryptographicException or JsonException or ArgumentException
            or FormatException or KeyNotFoundException or InvalidOperationException)
        {
            // Do not expose platform errors, raw input or private deserialization diagnostics.
            throw new UnreadableCatalogException();
        }
    }

    private static Service ReadLegacy(JsonElement root)
    {
        RequireFields(root, "Endpoint", "Model", "ScopeId", "ApiKey");
        const ChatApiProtocol protocol = ChatApiProtocol.ChatCompletions;
        var endpoint = ChatApiProtocolInfo.ParseEndpoint(root.GetProperty("Endpoint").GetString(), protocol);
        var model = ChatApiProtocolInfo.ValidateModel(root.GetProperty("Model").GetString(), protocol);
        var scope = ReadId(root, "ScopeId");
        var key = root.GetProperty("ApiKey").GetString();
        ValidateKey(key);
        // Deterministic identity is needed across separate reads before the first actual edit.
        return new Service(scope, scope, endpoint.Authority, protocol, endpoint, key!, [new(model, scope, new())]);
    }

    private static Service ReadService(JsonElement item, HashSet<string> scopes)
    {
        RequireFields(item, "ServiceId", "Revision", "ServiceName", "Protocol", "Endpoint", "ApiKey", "Models");
        var id = ReadId(item, "ServiceId");
        var revision = ReadId(item, "Revision");
        var rawProtocol = item.GetProperty("Protocol").GetString();
        if (!Enum.TryParse<ChatApiProtocol>(rawProtocol, out var protocol) || !Enum.IsDefined(protocol)
            || protocol.ToString() != rawProtocol)
            throw new JsonException();
        var address = item.GetProperty("Endpoint").GetString();
        var endpoint = ChatApiProtocolInfo.ParseEndpoint(address, protocol);
        var name = item.GetProperty("ServiceName").GetString();
        if (endpoint.AbsoluteUri != address || name != ServiceLabel(name, endpoint)) throw new JsonException();
        var key = item.GetProperty("ApiKey").GetString();
        ValidateKey(key);
        var models = new List<ModelEntry>();
        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var model in item.GetProperty("Models").EnumerateArray())
        {
            RequireFields(model, "Model", "ScopeId", "Options");
            var scope = ReadId(model, "ScopeId");
            var rawModel = model.GetProperty("Model").GetString();
            var value = ChatApiProtocolInfo.ValidateModel(rawModel, protocol);
            if (value != rawModel || !names.Add(value) || !scopes.Add(scope)) throw new JsonException();
            var settings = model.GetProperty("Options");
            RequireFields(settings, "MaxTokens", "Temperature", "Stream");
            var options = settings.Deserialize<ChatApiOptions>() ?? throw new JsonException();
            ChatApiProtocolInfo.ValidateOptions(options, protocol);
            models.Add(new ModelEntry(value, scope, options));
        }
        if (models.Count == 0) throw new JsonException();
        return new Service(id, revision, name!, protocol, endpoint, key!, models);
    }

    private static string ReadId(JsonElement item, string field)
    {
        var value = item.GetProperty(field).GetString();
        if (value is null || value.Length != 32 || !Guid.TryParseExact(value, "N", out _))
            throw new JsonException();
        return value;
    }

    private static void RequireFields(JsonElement item, params string[] fields)
    {
        // Counting as well as looking up all required properties rejects duplicates and unknown data.
        if (item.EnumerateObject().Count() != fields.Length || fields.Any(field => !item.TryGetProperty(field, out _)))
            throw new JsonException();
    }

    private void WriteCatalog(List<Service> catalog)
    {
        var clear = JsonSerializer.SerializeToUtf8Bytes(new
        {
            Version = CatalogVersion,
            Services = catalog.Select(service => new
            {
                service.ServiceId, service.Revision, service.ServiceName,
                Protocol = service.Protocol.ToString(), Endpoint = service.Endpoint.AbsoluteUri,
                service.ApiKey, service.Models
            })
        });
        try { WriteProtected(_path, UserProtection.Transform(clear, protect: true)); }
        finally { CryptographicOperations.ZeroMemory(clear); }
    }

    private static void WriteProtected(string path, byte[] ciphertext)
    {
        var temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        var created = false;
        try
        {
            using (var stream = File.Open(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                created = true;
                stream.Write(ciphertext);
                stream.Flush(flushToDisk: true);
            }
            File.Move(temporary, path, overwrite: true);
            created = false;
        }
        finally
        {
            if (created) File.Delete(temporary);
        }
    }

    private static class UserProtection
    {
        // DPAPI defaults to the current user. Do not enable machine-wide protection or UI prompts.
        private const uint UiForbidden = 1;

        [StructLayout(LayoutKind.Sequential)]
        private struct Blob
        {
            internal int Size;
            internal IntPtr Data;
        }

        [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
        [DllImport("crypt32.dll", ExactSpelling = true)]
        private static extern bool CryptProtectData(ref Blob input, IntPtr description, IntPtr entropy,
            IntPtr reserved, IntPtr prompt, uint flags, out Blob output);

        [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
        [DllImport("crypt32.dll", ExactSpelling = true, SetLastError = true)]
        private static extern bool CryptUnprotectData(ref Blob input, IntPtr description, IntPtr entropy,
            IntPtr reserved, IntPtr prompt, uint flags, out Blob output);

        [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
        [DllImport("kernel32.dll", ExactSpelling = true)]
        private static extern IntPtr LocalFree(IntPtr memory);

        internal static byte[] Transform(byte[] source, bool protect)
        {
            if (!OperatingSystem.IsWindows() || source.Length == 0) throw new CryptographicException();
            var pinned = GCHandle.Alloc(source, GCHandleType.Pinned);
            var output = default(Blob);
            try
            {
                var input = new Blob { Size = source.Length, Data = pinned.AddrOfPinnedObject() };
                var ok = protect
                    ? CryptProtectData(ref input, 0, 0, 0, 0, UiForbidden, out output)
                    : CryptUnprotectData(ref input, 0, 0, 0, 0, UiForbidden, out output);
                if (!ok && !protect && Marshal.GetLastPInvokeError() is 5 or 32 or 33)
                    throw new UnauthorizedAccessException();
                if (!ok || output.Data == IntPtr.Zero || output.Size <= 0) throw new CryptographicException();
                var result = new byte[output.Size];
                Marshal.Copy(output.Data, result, 0, result.Length);
                return result;
            }
            finally
            {
                pinned.Free();
                if (output.Data != IntPtr.Zero)
                {
                    try
                    {
                        if (!protect && output.Size > 0)
                            Marshal.Copy(new byte[output.Size], 0, output.Data, output.Size);
                    }
                    finally { LocalFree(output.Data); }
                }
            }
        }
    }
}
