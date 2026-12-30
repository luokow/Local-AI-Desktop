using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class ChatApiPreviewTests
{
    private const ChatApiProtocol Chat = ChatApiProtocol.ChatCompletions;
    private const string Host = "https://preview.invalid/tenant/v1";
    private const string KeyA = "preview-synthetic-alpha-947";
    private const string KeyB = "preview-synthetic-bravo-368";
    private const string Draft = "preview-synthetic-draft-599";

    public static async Task DraftLifecycle()
    {
        using var folder = new Folder();
        using var server = new TcpListener(IPAddress.Loopback, 0);
        server.Start();
        var url = $"http://127.0.0.1:{((IPEndPoint)server.LocalEndpoint).Port}/tenant/v1";
        var store = folder.Open();
        await ReceiveKey(server, store.OpenPreview(null, Chat, url, Draft), Draft);
        Check(!File.Exists(folder.Vault), "A new service preview created a vault");
        var a = store.SaveModel(null, false, "Gateway", Chat, url, "M1", KeyA, new());
        var b = store.SaveModel(null, false, "Gateway", Chat, url, "M1", KeyB, new());
        var original = File.ReadAllBytes(folder.Vault);
        var list = store.OpenPreview(a, Chat, url + "/", "");
        Check(list.Profile.Model == "" && list.Profile.ScopeId != a.ScopeId,
            "A directory lookup inherited the selected chat model or scope");
        await ReceiveKey(server, list, KeyA);
        var trial = store.OpenPreview(a, Chat, url, "", " M2 ", new(51, 0.25, true));
        Check(trial.Profile.Model == "M2" && trial.Profile.Options == new ChatApiOptions(51, 0.25, true)
            && trial.Profile.ScopeId != list.Profile.ScopeId && trial.Profile.ScopeId != a.ScopeId,
            "Trial options, model or scope were not isolated");
        Redacted(trial);
        // Discarding the editor needs no rollback, including after a temporary key override.
        Check(folder.Open().LoadAll().SequenceEqual(new[] { a, b }), "A discarded M2 replaced M1");
        await ReceiveKey(server, store.OpenPreview(b, Chat, url, ""), KeyB);
        await ReceiveKey(server, store.OpenPreview(a, Chat, url, Draft), Draft);
        await ReceiveKey(server, store.OpenPreview(a, Chat, url, ""), KeyA);
        folder.Intact(original);

        var m2 = store.SaveModel(a, true, "Gateway", Chat, url, "M2", "", trial.Profile.Options);
        var reopened = folder.Open().LoadAll();
        Check(reopened.Count == 3 && reopened[0] == (a with { Revision = m2.Revision })
            && reopened[1] == m2 && m2.Model == "M2" && m2.ServiceId == a.ServiceId
            && m2.ScopeId != trial.Profile.ScopeId && reopened[2] == b,
            "An explicit add did not preserve M1 and the other account");
    }

    public static Task RouteAndInputs()
    {
        using var folder = new Folder();
        var store = folder.Open();
        var a = store.Save(Host, "M1", KeyA);
        var original = File.ReadAllBytes(folder.Vault);
        const string equivalent = "https://PREVIEW.invalid:443/tenant/v1/chat/completions/";
        var canonical = store.OpenPreview(a, Chat, equivalent, "");
        Check(canonical.Profile.Endpoint.AbsoluteUri == Host + "/chat/completions",
            "Equivalent endpoint did not use the canonical URL");
        Reject<ArgumentException>(() => store.OpenPreview(null, Chat, Host, ""));
        foreach (var address in new[] { Host + "/other", "https://preview.invalid/Tenant/v1",
                     "https://preview.invalid:8443/tenant/v1", "https://other.invalid/tenant/v1" })
            Reject<ArgumentException>(() => store.OpenPreview(a, Chat, address, ""));
        // Same effective path, different authorization scheme.
        Reject<ArgumentException>(() => store.OpenPreview(a, ChatApiProtocol.XApiKeyChat, Host, "", "M1"));
        var moved = store.OpenPreview(a, ChatApiProtocol.XApiKeyChat, Host + "/other", Draft, "M2");
        Check(moved.Profile.Protocol == ChatApiProtocol.XApiKeyChat && moved.Profile.Model == "M2"
            && moved.Profile.Endpoint.AbsoluteUri == Host + "/other/chat/completions",
            "The draft was silently tested against the original route");
        Redacted(moved);

        foreach (var address in new[] { "http://remote.invalid", Host + "?key=" + Draft,
                     "https://" + Draft + "@preview.invalid", Host + "#" + Draft, Host + "%0D%0A" })
            Reject<ArgumentException>(() => store.OpenPreview(a, Chat, address, Draft));
        Reject<ArgumentException>(() => store.OpenPreview(a, (ChatApiProtocol)99, Host, Draft));
        foreach (var key in new[] { " ", Draft + "\r\n", Draft + " unexpected" })
            Reject<ArgumentException>(() => store.OpenPreview(a, Chat, Host, key));
        foreach (var model in new[] { "", " ", "invalid\n" + Draft })
            Reject<ArgumentException>(() => store.OpenPreview(a, Chat, Host, "", model));
        Reject<ArgumentException>(() => store.OpenPreview(a, Chat, Host, "", "M1", new(MaxTokens: 0)));
        Reject<ArgumentException>(() => store.OpenPreview(a, ChatApiProtocol.Anthropic, Host, Draft,
            "M1", new(Temperature: 1.1)));
        Reject<ArgumentException>(() => store.OpenPreview(null, ChatApiProtocol.Gemini, Host, Draft, "models/../other"));
        var gemini = store.OpenPreview(null, ChatApiProtocol.Gemini, Host + "/models", Draft, "models/M2");
        Check(gemini.Profile.Model == "M2" && gemini.Profile.Endpoint.AbsoluteUri == Host,
            "Model trials skipped protocol-specific normalization");
        folder.Intact(original);
        return Task.CompletedTask;
    }

    public static Task StaleEditor()
    {
        using var folder = new Folder();
        var store = folder.Open();
        var a = store.Save(Host, "M1", KeyA);
        var b = store.SaveModel(null, false, a.ServiceName, Chat, Host, "M1", KeyB, new());
        Reject<InvalidOperationException>(() => store.OpenPreview(a with { ScopeId = b.ScopeId }, Chat, Host, ""));
        Reject<InvalidOperationException>(() => store.OpenPreview(a with { ServiceId = b.ServiceId }, Chat, Host, ""));
        var other = folder.Open();
        var renamed = other.SaveModel(a, false, "New label", Chat, Host, "M1", "", new());
        Check(renamed.ScopeId == a.ScopeId && store.Open(a).Profile == renamed,
            "A display-only change should still allow a queued chat");
        var original = File.ReadAllBytes(folder.Vault);
        Reject<InvalidOperationException>(() => store.OpenPreview(a, Chat, Host, ""));
        Reject<InvalidOperationException>(() => store.OpenPreview(a, Chat, Host, Draft, "M2"));
        var current = store.OpenPreview(renamed, Chat, Host, "", "M1");
        Check(current.Profile.ScopeId != renamed.ScopeId, "Trial inherited the chat history scope");
        Reject<InvalidOperationException>(() => store.Open(current.Profile));
        folder.Intact(original);
        other.RemoveService(renamed);
        Reject<InvalidOperationException>(() => store.OpenPreview(renamed, Chat, Host, ""));
        Check(folder.Open().Load() == b, "Removing A changed the same-named model on B");
        return Task.CompletedTask;
    }

    public static Task LegacyReadOnly()
    {
        using var folder = new Folder();
        const string scope = "753df4f80287478a8decea1e83f580cd";
        var original = folder.Seed(new { Endpoint = Host + "/chat/completions", Model = "M1",
            ScopeId = scope, ApiKey = KeyA });
        var store = folder.Open();
        var a = store.LoadAll().Single();
        Check(a.ScopeId == scope && a.Model == "M1", "Legacy fixture has the wrong route");
        using (File.Open(folder.Vault, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            Redacted(store.OpenPreview(a, Chat, Host, ""));
            var trial = store.OpenPreview(a, Chat, Host, "", "M2");
            Check(trial.Profile.Model == "M2" && trial.Profile.ScopeId != scope,
                "A read-only legacy profile could not preview another model");
        }
        folder.Intact(original);
        Check(folder.Open().Load() == a, "Preview changed the .107 connection on reopen");
        return Task.CompletedTask;
    }

    private static void Reject<T>(Action operation) where T : Exception
    {
        try { operation(); }
        catch (T error)
        {
            Redacted(error.ToString());
            return;
        }
        throw new InvalidOperationException("A stale or invalid preview was allowed");
    }

    // Observe the public connection at its consumer. Never access the internal key or log headers.
    private static async Task ReceiveKey(TcpListener server, ChatApiConnection preview, string wanted)
    {
        Redacted(preview);
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        var token = limit.Token;
        var call = ChatApiClient.ListModelsAsync(preview, TimeSpan.FromSeconds(8), token);
        var accept = server.AcceptTcpClientAsync(token).AsTask();
        if (await Task.WhenAny(call, accept) == call)
        {
            await call;
            throw new InvalidOperationException("Directory finished without reaching the test listener");
        }
        using var peer = await accept;
        using var stream = peer.GetStream();
        using var reader = new StreamReader(stream, Encoding.ASCII, leaveOpen: true);
        var request = await reader.ReadLineAsync(token);
        var credentials = new List<string>();
        while (await reader.ReadLineAsync(token) is { Length: > 0 } line)
        {
            if (line.StartsWith("Authorization:", StringComparison.OrdinalIgnoreCase))
                credentials.Add(line["Authorization:".Length..].Trim());
        }
        const string body = """{"data":[{"id":"M1"},{"id":"M2"}]}""";
        var response = $"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {body.Length}\r\nConnection: close\r\n\r\n{body}";
        await stream.WriteAsync(Encoding.ASCII.GetBytes(response), token);
        var models = await call;
        Check(request == "GET /tenant/v1/models HTTP/1.1" && credentials.Count == 1
            && credentials[0] == "Bearer " + wanted && models.Models.Contains("M2"),
            "The preview used another account, ignored a draft key or sent the wrong directory request");
    }

    private static void Redacted(ChatApiConnection connection)
    {
        Redacted(connection.ToString() ?? "");
        Redacted(connection.Profile.ToString());
        Redacted(JsonSerializer.Serialize(connection, new JsonSerializerOptions { IncludeFields = true }));
    }

    private static void Redacted(string text)
        => Check(!text.Contains(KeyA) && !text.Contains(KeyB) && !text.Contains(Draft),
            "A preview credential appeared in public output");

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    private sealed class Folder : IDisposable
    {
        private readonly DirectoryInfo _root = Directory.CreateTempSubdirectory("local-ai-preview-");
        public string Vault => Path.Combine(_root.FullName, "data", "chat-api.bin");
        public ChatApiStore Open() => new(_root.FullName);
        public void Dispose() => _root.Delete(recursive: true);
        // Same independent Windows .107 fixture as ChatApiCatalogTests.
        public byte[] Seed(object document)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(Vault)!);
            var plaintext = JsonSerializer.SerializeToUtf8Bytes(document);
            var pin = GCHandle.Alloc(plaintext, GCHandleType.Pinned);
            var output = default(Blob);
            try
            {
                var input = new Blob { Length = plaintext.Length, Data = pin.AddrOfPinnedObject() };
                if (!CryptProtectData(ref input, 0, 0, 0, 0, 1, out output))
                    throw new CryptographicException("Could not create the isolated .107 sample");
                var bytes = new byte[output.Length];
                Marshal.Copy(output.Data, bytes, 0, bytes.Length);
                File.WriteAllBytes(Vault, bytes);
                return bytes;
            }
            finally
            {
                CryptographicOperations.ZeroMemory(plaintext);
                pin.Free();
                if (output.Data != IntPtr.Zero) LocalFree(output.Data);
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct Blob
        {
            public int Length;
            public IntPtr Data;
        }

        [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
        [DllImport("crypt32.dll", ExactSpelling = true)]
        private static extern bool CryptProtectData(ref Blob input, IntPtr description, IntPtr entropy,
            IntPtr reserved, IntPtr prompt, uint flags, out Blob output);

        [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
        [DllImport("kernel32.dll", ExactSpelling = true)]
        private static extern IntPtr LocalFree(IntPtr memory);

        public void Intact(byte[] expected)
            => Check(File.ReadAllBytes(Vault).SequenceEqual(expected), "A preview rewrote the vault");
    }
}
