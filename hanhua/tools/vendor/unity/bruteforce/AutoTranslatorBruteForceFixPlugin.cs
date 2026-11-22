using System.Collections;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using BepInEx;
using BepInEx.Logging;
using BepInEx.Unity.IL2CPP;
using HarmonyLib;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using UnityEngine;
using UnityEngine.UI;

namespace AutoTranslator.IL2CPP.BruteForceFix;

[BepInPlugin(GUID, GUID, Version)]
[BepInDependency("gravydevsupreme.xunity.autotranslator")]
public class AutoTranslatorBruteForceFixPlugin : BasePlugin
{
    public const string GUID = "AutoTranslator.IL2CPP.BruteForceFix";
    public const string Version = "1.0.7";

    internal static ManualLogSource PluginLog;
    internal static string TableFolder;
    internal static DateTime TableStamp;
    internal static float NextStampCheck;
    // TMP is optional: some IL2CPP games only ship legacy UGUI Text.  Never put
    // TMP_Text in this assembly's metadata, or BepInEx cannot load us there.
    private static Type TmpTextType;
    private static MethodInfo TmpSetTextString;
    private static MethodInfo TmpGetParsedText;
    private static PropertyInfo TmpTextProperty;
    private static MethodInfo TmpFindObjects;
    private static bool TmpSetTextFallbackLogged;

    public override void Load()
    {
        PluginLog = Log;
        TableFolder = System.IO.Path.Combine(Paths.BepInExRootPath, "Translation", "zh-CN", "Text");
        RuntimeUnmatchedLedger.Initialize();
        var n = StaticTextTable.Load(TableFolder);
        TableStamp = ReadTableStamp(TableFolder);
        Log.LogInfo($"static table {n} exact from {TableFolder}");
        var hasTmp = InitializeTmpSupport();
        var patched = hasTmp ? TmpSetCharArrayHook.Apply(new Harmony(GUID), TmpTextType) : 0;
        Log.LogInfo($"patched SetCharArray methods: {patched}");
        Log.LogInfo(!hasTmp
            ? "TMP unavailable; legacy UGUI Text refresh only"
            : TmpSetTextString == null
            ? "TMP SetText(string) unavailable; using TMP_Text.text refresh"
            : "TMP SetText(string) available; using direct refresh");
        AddComponent<AutoTranslatorBruteForceFixComponent>();
    }

    internal static DateTime ReadTableStamp(string folder)
    {
        var max = DateTime.MinValue;
        if (!Directory.Exists(folder))
            return max;
        foreach (var path in Directory.GetFiles(folder, "*.txt"))
        {
            var t = File.GetLastWriteTimeUtc(path);
            if (t > max)
                max = t;
        }
        return max;
    }

    internal static void ReloadTableIfChanged()
    {
        if (string.IsNullOrEmpty(TableFolder) || Time.unscaledTime < NextStampCheck)
            return;
        NextStampCheck = Time.unscaledTime + 1f;
        var stamp = ReadTableStamp(TableFolder);
        if (stamp <= TableStamp)
            return;
        TableStamp = stamp;
        var n = StaticTextTable.Load(TableFolder);
        PluginLog?.LogInfo($"static table reload {n}");
    }

    private static bool InitializeTmpSupport()
    {
        try
        {
            // Keep this a string: a legacy-only game's process has no
            // Unity.TextMeshPro assembly to resolve at plugin load time.
            TmpTextType = Type.GetType("TMPro.TMP_Text, Unity.TextMeshPro", false)
                ?? AccessTools.TypeByName("TMPro.TMP_Text");
            if (TmpTextType == null)
                return false;
            TmpSetTextString = TmpTextType.GetMethod(
                "SetText", BindingFlags.Public | BindingFlags.Instance, null, new[] { typeof(string) }, null);
            TmpGetParsedText = TmpTextType.GetMethod("GetParsedText", BindingFlags.Public | BindingFlags.Instance);
            TmpTextProperty = TmpTextType.GetProperty("text", BindingFlags.Public | BindingFlags.Instance);
            foreach (var method in typeof(UnityEngine.Object).GetMethods(BindingFlags.Public | BindingFlags.Static))
            {
                if (method.Name == "FindObjectsOfType" && method.IsGenericMethodDefinition && method.GetParameters().Length == 0)
                {
                    TmpFindObjects = method.MakeGenericMethod(TmpTextType);
                    break;
                }
            }
            if (TmpTextProperty != null && TmpFindObjects != null)
                return true;
            TmpTextType = null;
            return false;
        }
        catch (Exception ex)
        {
            PluginLog?.LogWarning($"TMP support unavailable: {ex.GetType().Name}");
            TmpTextType = null;
            return false;
        }
    }

