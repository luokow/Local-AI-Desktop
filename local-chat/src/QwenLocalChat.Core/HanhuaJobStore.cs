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
        TryLoad(out var snapshot);
        return snapshot;
    }

    // A missing file is an empty library. A failed read cannot authorize queue migration.
    public bool TryLoad(out HanhuaSnapshot snapshot, bool requireExisting = false)
    {
        lock (_gate)
        {
            try
            {
                snapshot = ReadSnapshot(requireExisting);
                return true;
            }
            catch (Exception error) when (error is JsonException or IOException or UnauthorizedAccessException)
            {
                snapshot = HanhuaSnapshot.Empty;
                return false;
            }
        }
    }

    // A busy or corrupt history can be unavailable to the UI. Never treat
    // such a file as a new empty history during a read-modify-write.
    private HanhuaSnapshot ReadSnapshot(bool requireExisting = false)
    {
        if (HanhuaStateFile.Read(_path) is not { } json)
        {
            if (requireExisting) throw new FileNotFoundException("The previous translation history is missing.", _path);
            return HanhuaSnapshot.Empty;
        }
        var snapshot = JsonSerializer.Deserialize<HanhuaSnapshot>(json, JsonOptions);
        if (snapshot?.SchemaVersion != HanhuaSnapshot.CurrentSchemaVersion || snapshot.Jobs is null)
            throw new JsonException("Unrecognized translation history.");
        var jobs = snapshot.Jobs.Where(job => job is not null && !string.IsNullOrWhiteSpace(job.Id)).ToArray();
        // Recovery, interruption and removal all address one receipt by its job ID.
        HistoryIdentity.RequireUnique(jobs.Select(job => job.Id), "汉化任务");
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

    public HanhuaJob? MarkInterruptedIfRunning() => MarkInterruptedIfRunning(null);

    public HanhuaJob? MarkInterruptedIfRunning(Action<Exception>? reportWriteFailure)
    {
        lock (_gate)
        {
            var snapshot = Load();
            var running = snapshot.Jobs.FirstOrDefault(job => job.Status is HanhuaJobStatus.Running or HanhuaJobStatus.Cancelling);
            if (running is null) return null;
            // Marking a previous run on open is not new worker progress. Keep
            // the checkpoint time comparable to a separately saved final receipt.
            var interrupted = running with
            {
                Status = HanhuaJobStatus.Interrupted,
                Message = running.GameReady == true ? "贴图检查中断，已写入的中文副本仍可启动。" : "上次汉化未完成。",
            };
            try { Upsert(interrupted); }
            catch (Exception error) when (reportWriteFailure is not null
                && error is JsonException or IOException or UnauthorizedAccessException)
            {
                // Startup can still show the recovered checkpoint. A later open
                // will retry the transition if the file remains locked.
                reportWriteFailure(error);
            }
            return interrupted;
        }
    }

    private void Write(HanhuaSnapshot snapshot) =>
        HanhuaStateFile.Write(_path, JsonSerializer.Serialize(snapshot, JsonOptions));
}
