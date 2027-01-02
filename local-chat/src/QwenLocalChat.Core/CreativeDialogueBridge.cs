using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>Location-only bridge to rm_text_review.py. It never writes game JSON itself.</summary>
public sealed partial class CreativeDialogueIndex
{
    // Covers literal ESC or slash-prefixed MV/MZ controls, including \V[1], \N[1], \C[1], \G, \., \|, \!, \>, \<, \{ and \}.
    private static readonly Regex Control = new(@"(?:\x1B|\\)(?:[A-Za-z]+(?:\[[^\]\r\n]*\])?|[.\|!><{}$^])", RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private readonly HanhuaJob _job;
    private readonly string _source, _work, _copy, _sourceData, _copyData, _locationsPath, _translationsPath, _reviewPath;
    private readonly Dictionary<string, List<JsonElement>> _locations;
    private readonly Dictionary<string, string> _translations;

    private CreativeDialogueIndex(HanhuaJob job, string source, string work, string copy, string sourceData, string copyData,
        Dictionary<string, List<JsonElement>> locations, Dictionary<string, string> translations)
    {
        _job = job; _source = source; _work = work; _copy = copy; _sourceData = sourceData; _copyData = copyData;
        _locationsPath = Path.Combine(work, "locations.json"); _translationsPath = Path.Combine(work, "ManualTransFile.json");
        _reviewPath = Path.Combine(work, "正文复核.json"); _locations = locations; _translations = translations;
    }

    public IReadOnlyList<CreativeDialogueCandidate> Candidates { get; private set; } = [];

    public static CreativeDialogueIndex Open(HanhuaJob job)
    {
        if (job.Kind != HanhuaKind.Game || job.Status != HanhuaJobStatus.Succeeded || string.IsNullOrWhiteSpace(job.WorkPath) || string.IsNullOrWhiteSpace(job.OutputPath))
            throw new InvalidOperationException("只能从已完成的游戏汉化任务打开对白。");
        var source = Dir(job.SourcePath, "原作目录"); var work = Dir(job.WorkPath!, "任务目录"); var copy = Dir(job.OutputPath!, "中文副本目录");
        var record = Path.Combine(work, "source.txt");
        if (!File.Exists(record) || !Same(Dir(File.ReadAllText(record).Trim(), "任务记录的原作目录"), source))
            throw new InvalidOperationException("任务记录不属于当前原作。");
        var index = new CreativeDialogueIndex(job, source, work, copy, Data(source), Data(copy),
            ReadLocations(Path.Combine(work, "locations.json")), ReadTranslations(Path.Combine(work, "ManualTransFile.json")));
        index.Candidates = index.BuildCandidates(); // Each locations JSON is parsed exactly once.
        return index;
    }

    public CreativeDialogueLocationState ReadState(CreativeDialogueCandidate candidate)
    {
        Own(candidate.Token); var row = Row(candidate.Token);
        ReadAt(_sourceData, row, candidate.Token.Source);
        var current = ReadAt(_copyData, row,referenceData:_sourceData);
        var global = _translations.TryGetValue(candidate.Token.Source, out var translation) ? translation : "";
        var (manual, baseline) = PreviousTranslation(candidate.Token,row,global);
        return new(candidate.Token, current, global, manual,
            !string.Equals(current, global, StringComparison.Ordinal), Snapshot(candidate.Token.File)) { Baseline = baseline };
    }

    public CreativeDialoguePreview Preview(CreativeDialogueCandidate candidate, string proposed)
    {
        var before = ReadState(candidate);
        if (before.Snapshot != candidate.Token.Snapshot) throw new InvalidOperationException("原作、位置索引、译表、复核记录或中文副本已改变，请重新选择对白。");
        proposed = proposed.ReplaceLineEndings("\n");
        if (proposed.Count(c => c == '\n') >= 4) throw new InvalidOperationException("这段超过一个对白框，请在对话中缩至四行或在正文复核中分框。");
        if (string.IsNullOrWhiteSpace(proposed)) throw new ArgumentException("译文不能为空。", nameof(proposed));
        var sourceControls = Tokens(candidate.Token.Source); var resultControls = Tokens(proposed);
        if (!sourceControls.SequenceEqual(resultControls, StringComparer.Ordinal))
            throw new InvalidOperationException("译文改变了控制符，不能写回。");
        return new(candidate.Token, candidate.Token.Source, proposed, sourceControls, resultControls, before);
    }

    // Execute only after an explicit UI click. A location already manually changed is never silently overwritten.
    public HanhuaLaunch BuildApply(CreativeDialoguePreview preview, CreativeDialogueToolSettings tool)
    {
        Own(preview.Token); var current = ReadState(Find(preview.Token));
        if (current.Snapshot != preview.Before.Snapshot) throw new InvalidOperationException("预览后原作、索引、译表、复核记录或中文副本已变，请重新选择。");
        if (current.HasLocationOverride || current.CurrentTranslation != current.Baseline)
            throw new InvalidOperationException("此处已有独立手改，拒绝用全局译法覆盖。");
        return Launch(preview.Token, tool, ["--source", preview.Token.Source, "--translation", preview.Proposed,
            "--scope", "location", "--location", preview.Token.LocationOrdinal.ToString(), "--apply"]);
    }

    // Call after the Python process returns exit code 0; only this fresh token can undo the change.
    public CreativeDialogueUndoToken VerifyApplied(CreativeDialoguePreview preview)
    {
        var state = ReadState(Find(preview.Token));
        if (!state.HasLocationOverride || !string.Equals(state.CurrentTranslation, preview.Proposed, StringComparison.Ordinal))
            throw new InvalidOperationException("写回结果与选择不一致，未提供撤销。");
        return new(preview.Token, preview.Proposed, state.Snapshot) { Previous = preview.Before.CurrentTranslation };
    }

    public HanhuaLaunch BuildUndo(CreativeDialogueUndoToken undo, CreativeDialogueToolSettings tool)
    {
        var state = ReadState(Find(undo.Token));
        if (state.Snapshot != undo.AfterApply || !state.HasLocationOverride || !string.Equals(state.CurrentTranslation, undo.AppliedTranslation, StringComparison.Ordinal))
            throw new InvalidOperationException("写回后此处或副本已改变，拒绝撤销以保护手改。");
        return Launch(undo.Token, tool, ["--source", undo.Token.Source, "--revert", "--scope", "location",
            "--location", undo.Token.LocationOrdinal.ToString(), "--apply"]);
    }

    public CreativeDialogueLocationState VerifyUndone(CreativeDialogueUndoToken undo)
    {
        var state = ReadState(Find(undo.Token));
        if (state.HasLocationOverride || state.CurrentTranslation != (undo.Previous ?? state.Baseline))
            throw new InvalidOperationException("撤销结果仍含独立改译，不能报告已恢复。");
        return state;
    }

    private IReadOnlyList<CreativeDialogueCandidate> BuildCandidates()
    {
        var snapshots = new Dictionary<string, CreativeDialogueSnapshot>(StringComparer.OrdinalIgnoreCase); var output = new List<CreativeDialogueCandidate>();
        var locationsHash = Hash(_locationsPath);
        var translationsHash = Hash(_translationsPath);
        var reviewHash = File.Exists(_reviewPath) ? Hash(_reviewPath) : "";
        foreach (var (source, rows) in _locations)
            for (var ordinal = 0; ordinal < rows.Count; ordinal++)
            {
                var row = rows[ordinal]; var file = Text(row, "file");
                if (!string.Equals(Text(row, "kind"), "message", StringComparison.Ordinal) || !Map(file)) continue;
                if (!snapshots.TryGetValue(file, out var snapshot)) snapshots[file] = snapshot = new(locationsHash, translationsHash, reviewHash,
                    Hash(Path.Combine(_sourceData,file)), Hash(Path.Combine(_copyData,file)));
                output.Add(new(new(_job.Id, _source, _work, _copy, source, ordinal, file, snapshot), Text(row, "speaker"),
                    Strings(row, "before"), Strings(row, "following"), Tokens(source), Text(row, "owner"), Number(row, "index")));
            }
        return output;
    }

    private CreativeDialogueCandidate Find(CreativeDialogueToken token) => Candidates.Single(c => c.Token.Source == token.Source && c.Token.LocationOrdinal == token.LocationOrdinal && c.Token.File == token.File);
    private void Own(CreativeDialogueToken token)
    {
        if (token.JobId != _job.Id || !Same(token.SourceRoot, _source) || !Same(token.Work, _work) || !Same(token.Copy, _copy))
            throw new InvalidOperationException("对白令牌不属于当前任务。");
    }
    private JsonElement Row(CreativeDialogueToken token) => _locations.TryGetValue(token.Source, out var rows) && token.LocationOrdinal >= 0 && token.LocationOrdinal < rows.Count ? rows[token.LocationOrdinal] : throw new InvalidOperationException("对白位置已失效。");

    private HanhuaLaunch Launch(CreativeDialogueToken token, CreativeDialogueToolSettings tool, IReadOnlyList<string> action)
    {
        var python = Path.GetFullPath(tool.PythonExe); var pack = Dir(tool.PackRoot, "汉化工具包"); var script = Path.Combine(tool.ReviewRoot ?? pack, "tools", "rm_text_review.py");
        if (!File.Exists(python) || !File.Exists(script)) throw new InvalidOperationException("汉化 Python 或正文复核工具不可用。");
        var args = new List<string> { "-u", script, "--review", token.Copy, "--work", token.Work }; args.AddRange(action);
        var env = new Dictionary<string, string>(StringComparer.Ordinal) { ["PYTHONUTF8"] = "1", ["PYTHONIOENCODING"] = "utf-8" };
        if (tool.ReviewRoot is not null)
        {
            env["PYTHONDONTWRITEBYTECODE"] = "1";
            env[HanhuaCommand.PackRootEnv] = pack;
        }
        return new(python, args, pack, env);
    }

    private CreativeDialogueSnapshot Snapshot(string? file = null)
    {
        var key = file ?? "";
        return new(Hash(_locationsPath), Hash(_translationsPath), File.Exists(_reviewPath) ? Hash(_reviewPath) : "",
            string.IsNullOrEmpty(key) ? HashDirectory(_sourceData) : Hash(Path.Combine(_sourceData, key)),
            string.IsNullOrEmpty(key) ? HashDirectory(_copyData) : Hash(Path.Combine(_copyData, key)));
    }
    // Mirror the pack's position_translation.game_key and Review._initial. The key
    // includes both neighbours, the command and the exact version of the general translation.
    private (bool Manual, string Baseline) PreviousTranslation(CreativeDialogueToken token, JsonElement row, string global)
    {
        var source = token.Source;
        if (global.Length == 0) global = source;
        if (!File.Exists(_reviewPath)) return (false,global);
        using var doc = JsonDocument.Parse(File.ReadAllText(_reviewPath, Encoding.UTF8));
        var root = doc.RootElement;
        bool Contains(string field) => root.TryGetProperty(field,out var fieldValue) &&
            (fieldValue.ValueKind == JsonValueKind.Array ? fieldValue.EnumerateArray().Any(x => x.GetString() == source) :
             fieldValue.ValueKind == JsonValueKind.Object && fieldValue.TryGetProperty(source,out _));
        var digest = CreativePiece.Digest(source + "\0" + token.LocationOrdinal)[..16];
        var locked = Contains("kept") || Contains("global_locks") || Contains("global_previous");
        var manual = root.TryGetProperty("overrides",out var entries) &&
            entries.TryGetProperty($"{token.LocationOrdinal}-{digest}",out _);
        if (locked || !root.TryGetProperty("initial_context",out var context)) return (manual || locked,global);
        var key = CreativePiece.Digest("[" + Quote(source) + ", " + PositionJson(row,true) + "]");
        if (context.TryGetProperty(key,out var initial) && Text(initial,"base") == global &&
            Text(initial,"translation") is { Length: > 0 } translated) return (manual,translated);
        return (manual,global);
    }

    // Python json.dumps(ensure_ascii=False,sort_keys=True) includes spaces between elements.
    private static string PositionJson(JsonElement value, bool top = false) => value.ValueKind switch
    {
        JsonValueKind.String => Quote(value.GetString()!),
        JsonValueKind.Array => "[" + string.Join(", ",value.EnumerateArray().Select(v => PositionJson(v))) + "]",
        JsonValueKind.Object => "{" + string.Join(", ",value.EnumerateObject().Where(p => !top || p.Name != "legacy_history")
            .OrderBy(p => p.Name,StringComparer.Ordinal).Select(p => Quote(p.Name) + ": " + PositionJson(p.Value))) + "}",
        _ => value.GetRawText()
    };

    private static string Quote(string text)
    {
        var output = new StringBuilder("\"");
        foreach (var c in text) output.Append(c switch
        {
            '"' => "\\\"", '\\' => "\\\\", '\t' => "\\t", '\n' => "\\n", '\r' => "\\r", '\f' => "\\f", '\b' => "\\b",
            < ' ' => $"\\u{(int)c:x4}", _ => c.ToString()
        });
        return output.Append('"').ToString();
    }
    private static (int Event,int Page,int Index) Address(JsonElement row)
    {
        var owner = Regex.Match(Text(row,"owner"), @"^event:(\d+):page:(\d+)$", RegexOptions.CultureInvariant);
        var file = Text(row,"file");
        var index = Number(row, "index");
        static InvalidOperationException Missing() => new("原句所在的事件、页或指令已变，请重新选择。");
        if (!Map(file) || !owner.Success || !int.TryParse(owner.Groups[1].Value, out var eventId) ||
            !int.TryParse(owner.Groups[2].Value, out var page) || index < 0) throw Missing();
        return (eventId,page,index);
    }
    private static JsonElement Commands(JsonElement map,int eventId,int page)
    {
        var events = map.GetProperty("events");
        var found = events.EnumerateArray().Where(e => e.ValueKind == JsonValueKind.Object &&
            Number(e, "id") == eventId).Take(2).ToArray();
        if (found.Length != 1 || !found[0].TryGetProperty("pages", out var pages) || page >= pages.GetArrayLength() ||
            !pages[page].TryGetProperty("list", out var list)) throw LostLocation();
        return list;
    }

    private static InvalidOperationException LostLocation() => new("对白框或指令顺序有变化，不能可靠定位。请在正文复核中确认。");

    private static int MatchCommand(JsonElement source,JsonElement copy,int index)
    {
        // Translated paragraphs may have more or fewer 401 rows. Count message
        // headers, not body lines. Reject split boxes or any ambiguous alignment.
        if (index >= source.GetArrayLength() || Number(source[index],"code") != 101) throw LostLocation();
        var original = source.EnumerateArray().Select(x=>Number(x,"code")).ToArray();
        var retained = copy.EnumerateArray().Select((x,i)=>(Code:Number(x,"code"),Index:i)).Where(x=>x.Code!=401).ToArray();
        if (!original.Where(code=>code!=401).SequenceEqual(retained.Select(x=>x.Code))) throw LostLocation();
        return retained[original.Take(index).Count(code=>code!=401)].Index;
    }

    private static string ReadAt(string data, JsonElement row, string? expected = null,string? referenceData = null)
    {
        var (eventId,page,index) = Address(row);
        var file = Text(row,"file");
        using var document = JsonDocument.Parse(File.ReadAllText(Path.Combine(data,file), Encoding.UTF8));
        var list = Commands(document.RootElement,eventId,page);
        if (referenceData != null)
        {
            using var reference = JsonDocument.Parse(File.ReadAllText(Path.Combine(referenceData,file), Encoding.UTF8));
            index = MatchCommand(Commands(reference.RootElement,eventId,page),list,index);
        }
        if (index >= list.GetArrayLength() || Number(list[index],"code") != 101) throw LostLocation();
        var lines = new List<string>();
        for (var i = index+1; i < list.GetArrayLength() && Number(list[i],"code") == 401; i++)
        {
            var values = list[i].GetProperty("parameters");
            if (values.GetArrayLength() == 0 || values[0].ValueKind != JsonValueKind.String) throw LostLocation();
            lines.Add(values[0].GetString()!);
        }
        var actual = string.Join("\n",lines);
        if (lines.Count == 0 || expected != null && (lines.Count != Number(row,"count") || expected != actual)) throw LostLocation();
        return actual;
    }

    private static Dictionary<string, List<JsonElement>> ReadLocations(string path)
    {
        using var doc = JsonDocument.Parse(File.ReadAllText(path, Encoding.UTF8));
        if (!doc.RootElement.TryGetProperty("locations", out var locations) || locations.ValueKind != JsonValueKind.Object) throw new InvalidOperationException("位置索引无效。");
        return locations.EnumerateObject().Where(p => p.Value.ValueKind == JsonValueKind.Array)
            .ToDictionary(p => p.Name, p => p.Value.EnumerateArray().Select(item => item.Clone()).ToList(), StringComparer.Ordinal);
    }
    private static Dictionary<string, string> ReadTranslations(string path)
    {
        using var doc = JsonDocument.Parse(File.ReadAllText(path, Encoding.UTF8));
        if (doc.RootElement.ValueKind != JsonValueKind.Object) throw new InvalidOperationException("译表无效。");
        return doc.RootElement.EnumerateObject().Where(p => p.Value.ValueKind == JsonValueKind.String).ToDictionary(p => p.Name, p => p.Value.GetString() ?? "", StringComparer.Ordinal);
    }
    private static string Data(string root)
    {
        foreach (var candidate in new[] { Path.Combine(root, "data"), Path.Combine(root, "www", "data") })
            if (File.Exists(Path.Combine(candidate, "System.json"))) return candidate;
        throw new InvalidOperationException("找不到 RPG Maker data 或 www/data。");
    }
    private static string Dir(string path, string label)
    {
        var full = Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
        return Directory.Exists(full) ? full : throw new InvalidOperationException(label + "不存在。");
    }
    private static string HashDirectory(string path) => HashText(string.Join("\n", Directory.EnumerateFiles(path, "*.json").OrderBy(item => item, StringComparer.Ordinal).Select(item => Path.GetFileName(item) + ":" + Hash(item))));
    private static string Hash(string path) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path)));
    private static string HashText(string value) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value)));
    private static IEnumerable<string> Tokens(string value) => Control.Matches(value).Select(match => match.Value);
    private static string Text(JsonElement row, string name) => row.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : "";
    private static int Number(JsonElement row, string name) => row.TryGetProperty(name, out var value) && value.TryGetInt32(out var number) ? number : -1;
    private static IReadOnlyList<string> Strings(JsonElement row, string name) => row.TryGetProperty(name, out var values) && values.ValueKind == JsonValueKind.Array ? values.EnumerateArray().Where(v => v.ValueKind == JsonValueKind.String).Select(v => v.GetString() ?? "").ToArray() : [];
    private static bool Map(string file) => Regex.IsMatch(file, @"^Map\d+\.json$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private static bool Same(string left, string right) => string.Equals(left, right, StringComparison.OrdinalIgnoreCase);
}