    internal static void SetTranslatedTmpText(object control, string mapped)
    {
        var method = TmpSetTextString;
        if (method != null)
        {
            try
            {
                method.Invoke(control, new object[] { mapped });
                return;
            }
            catch (Exception ex)
            {
                // A generated interop surface can expose a method that cannot
                // be invoked in this particular TMP build. Do not retry it each frame.
                TmpSetTextString = null;
                if (!TmpSetTextFallbackLogged)
                {
                    TmpSetTextFallbackLogged = true;
                    PluginLog?.LogWarning($"TMP SetText refresh failed; using text property: {ex.GetType().Name}");
                }
            }
        }
        TmpTextProperty?.SetValue(control, mapped);
    }

    public sealed class AutoTranslatorBruteForceFixComponent : MonoBehaviour
    {
        private void LateUpdate()
        {
            ReloadTableIfChanged();
            RuntimeUnmatchedLedger.Flush(Time.unscaledTime);
            if (TmpTextType != null)
            {
                var controls = TmpFindObjects?.Invoke(null, null) as IEnumerable;
                if (controls != null)
                foreach (var t in controls)
                {
                    try
                    {
                        var displayed = ReadDisplayed(t);
                        if (string.IsNullOrEmpty(displayed))
                            continue;
                        if (StaticTextTable.TryGet(displayed, out var mapped, t) && mapped != displayed)
                            SetTranslatedTmpText(t, mapped);
                    }
                    catch (Exception ex)
                    {
                        PluginLog?.LogWarning($"TMP refresh skipped one control: {ex.GetType().Name}");
                    }
                }
            }
            foreach (var t in FindObjectsOfType<Text>())
            {
                try
                {
                    var displayed = t.text;
                    if (string.IsNullOrEmpty(displayed))
                        continue;
                    if (StaticTextTable.TryGet(displayed, out var mapped, t) && mapped != displayed)
                        t.text = mapped;
                }
                catch (Exception ex)
                {
                    PluginLog?.LogWarning($"UGUI refresh skipped one control: {ex.GetType().Name}");
                }
            }
        }

        private void OnApplicationQuit()
        {
            RuntimeUnmatchedLedger.FlushAndWait(Time.unscaledTime);
        }

        private static string ReadDisplayed(object t)
        {
            try
            {
                var parsed = TmpGetParsedText?.Invoke(t, null) as string;
                if (!string.IsNullOrEmpty(parsed))
                    return parsed;
            }
            catch
            {
                // fall through
            }
            return TmpTextProperty?.GetValue(t) as string;
        }
    }
}

internal static class TmpSetCharArrayHook
{
    public static int Apply(Harmony harmony, Type tmpTextType)
    {
        var n = 0;
        foreach (var method in tmpTextType.GetMethods(BindingFlags.Public | BindingFlags.Instance))
        {
            if (method.Name != "SetCharArray")
                continue;
            var args = method.GetParameters();
            var prefix = args.Length == 1
                ? nameof(Prefix1)
                : args.Length == 3
                    ? nameof(Prefix3)
                    : null;
            if (prefix == null)
                continue;
            harmony.Patch(method, prefix: new HarmonyMethod(typeof(TmpSetCharArrayHook), prefix));
            n++;
        }
        return n;
    }

    private static void Prefix1(object __instance, ref Il2CppStructArray<char> __0)
    {
        if (__0 == null || __0.Length == 0)
            return;
        var src = Slice(__0, 0, __0.Length);
        if (!StaticTextTable.TryGet(src, out var dst, __instance) || dst == src)
            return;
        __0 = ToArray(dst);
    }

    private static void Prefix3(object __instance, ref Il2CppStructArray<char> __0, ref int __1, ref int __2)
    {
        if (__0 == null || __2 <= 0)
            return;
        var src = Slice(__0, __1, __2);
        if (!StaticTextTable.TryGet(src, out var dst, __instance) || dst == src)
            return;
        __0 = ToArray(dst);
        __1 = 0;
        __2 = dst.Length;
    }

