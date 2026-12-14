using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public sealed class HanhuaJobStore
{
    private const int Keep = 20;

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNameCaseInsensitive = true,
        Converters = { new JsonStringEnumConverter(JsonNamingPolicy.CamelCase) },
    };

    private readonly string _path;
    private readonly object _gate = new();

    public HanhuaJobStore(string path) => _path = path;

    public static string DefaultPath(string localChatRoot)
        => Path.Combine(localChatRoot, "data", "hanhua-jobs.json");

    public string FilePath => _path;

    public HanhuaSnapshot Load()
    {
        lock (_gate)
        {
            try { return ReadSnapshot(); }
            catch (Exception error) when (error is JsonException or IOException or UnauthorizedAccessException)
            {
                return HanhuaSnapshot.Empty;
            }
        }
    }

    // A busy or corrupt history can be unavailable to the UI. Never treat
    // such a file as a new empty history during a read-modify-write.
    private HanhuaSnapshot ReadSnapshot()
    {
        if (HanhuaStateFile.Read(_path) is not { } json) return HanhuaSnapshot.Empty;
        var snapshot = JsonSerializer.Deserialize<HanhuaSnapshot>(json, JsonOptions);
        if (snapshot?.SchemaVersion != HanhuaSnapshot.CurrentSchemaVersion || snapshot.Jobs is null)
            throw new JsonException("Unrecognized translation history.");
        var jobs = snapshot.Jobs.Where(job => job is not null && !string.IsNullOrWhiteSpace(job.Id)).ToArray();
        return snapshot with { Jobs = jobs };
    }

    public void Upsert(HanhuaJob job)
    {
        lock (_gate)
        {
            var current = ReadSnapshot().Jobs.ToList();
            var index = current.FindIndex(existing => string.Equals(existing.Id, job.Id, StringComparison.Ordinal));
            if (index >= 0) current[index] = job;
            else current.Insert(0, job);

            var keep = new List<HanhuaJob>(Keep + 1);
            foreach (var item in current)
            {
                if (item.IsActive || item.CanResume)
                {
                    keep.Add(item);
                    continue;
                }
                if (keep.Count < Keep) keep.Add(item);
            }

            Write(new HanhuaSnapshot(HanhuaSnapshot.CurrentSchemaVersion, keep));
        }
    }

    public void Remove(string id)
    {
        lock (_gate)
        {
            var snapshot = ReadSnapshot();
            Write(snapshot with
            {
                Jobs = snapshot.Jobs.Where(job => !string.Equals(job.Id, id, StringComparison.Ordinal)).ToArray(),
            });
        }
    }

    public HanhuaJob? MarkInterruptedIfRunning()
    {
        lock (_gate)
        {
            var snapshot = Load();
            var running = snapshot.Jobs.FirstOrDefault(job => job.Status is HanhuaJobStatus.Running or HanhuaJobStatus.Cancelling);
            if (running is null) return null;
            var interrupted = running with
            {
                Status = HanhuaJobStatus.Interrupted,
                Message = running.GameReady == true ? "贴图检查中断，已写入的中文副本仍可启动。" : "上次汉化未完成。",
                UpdatedUtc = DateTimeOffset.UtcNow,
            };
            Upsert(interrupted);
            return interrupted;
        }
    }

    private void Write(HanhuaSnapshot snapshot) =>
        HanhuaStateFile.Write(_path, JsonSerializer.Serialize(snapshot, JsonOptions));
}