public sealed record CreativeDialogueToolSettings(string PythonExe, string PackRoot, string? ReviewRoot = null);
public sealed record CreativeDialogueSnapshot(string LocationsHash, string TranslationsHash, string ReviewHash, string SourceHash, string CopyHash);
public sealed record CreativeDialogueToken(string JobId, string SourceRoot, string Work, string Copy, string Source, int LocationOrdinal, string File, CreativeDialogueSnapshot Snapshot);
public sealed record CreativeDialogueCandidate(CreativeDialogueToken Token, string Speaker, IReadOnlyList<string> Before, IReadOnlyList<string> After, IEnumerable<string> ControlCodes, string Owner, int CommandIndex);
public sealed record CreativeDialogueLocationState(CreativeDialogueToken Token, string CurrentTranslation, string GlobalTranslation, bool HasLocationOverride, bool DiffersFromGlobal, CreativeDialogueSnapshot Snapshot)
{
    public string Baseline { get; init; } = GlobalTranslation;
}
public sealed record CreativeDialoguePreview(CreativeDialogueToken Token, string Source, string Proposed, IEnumerable<string> ExpectedControls, IEnumerable<string> ActualControls, CreativeDialogueLocationState Before);
public sealed record CreativeDialogueUndoToken(CreativeDialogueToken Token, string AppliedTranslation, CreativeDialogueSnapshot AfterApply)
{
    public string? Previous { get; init; }
    public string? Backup { get; init; }
}