    private static string Slice(Il2CppStructArray<char> arr, int start, int length)
    {
        var buf = new char[length];
        for (var i = 0; i < length; i++)
            buf[i] = arr[start + i];
        return new string(buf);
    }

    private static Il2CppStructArray<char> ToArray(string s)
    {
        var arr = new Il2CppStructArray<char>(s.Length);
        for (var i = 0; i < s.Length; i++)
            arr[i] = s[i];
        return arr;
    }
}

internal static class RuntimeUnmatchedLedger
{
    private const string FileName = "AutoTranslator.BruteForceFix.unmatched-v1.tsv";
    private const float SettleSeconds = 0.35f;
    private static readonly Encoding Utf8NoBom = new UTF8Encoding(false);
    private static readonly object Gate = new();
    private static readonly HashSet<string> Persisted = new(StringComparer.Ordinal);
    private static readonly Dictionary<string, PendingRecord> Pending = new(StringComparer.Ordinal);
    private static readonly HashSet<string> Queued = new(StringComparer.Ordinal);
    private static readonly Queue<PendingRecord[]> Batches = new();
    private static readonly System.Threading.ManualResetEventSlim WriterIdle = new(true);
    private static bool WorkerActive;
    private static string Path;

    private sealed class PendingRecord
    {
        public string Text;
        public string Origin;
        public int SourceId;
        public float SeenAt;
    }

    public static void Initialize()
    {
        try
        {
            Path = System.IO.Path.Combine(Paths.ConfigPath, FileName);
            if (!File.Exists(Path))
                return;
            foreach (var line in File.ReadLines(Path, Utf8NoBom))
            {
                var fields = line.Split('\t');
                if (fields.Length < 2 || (fields[0] != "u1" && fields[0] != "u2"))
                    continue;
                try
                {
                    var src = Encoding.UTF8.GetString(Convert.FromBase64String(fields[1]));
                    if (!string.IsNullOrEmpty(src))
                        Persisted.Add(src);
                }
                catch
                {
                    // An invalid old record must not block the game's text pipeline.
                }
            }
        }
        catch (Exception ex)
        {
            AutoTranslatorBruteForceFixPlugin.PluginLog?.LogWarning($"unmatched ledger unavailable: {ex.Message}");
        }
    }

    public static void Observe(string src, object observedBy)
    {
        if (string.IsNullOrEmpty(src))
            return;
        lock (Gate)
        {
            if (Persisted.Contains(src))
                return;
            var sourceId = ObserverId(observedBy);
            var origin = DescribeOrigin(observedBy);
            var key = sourceId + "\u001f" + src;
            if (Pending.ContainsKey(key) || Queued.Contains(src))
                return;
            // A typewriter emits growing prefixes. Remove prefixes only from the same control.
            foreach (var pair in Pending.Where(pair =>
                         pair.Value.SourceId == sourceId &&
                         src.Length > pair.Value.Text.Length &&
                         src.StartsWith(pair.Value.Text, StringComparison.Ordinal)).ToArray())
                Pending.Remove(pair.Key);
            Pending[key] = new PendingRecord
            {
                Text = src,
                Origin = origin,
                SourceId = sourceId,
                SeenAt = Time.unscaledTime,
            };
        }
    }

    public static void Flush(float now)
    {
        QueueReady(now, force: false);
    }

    public static void FlushAndWait(float now)
    {
        QueueReady(now, force: true);
        try
        {
            WriterIdle.Wait(TimeSpan.FromSeconds(1));
        }
        catch (Exception ex)
        {
            AutoTranslatorBruteForceFixPlugin.PluginLog?.LogWarning($"unmatched ledger exit flush failed: {ex.Message}");
        }
    }

    private static void QueueReady(float now, bool force)
    {
        List<PendingRecord> ready;
        lock (Gate)
        {
            ready = Pending.Where(pair => force || now - pair.Value.SeenAt >= SettleSeconds)
                .Select(pair => pair.Value)
                .ToList();
            foreach (var record in ready)
            {
                Pending.Remove(record.SourceId + "\u001f" + record.Text);
                Queued.Add(record.Text);
            }
            if (ready.Count == 0)
                return;
            var batch = ready
                .GroupBy(record => record.Text, StringComparer.Ordinal)
                .Select(group => group.First())
                .ToArray();
            Batches.Enqueue(batch);
            WriterIdle.Reset();
            if (!WorkerActive)
            {
                WorkerActive = true;
                System.Threading.ThreadPool.QueueUserWorkItem(DrainBatches);
            }
        }
    }

