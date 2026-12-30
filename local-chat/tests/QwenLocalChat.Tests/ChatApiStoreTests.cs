using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class ChatApiStoreTests
{
    private const string Base = "https://edge-a.invalid/gateway/v3";
    private const string Full = Base + "/chat/completions";
    private const string Model = "fixture-chat-P37";
    private const string First = "fake-chat-credential-01-alpha";
    private const string Second = "fake-chat-credential-02-bravo";
    private const string Marker = "private-input-K92";

    public static void LegacyIsolationAndClear()
    {
        using var fixture = new Fixture();
        var store = fixture.Reopen();
        Check(store.Load() is null && !File.Exists(fixture.Vault), "Legacy workspaces must start without an API connection");
        store.Clear();
        Reject(() => store.Save(Base, Model, ""), "An empty key cannot create a connection");
        Check(!File.Exists(fixture.Vault), "A rejected first save must not create a vault");

        var saved = store.Save(Base + "/", Model, First);
        Check(saved.Endpoint.AbsoluteUri == Full && saved.Model == Model && !string.IsNullOrWhiteSpace(saved.ScopeId),
            "The saved profile must identify the final route, model and conversation scope");
        var reopened = fixture.Reopen();
        Check(reopened.Load() == saved, "A different store instance could not load the saved profile");
        var connection = reopened.Open(saved);
        Check(connection.Profile == saved, "The opened connection returned a different profile");
        foreach (object value in new object[] { saved, connection })
        {
            Redacted(value.ToString() ?? "");
            Redacted(JsonSerializer.Serialize(value, new JsonSerializerOptions { IncludeFields = true }));
        }
        Check(File.Exists(fixture.Vault), "The protected connection must live in data/chat-api.bin");
        foreach (var path in Directory.EnumerateFiles(fixture.Root.FullName, "*", SearchOption.AllDirectories))
        {
            var bytes = File.ReadAllBytes(path);
            foreach (var text in new[] { First, "edge-a.invalid", Model, saved.ScopeId })
                Check(bytes.AsSpan().IndexOf(Encoding.UTF8.GetBytes(text)) < 0
                    && bytes.AsSpan().IndexOf(Encoding.Unicode.GetBytes(text)) < 0,
                    "A connection value appeared in plaintext in the private workspace");
        }
        fixture.OriginalSettingsIntact();
        reopened.Clear();
        Check(!File.Exists(fixture.Vault) && fixture.Reopen().Load() is null, "Clear must survive a restart");
        Reject(() => store.Open(saved), "An older store instance reopened a cleared connection");
        Reject(() => store.Save(Base, Model, ""), "Clear left the previous key available for reuse");
        var fresh = store.Save(Base, Model, First);
        Check(fresh.ScopeId != saved.ScopeId, "Recreating a cleared connection must not reconnect old API history");
        fixture.OriginalSettingsIntact();
    }

    public static void ScopeAndEndpointBinding()
    {
        using var fixture = new Fixture();
        var store = fixture.Reopen();
        var first = store.Save(Base, Model, First);
        var other = fixture.Reopen();
        var same = other.Save("https://EDGE-A.invalid:443/gateway/v3/chat/completions", Model, "");
        Check(first == same, "A blank key at the equivalent endpoint must keep the connection and scope");
        Check(store.Open(first).Profile == first, "An equivalent URL broke the existing connection");

        foreach (var changed in new[] { "https://edge-b.invalid/gateway/v3", Base + "/other",
            "https://edge-a.invalid/Gateway/v3", "https://edge-a.invalid:8443/gateway/v3" })
        {
            Reject(() => other.Save(changed, Model, ""), "Blank key was reused across a different endpoint");
            Check(fixture.Reopen().Load() == first, "A rejected address change modified the original connection");
        }
        Reject(() => store.Open(first with { Model = "other-model" }), "Open ignored a mismatched model");
        Reject(() => store.Open(first with { Endpoint = new Uri("https://edge-b.invalid/chat/completions") }),
            "Open ignored a mismatched final endpoint");
        Reject(() => store.Open(first with { ScopeId = "old-scope" }), "Open ignored a mismatched scope");

        var renamed = other.Save(Base, "other-model", "");
        Check(renamed.ScopeId != first.ScopeId && renamed.Model == "other-model", "Changing the model must isolate history");
        Reject(() => store.Open(first), "An old client opened the previous model");
        var rotated = other.Save(Base, renamed.Model, Second);
        Check(rotated.ScopeId != renamed.ScopeId, "Replacing only the key did not isolate the old API history");
        Reject(() => store.Open(renamed), "An old client opened the rotated key");
        var moved = other.Save("https://edge-b.invalid/v1", renamed.Model, Second);
        Check(moved.ScopeId != rotated.ScopeId && moved.Endpoint.AbsoluteUri == "https://edge-b.invalid/v1/chat/completions",
            "Changing only the endpoint must start a new scope and use the new route");
        Reject(() => store.Open(rotated), "A stale client opened another endpoint");
        Check(fixture.Reopen().Open(moved).Profile == moved, "The replacement did not survive a restart");
        fixture.OriginalSettingsIntact();
    }

    public static void AddressAndInputRules()
    {
        using var fixture = new Fixture();
        var store = fixture.Reopen();
        foreach (var (input, expected) in new[]
        {
            ("https://example.invalid", "https://example.invalid/chat/completions"),
            ("https://chat/completions", "https://chat/completions/chat/completions"),
            ("https://example.invalid/v1/", "https://example.invalid/v1/chat/completions"),
            ("https://example.invalid/api/v3/chat/completions", "https://example.invalid/api/v3/chat/completions"),
            ("http://localhost:4444/v1", "http://localhost:4444/v1/chat/completions"),
            ("http://127.0.0.1:5517", "http://127.0.0.1:5517/chat/completions"),
            ("http://[::1]:5518/api/v3", "http://[::1]:5518/api/v3/chat/completions"),
        })
            Check(store.Save(input, Model, First).Endpoint.AbsoluteUri == expected, "A supported route was rewritten incorrectly");

        var previous = store.Load();
        foreach (var input in new[]
        {
            "", "relative/path", "ftp://example.invalid", "http://example.invalid", "http://localhost.example.invalid",
            "http://127.0.0.2", "http://127.1", "http://2130706433", "http://[::ffff:127.0.0.1]",
            $"https://{Marker}@example.invalid", Base + "?token=" + Marker, Base + "#" + Marker,
            Base + "\r\nX-Test: " + Marker, Base + "\t" + Marker, Base + "%0D%0A" + Marker
        })
            Reject(() => store.Save(input, Model, Second), "An unsafe or malformed API address was accepted");
        Reject(() => store.Save(Base, " ", Second), "An empty model was accepted");
        Reject(() => store.Save(Base, Model + "\r\n" + Marker, Second), "A control character in the model was accepted");
        Reject(() => store.Save(Base, Model, Second + "\r\nX-Test: " + Marker), "A key containing an injected header was accepted");
        Reject(() => store.Save(Base, Model, Second + "\t" + Marker), "A key containing a control character was accepted");
        Check(fixture.Reopen().Load() == previous, "Rejected inputs replaced the last valid configuration");
    }

    public static void UnreadableStore()
    {
        using var fixture = new Fixture();
        var store = fixture.Reopen();
        var profile = store.Save(Base, Model, First);
        var damaged = File.ReadAllBytes(fixture.Vault);
        damaged[^1] ^= 0x01;
        File.WriteAllBytes(fixture.Vault, damaged);
        Reject(() => fixture.Reopen().Load(), "Unreadable data was mistaken for an unconfigured workspace");
        Reject(() => store.Open(profile), "An older instance reused credentials after protection failed");
        Reject(() => store.Save(Base, Model, ""), "An unreadable key was silently reused");
        Reject(() => store.Save(Base, Model, Second), "A new key silently replaced an unreadable profile");
        Check(File.ReadAllBytes(fixture.Vault).SequenceEqual(damaged), "Read or save destroyed recovery data");
        fixture.OriginalSettingsIntact();
        store.Clear();
        Check(fixture.Reopen().Load() is null, "Explicit clear failed to remove unreadable data");
        var restored = store.Save(Base, Model, Second);
        Check(fixture.Reopen().Open(restored).Profile == restored, "A user cannot reconnect after clearing unreadable data");
    }

    public static void LockedStore()
    {
        using var fixture = new Fixture();
        var store = fixture.Reopen();
        var profile = store.Save(Base, Model, First);
        var before = File.ReadAllBytes(fixture.Vault);
        using (File.Open(fixture.Vault, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            Reject(() => store.Save(Base, Model, Second), "Locked storage reported a successful key replacement");
            Reject(store.Clear, "Locked storage reported a successful clear");
        }
        Check(File.ReadAllBytes(fixture.Vault).SequenceEqual(before) && fixture.Reopen().Open(profile).Profile == profile,
            "A failed replacement or clear lost the previous connection");
        Check(Directory.EnumerateFiles(Path.GetDirectoryName(fixture.Vault)!).Count() == 2,
            "A failed vault write left extra files beside the original vault and settings");
        fixture.OriginalSettingsIntact();
        var retry = store.Save(Base, Model, Second);
        Check(retry.ScopeId != profile.ScopeId && fixture.Reopen().Load() == retry, "Save after unlocking did not persist");
    }

    private static void Reject(Action operation, string failure)
    {
        try { operation(); }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or IOException
            or UnauthorizedAccessException or CryptographicException or FormatException or System.ComponentModel.Win32Exception)
        {
            Redacted(error.ToString());
            return;
        }
        throw new InvalidOperationException(failure);
    }

    private static void Redacted(string value)
        => Check(!value.Contains(First) && !value.Contains(Second) && !value.Contains(Marker),
            "A secret or rejected private input appeared in public output");

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    private sealed class Fixture : IDisposable
    {
        private const string Legacy = """{"startup_page":"video","selected_text_profile_id":"old-local","hanhua_cloud_config":"keep.json","future_option":{"keep":3}}""";
        public DirectoryInfo Root { get; } = Directory.CreateTempSubdirectory("local-ai-chat-api-");
        private string Settings => Path.Combine(Root.FullName, "data", "settings.json");
        public string Vault => Path.Combine(Root.FullName, "data", "chat-api.bin");
        public Fixture()
        {
            Directory.CreateDirectory(Path.GetDirectoryName(Settings)!);
            File.WriteAllText(Settings, Legacy);
        }
        public ChatApiStore Reopen() => new(Root.FullName);
        public void OriginalSettingsIntact()
            => Check(File.ReadAllText(Settings) == Legacy, "API connection operations rewrote unrelated preferences");
        public void Dispose() => Root.Delete(recursive: true);
    }
}
