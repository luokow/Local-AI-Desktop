using System.Text.Json;
using QwenLocalChat.Core;

internal static class VideoUsageTests
{
    private static void Check(bool ok, string reason)
    {
        if (!ok) throw new Exception(reason);
    }

    public static void Attribution()
    {
        var root = Directory.CreateTempSubdirectory("local-ai-lookup-");
        try
        {
            var history = root.CreateSubdirectory("data/api-usage");
            var time = DateTimeOffset.UtcNow;
            void Write(ApiUsageEntry row)
            {
                time = time.AddSeconds(1);
                File.WriteAllText(Path.Combine(history.FullName, Guid.NewGuid().ToString("N") + ".json"),
                    JsonSerializer.Serialize(row with { StartedUtc = time }));
            }
            var second = Guid.NewGuid().ToString("N");
            var sent = new ApiUsageEntry(WorkspaceKind.Video, Guid.NewGuid().ToString("N"), Guid.NewGuid().ToString("N"),
                "70ab", time, 1, 1, 0) { Video = new(new string('F', 64), null, null, null, null, null) };
            var lookup = sent with { Query = true, Video = sent.Video with { TotalSeconds = 5, LookupCost = .07m } };
            Write(sent);
            Write(lookup);
            Write(lookup with { Video = lookup.Video with { LookupCost = 0 } });
            Write(lookup with { Video = lookup.Video with { LookupCost = null, OutputSeconds = 3 } });
            var other = lookup with { Video = lookup.Video with { LookupCost = .42m } };
            Write(other with { ScopeId = second });
            Write(other with { ServiceId = second });
            Write(other with { SessionId = "812c" });
            Write(other with { Trial = true });
            Write(other with { Video = other.Video with { TaskTag = new string('A', 64) } });
            Write(other with { Video = other.Video with { TaskTag = "provider-secret" } });
            var saved = ApiUsageSnapshot.Load(root.FullName);
            var single = saved.Entries.Single(e => !e.Query);
            Check(saved.Unreadable == 1 && saved.Entries.Count == 9, "Malformed report damaged the rest of the ledger.");
            Check(single.ProviderCost == 0 && single.Video is { TotalSeconds: 5, OutputSeconds: 3 },
                "Latest explicit zero or previous partial data was lost, or unrelated charge crossed scope.");
            Check(saved.Entries.Where(x => x.Query).All(e => e.ProviderCost == null),
                "Lookup was counted as another generation.");
            Check(saved.Entries.Count(e => e.Video?.UnmatchedLookup == true) == 5,
                "An orphan lookup disappeared from the history or was silently assigned.");
            Write(sent);
            var duplicate = ApiUsageSnapshot.Load(root.FullName);
            Check(duplicate.Entries.All(e => e.ProviderCost == null)
                && duplicate.Entries.Count(e => e.Video?.UnmatchedLookup == true) == 8,
                "An ambiguous provider task was assigned to the wrong generation.");
        }
        finally { root.Delete(recursive: true); }
    }
}