    private static void DrainBatches(object _)
    {
        while (true)
        {
            PendingRecord[] batch;
            lock (Gate)
            {
                if (Batches.Count == 0)
                {
                    WorkerActive = false;
                    WriterIdle.Set();
                    return;
                }
                batch = Batches.Dequeue();
            }
            AppendBatch(batch);
        }
    }

    private static void AppendBatch(IReadOnlyList<PendingRecord> batch)
    {
        try
        {
            string path;
            string content;
            lock (Gate)
            {
                path = Path;
                content = string.Concat(batch.Where(record => !Persisted.Contains(record.Text))
                    .Select(record =>
                        "u2\t" + Convert.ToBase64String(Encoding.UTF8.GetBytes(record.Text)) + "\t" +
                        Convert.ToBase64String(Encoding.UTF8.GetBytes(record.Origin ?? string.Empty)) + Environment.NewLine));
            }
            if (!string.IsNullOrEmpty(content))
            {
                var dir = System.IO.Path.GetDirectoryName(path);
                if (string.IsNullOrEmpty(dir))
                    throw new IOException("ledger path has no directory");
                Directory.CreateDirectory(dir);
                File.AppendAllText(path, content, Utf8NoBom);
            }
            lock (Gate)
            {
                foreach (var record in batch)
                {
                    Persisted.Add(record.Text);
                    Queued.Remove(record.Text);
                }
            }
            foreach (var record in batch)
                AutoTranslatorBruteForceFixPlugin.PluginLog?.LogInfo(
                    "unmatched " + record.Text.Replace("\r", "\\r").Replace("\n", "\\n"));
        }
        catch (Exception ex)
        {
            lock (Gate)
            {
                foreach (var record in batch)
                {
                    Queued.Remove(record.Text);
                    Pending[record.SourceId + "\u001f" + record.Text] = new PendingRecord
                    {
                        Text = record.Text,
                        Origin = record.Origin,
                        SourceId = record.SourceId,
                        SeenAt = 0f,
                    };
                }
            }
            AutoTranslatorBruteForceFixPlugin.PluginLog?.LogWarning($"unmatched ledger write failed: {ex.Message}");
        }
    }

    private static int ObserverId(object observedBy)
    {
        try
        {
            return observedBy is UnityEngine.Object unityObject ? unityObject.GetInstanceID() : 0;
        }
        catch
        {
            return 0;
        }
    }

    private static string DescribeOrigin(object observedBy)
    {
        try
        {
            if (observedBy is not Component component || component.gameObject == null)
                return string.Empty;
            var sceneName = component.gameObject.scene.name ?? string.Empty;
            var controlName = component.gameObject.name ?? string.Empty;
            if (sceneName.Length == 0 && controlName.Length == 0)
                return string.Empty;
            return "scene=" + sceneName + ";control=" + controlName;
        }
        catch
        {
            return string.Empty;
        }
    }
}

internal static class StaticTextTable
{
    private static readonly Dictionary<string, string> Exact = new(StringComparer.Ordinal);
    private static readonly List<KeyValuePair<Regex, string>> Regexes = new();

    public static int Load(string folder)
    {
        Exact.Clear();
        Regexes.Clear();
        if (!Directory.Exists(folder))
            return 0;
        foreach (var path in Directory.GetFiles(folder, "*.txt")
                     .OrderBy(p => System.IO.Path.GetFileName(p).StartsWith("_", StringComparison.Ordinal) ? 0 : 1)
                     .ThenBy(p => System.IO.Path.GetFileName(p), StringComparer.Ordinal))
        {
            foreach (var raw in File.ReadAllLines(path, Encoding.UTF8))
            {
                var line = raw.Trim();
                if (line.Length == 0 || line[0] == '#')
                    continue;
                if (line.StartsWith("r:\"", StringComparison.Ordinal))
                {
                    var end = line.IndexOf("\"=", 3, StringComparison.Ordinal);
                    if (end < 0)
                        continue;
                    var pattern = line.Substring(3, end - 3);
                    var dest = Unescape(line.Substring(end + 2));
                    try
                    {
                        Regexes.Add(new KeyValuePair<Regex, string>(
                            new Regex(pattern, RegexOptions.CultureInvariant),
                            dest));
                    }
                    catch
                    {
                        // skip bad per-game regex
                    }
                    continue;
                }
                var eq = IndexOfUnescapedEquals(line);
                if (eq <= 0)
                    continue;
                var src = Unescape(line.Substring(0, eq));
                var dst = Unescape(line.Substring(eq + 1));
                if (src.Length == 0)
                    continue;
                Exact[src] = dst;
            }
        }
        return Exact.Count;
    }

