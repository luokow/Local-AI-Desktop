using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class ChatApiCatalogTests
{
    private const string Host = "https://edge-a.invalid/v1";
    private const string Route = Host + "/chat/completions";
    private const string Other = "https://edge-b.invalid/v1";
    private const string KeyA = "synthetic-legacy-ALPHA-17";
    private const string KeyB = "synthetic-external-BRAVO-28";
    private const string KeyC = "synthetic-rotated-CHARLIE-39";
    private const string Scope = "843b84a602e0443ca59edb29e473ec96";
    private const ChatApiProtocol Chat = ChatApiProtocol.ChatCompletions;

    public static void GeminiCatalogRoundTrip()
    {
        using var folder = new Folder();
        var store = folder.Open();
        var a = store.Save(Host, "a", KeyA);
        var a2 = store.SaveModel(a, true, "A", Chat, Host, "a-2", "", new());
        foreach (var (typed, normalized) in new[]
        {
            ("https://generativelanguage.googleapis.com/models", "https://generativelanguage.googleapis.com/v1beta"),
            ("http://127.0.0.1:13213/v1beta//models/", "http://127.0.0.1:13213/v1beta"),
            ("https://gateway.invalid/mirrors/v1beta", "https://gateway.invalid/mirrors/v1beta")
        })
        {
            var b = store.SaveModel(null, false, "B", ChatApiProtocol.Gemini, typed, "a", KeyB, new());
            var current = folder.Open();
            Check(current.LoadAll().Count == 3 && current.Open(b).Profile.Endpoint.AbsoluteUri == normalized,
                "Gemini base address was not stable on disk");
            Check(current.Open(a).Profile.ScopeId == a.ScopeId && current.Open(a2).Profile == a2,
                "Adding a Gemini route invalidated another service");
            current.RemoveService(b);
        }
    }

    public static void LegacyUpgradeKeepsScope()
    {
        using var folder = new Folder();
        // This is the complete unversioned .107 document, independently protected by Windows.
        var original = folder.Seed(new { Endpoint = Route, Model = "alpha", ScopeId = Scope, ApiKey = KeyA });
        var store = folder.Open();
        var a = store.LoadAll().Single();
        Check(a.ScopeId == Scope && a.Endpoint.AbsoluteUri == Route && a.Model == "alpha"
            && a.Protocol == Chat && a.Options == new ChatApiOptions(), "A legacy chat lost its identity or defaults");
        Check(store.Open(a).Profile == a && store.Load() == a, "The original connection cannot be reopened");
        Check(store.Save(Host + "/", "alpha", "") == a
            && store.SaveModel(a, false, a.ServiceName, Chat, Host, "alpha", KeyA, new()) == a,
            "An unchanged legacy connection was replaced");
        folder.Intact(original);
        var sibling = store.SaveModel(a, true, a.ServiceName, Chat, Host, "beta", "", new(Stream: false));
        var reopened = folder.Open();
        var current = reopened.LoadAll();
        Check(current.Count == 2 && current[0].ScopeId == Scope && current[1] == sibling
            && sibling.ServiceId == a.ServiceId && sibling.ScopeId != Scope
            && sibling.Options.Stream == false && current[0].Revision == sibling.Revision
            && sibling.Revision != a.Revision, "Adding a model lost the old chat or reused its scope");
        Check(reopened.Open(a).Profile == current[0], "An unrelated addition invalidated a queued legacy turn");
        var same = reopened.SaveModel(current[0], false, a.ServiceName, Chat, Host, "alpha", KeyA, new());
        Check(same == current[0], "The original key was not retained");
        folder.Protected(current);
        File.WriteAllBytes(folder.Vault, original);
        Check(folder.Open().Load() == a, "The pre-upgrade protected file is no longer sufficient to restore A");
    }

    public static void IsolatedServicesAndRevisions()
    {
        using var folder = new Folder();
        var store = folder.Open();
        var a = store.SaveModel(null, false, "Gateway", Chat, Host, "alpha", KeyA, new());
        var otherWindow = folder.Open();
        Reject(() => otherWindow.SaveModel(null, false, "Gateway", Chat, Host, "alpha", "", new()));
        Reject(() => otherWindow.SaveModel(null, true, "Gateway", Chat, Host, "alpha", KeyA, new()));
        var b = otherWindow.SaveModel(null, false, "Gateway", Chat, Other, "alpha", KeyB, new());
        var a2 = store.SaveModel(a, true, "Gateway", Chat, Host, "beta", "", new());
        var list = otherWindow.LoadAll();
        Check(list.Count == 3 && list[0].ScopeId == a.ScopeId && list[1] == a2 && list[2] == b
            && a.ServiceId != b.ServiceId && b.ScopeId != a.ScopeId, "Services collided or models were reordered");
        var saved = File.ReadAllBytes(folder.Vault);
        Reject(() => otherWindow.RemoveService(a));
        Reject(() => otherWindow.RemoveModel(a));
        Reject(() => otherWindow.SaveModel(a, false, "Old editor", Chat, Host, "alpha", KeyC, new()));
        Reject(() => otherWindow.SaveModel(a, true, "Gateway", Chat, Host, "old", "", new()));
        Reject(() => store.SaveModel(a2, true, "Gateway", Chat, Host, "alpha", "", new()));
        Reject(() => store.SaveModel(a2, false, "Gateway", Chat, Host, "alpha", "", new()));
        Reject(() => store.SaveModel(a2, false, "Gateway", Chat, Other, "beta", "", new()));
        Reject(() => store.SaveModel(a2, false, "Gateway", ChatApiProtocol.OpenAIChat, Host, "beta", "", new()));
        Reject(() => store.SaveModel(a2, false, "Gateway", (ChatApiProtocol)999, Host, "beta", KeyC, new()));
        Reject(() => store.SaveModel(a2, false, "Gateway", Chat, Host, "beta", KeyC + "\r\n", new()));
        Reject(() => store.SaveModel(a2, false, "Gateway", Chat, Host, "beta", "", new(MaxTokens: -1)));
        Reject(() => store.Open(a with { ServiceId = b.ServiceId }));
        Reject(() => store.Open(a with { Protocol = ChatApiProtocol.OpenAIChat }));
        Reject(() => store.Open(a with { Options = new(Stream: true) }));
        Reject(() => store.Save(Host, "alpha", KeyA));
        Reject(store.Clear);
        Reject(store.ClearUnreadable);
        folder.Intact(saved);

        var renamed = store.SaveModel(a2, false, "Renamed service", Chat, Host, "beta", "", new());
        var now = otherWindow.LoadAll();
        Check(renamed.ScopeId == a2.ScopeId && renamed.Revision != a2.Revision
            && now[0].ServiceName == "Renamed service" && now[0].ScopeId == a.ScopeId
            && now[1] == renamed && now[2] == b, "Renaming a service broke existing histories");
        Check(store.Open(a).Profile == now[0] && store.Open(a2).Profile == renamed,
            "A queued turn could not follow a display-only edit");
        Check(otherWindow.SaveModel(b, false, "Gateway", Chat, Other, "alpha", KeyB, new()) == b
            && otherWindow.SaveModel(renamed, false, "Renamed service", Chat, Host, "beta", KeyA, new()) == renamed,
            "A sibling or another service acquired the wrong key");
        folder.Protected(now);
    }

    public static void RouteAndModelChanges()
    {
        using var folder = new Folder();
        var store = folder.Open();
        var a = store.SaveModel(null, false, "Gateway", Chat, Host, "alpha", KeyA, new());
        var sibling = store.SaveModel(a, true, "Gateway", Chat, Host, "beta", "", new());
        var b = store.SaveModel(null, false, "Gateway", Chat, Other, "alpha", KeyB, new());
        var tuning = new ChatApiOptions(321, 0.4, true);
        var tuned = store.SaveModel(sibling, false, "Gateway", Chat, Host, "beta", "", tuning);
        Check(tuned.ScopeId != sibling.ScopeId && store.Open(a).Profile.ScopeId == a.ScopeId
            && folder.Open().Open(tuned).Profile.Options == tuning, "Model options did not persist in their own scope");
        Reject(() => store.Open(sibling));
        var renamed = store.SaveModel(tuned, false, "Gateway", Chat, Host, "gamma", "", tuning);
        Check(renamed.ScopeId != tuned.ScopeId && store.Open(a).Profile.ScopeId == a.ScopeId,
            "A model ID edit reused its scope or affected another model");
        Reject(() => store.Open(tuned));

        var old = folder.Open().LoadAll();
        foreach (var change in new[] { (Chat, Host, KeyC), (ChatApiProtocol.OpenAIChat, Host, KeyC),
                      (ChatApiProtocol.OpenAIChat, "https://edge-a.invalid/new", KeyC) })
        {
            var edited = store.SaveModel(old[1], false, "Gateway", change.Item1, change.Item2, "gamma", change.Item3, tuning);
            var current = folder.Open().LoadAll();
            Check(current.Count == 3 && current[0].ServiceId == a.ServiceId && current[1] == edited
                && current[0].ScopeId != old[0].ScopeId && current[1].ScopeId != old[1].ScopeId
                && current[0].Revision == edited.Revision && current[0].Protocol == change.Item1
                && current[0].Endpoint.AbsoluteUri == change.Item2 + "/chat/completions"
                && current[0].Options == new ChatApiOptions() && edited.Options == tuning && current[2] == b,
                "A service edit left an obsolete route or modified the wrong service");
            Reject(() => store.Open(old[0]));
            Reject(() => store.Open(old[1]));
            Check(store.Open(b).Profile == b && store.SaveModel(current[0], false, "Gateway", change.Item1,
                change.Item2, "alpha", KeyC, new()) == current[0], "The replacement key did not reach every sibling");
            old = current;
        }

        store.RemoveModel(old[0]);
        Reject(() => store.Open(old[0]));
        Reject(() => store.RemoveService(old[1]));
        var kept = store.Open(old[1]).Profile;
        Reject(() => store.RemoveModel(kept));
        store.RemoveService(kept);
        Check(folder.Open().Load() == b, "Removing one service damaged the unrelated service");
        Reject(() => store.Open(old[1]));
        var replacement = store.SaveModel(null, false, "Gateway", Chat, Host, "alpha", KeyA, new());
        Check(replacement.ServiceId != a.ServiceId && replacement.ScopeId != a.ScopeId,
            "Recreating a service implicitly recovered a deleted history");
        Reject(() => store.Open(a));
        store.RemoveService(b);
        store.RemoveService(replacement);
        Check(!File.Exists(folder.Vault) && folder.Open().LoadAll().Count == 0, "Deleting the last service retained the vault");
    }

    public static void CatalogLockAndRecovery()
    {
        using var folder = new Folder();
        var store = folder.Open();
        var a = store.SaveModel(null, false, "Gateway", Chat, Host, "alpha", KeyA, new());
        var original = File.ReadAllBytes(folder.Vault);
        using (new FileStream(folder.Vault + ".lock", FileMode.CreateNew, FileAccess.Write, FileShare.None,
                   1, FileOptions.DeleteOnClose))
        {
            Reject(() => store.SaveModel(a, true, "Gateway", Chat, Host, "beta", "", new()));
            Reject(() => store.RemoveService(a));
        }
        using (File.Open(folder.Vault, FileMode.Open, FileAccess.Read, FileShare.Delete))
        {
            Reject(store.ClearUnreadable);
            Reject(store.Clear);
            Reject(() => store.SaveModel(null, false, "Other", Chat, Other, "alpha", KeyB, new()));
        }
        folder.Intact(original);
        Check(folder.Open().Open(a).Profile == a, "Contention invalidated a usable service");
        Reject(store.ClearUnreadable);
        folder.Intact(original);
        foreach (var value in new object[]
        {
            new { Endpoint = Route, Model = "alpha", ScopeId = "not-a-scope", ApiKey = KeyA },
            new { Endpoint = Route, Model = "alpha", ScopeId = Scope, ApiKey = KeyA, Services = new[] { KeyB } }
        })
        {
            var damaged = folder.Seed(value);
            Reject(() => store.LoadAll());
            Reject(() => store.SaveModel(null, false, "Other", Chat, Other, "alpha", KeyB, new()));
            Reject(() => store.RemoveService(a));
            folder.Intact(damaged);
            store.ClearUnreadable();
            Check(!File.Exists(folder.Vault), "Explicit recovery did not clear unreadable data");
        }
    }

    public static void CatalogIntegrity()
    {
        using var folder = new Folder();
        var store = folder.Open();
        const string another = "2ad5d1da533e4e6ea3469d07ae84e1a6";
        static object Model(string name, string scope)
            => new { Model = name, ScopeId = scope, Options = new ChatApiOptions() };
        static object Service(string id, params object[] models)
            => new { ServiceId = id, Revision = id, ServiceName = "Gateway", Protocol = "ChatCompletions",
                Endpoint = Route, ApiKey = KeyA, Models = models };
        var first = Model("alpha", Scope);
        var second = Model("beta", another);
        var valid = Service(Scope, first);
        var good = folder.Seed(new { Version = 2, Services = new[] { valid, Service(another, second) } });
        Check(store.LoadAll().Count == 2, "The hand-written positive catalog fixture is invalid");
        Reject(() => store.Load());
        folder.Intact(good);
        foreach (var services in new[]
        {
            new[] { valid, Service(Scope, second) },
            new[] { valid, Service(another, first) },
            new[] { Service(Scope, first, Model("alpha", another)) },
            new[] { Service(Scope, first, Model("beta", Scope)) },
            new[] { Service(Scope) },
            Array.Empty<object>()
        })
        {
            var damaged = folder.Seed(new { Version = 2, Services = services });
            Reject(() => store.LoadAll());
            Reject(() => store.SaveModel(null, false, "Other", Chat, Other, "gamma", KeyB, new()));
            folder.Intact(damaged);
        }
        var future = folder.Seed(new { Version = 999, Services = new[] { valid } });
        Reject(() => store.LoadAll());
        Reject(store.ClearUnreadable);
        Reject(store.Clear);
        folder.Intact(future);
    }

    private static void Reject(Action operation)
    {
        try { operation(); }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or IOException)
        {
            Redacted(error.ToString());
            return;
        }
        throw new InvalidOperationException("An invalid, stale, ambiguous, or blocked operation succeeded");
    }

    private static void Check(bool test, string failure)
    {
        if (!test) throw new InvalidOperationException(failure);
    }

    private static void Redacted(string output)
        => Check(!output.Contains(KeyA) && !output.Contains(KeyB) && !output.Contains(KeyC),
            "A secret was disclosed");

    private sealed class Folder : IDisposable
    {
        private readonly DirectoryInfo _root = Directory.CreateTempSubdirectory("local-ai-catalog-");
        public string Vault => Path.Combine(_root.FullName, "data", "chat-api.bin");
        public ChatApiStore Open() => new(_root.FullName);
        public void Dispose() => _root.Delete(recursive: true);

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

        public void Intact(byte[] expected)
            => Check(File.ReadAllBytes(Vault).SequenceEqual(expected), "An unchanged or rejected operation rewrote the vault");

        public void Protected(IReadOnlyList<ChatApiProfile> profiles)
        {
            Redacted(JsonSerializer.Serialize(profiles, new JsonSerializerOptions { IncludeFields = true }));
            foreach (var item in profiles)
            {
                var connection = Open().Open(item);
                Redacted(item.ToString());
                Redacted(connection.ToString() ?? "");
                Redacted(JsonSerializer.Serialize(connection, new JsonSerializerOptions { IncludeFields = true }));
            }
            var files = Directory.EnumerateFiles(_root.FullName, "*", SearchOption.AllDirectories).ToArray();
            Check(files.Length == 1 && files[0] == Vault, "A second file was left behind");
            var bytes = File.ReadAllBytes(Vault);
            foreach (var value in profiles.SelectMany(p => new[] { p.ServiceName, p.Endpoint.Host, p.Model,
                         p.ServiceId, p.Revision, p.ScopeId }).Concat([KeyA, KeyB, KeyC]))
                Check(value.Length > 0 && bytes.AsSpan().IndexOf(Encoding.UTF8.GetBytes(value)) < 0
                    && bytes.AsSpan().IndexOf(Encoding.Unicode.GetBytes(value)) < 0, "Private data was left in clear text");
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
    }
}