    public static bool TryGet(string src, out string dst, object observedBy = null)
    {
        src = StripInvisible(src);
        if (LookupExact(src, out dst))
            return true;
        var folded = src.Replace('♥', '♡');
        if (folded != src && LookupExact(folded, out dst))
            return true;
        var oneline = folded.Replace("\r", "").Replace("\n", "");
        if (oneline != folded && LookupExact(oneline, out dst))
            return true;
        foreach (var pair in Regexes)
        {
            if (!pair.Key.IsMatch(src) && !pair.Key.IsMatch(folded))
                continue;
            var from = pair.Key.IsMatch(src) ? src : folded;
            dst = pair.Key.Replace(from, pair.Value);
            return dst != src;
        }
        if (src.Length >= 10 && TryPrefix(src, out dst))
            return true;
        if (folded.Length >= 10 && folded != src && TryPrefix(folded, out dst))
            return true;
        NoteUnmatched(src, observedBy);
        dst = null;
        return false;
    }

    private static string StripInvisible(string src)
    {
        if (string.IsNullOrEmpty(src))
            return src;
        return src.Trim('\u180e', '\u200b', '\ufeff', '\u00a0');
    }

    private static void NoteUnmatched(string src, object observedBy)
    {
        if (src == null || src.Length < 2)
            return;
        if (!HasKana(src))
            return;
        RuntimeUnmatchedLedger.Observe(src, observedBy);
    }

    private static bool HasKana(string src)
    {
        foreach (var c in src)
        {
            if (c >= '\u3041' && c <= '\u3096')
                return true;
            if (c >= '\u30A1' && c <= '\u30FA' || c == '\u30FC')
                return true;
        }
        return false;
    }

    // Same moan alphabet as local_qwen._VOCAL_CHAR_RE. Not all hiragana:
    // that would log every typewriter prefix of every line.
    private const string VocalChars =
        "ぁあぃいぅうぇえぉおんっッふはひへほー〜～つ♥♡❤！!？?…。．.⋯" +
        "ァアィイゥウェエォオンフハヒヘホ";

    private static bool IsShortVocal(string src)
    {
        if (src == null || src.Length < 2 || src.Length > 7)
            return false;
        var kana = false;
        foreach (var c in src)
        {
            if (VocalChars.IndexOf(c) < 0)
                return false;
            if (c >= '\u3041' && c <= '\u3096' || c >= '\u30A1' && c <= '\u30FA' || c == '\u30FC')
                kana = true;
        }
        return kana;
    }

    private static bool LookupExact(string src, out string dst)
    {
        if (Exact.TryGetValue(src, out dst) && dst != src)
            return true;
        dst = null;
        return false;
    }

    private static bool TryPrefix(string src, out string dst)
    {
        string bestKey = null;
        foreach (var key in Exact.Keys)
        {
            if (key.Length <= src.Length || !key.StartsWith(src, StringComparison.Ordinal))
                continue;
            if (bestKey == null || key.Length < bestKey.Length)
                bestKey = key;
        }
        if (bestKey == null)
        {
            dst = null;
            return false;
        }
        dst = Exact[bestKey];
        return dst != src;
    }

    private static int IndexOfUnescapedEquals(string line)
    {
        for (var i = 0; i < line.Length; i++)
        {
            if (line[i] != '=')
                continue;
            if (i > 0 && line[i - 1] == '\\')
                continue;
            return i;
        }
        return -1;
    }

    private static string Unescape(string s) => s.Replace("\\=", "=").Replace("\\n", "\n");
}
