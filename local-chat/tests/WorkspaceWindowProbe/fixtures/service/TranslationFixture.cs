// A private process receiver for queued starts. No Python imports, model or provider.
// Inspect the actual argv and environment from the installed client even when the
// selected engine uses the bundled script instead of the configurable tool pack.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

internal static class TranslationFixture
{
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    private static readonly string Root = Environment.GetEnvironmentVariable("LOCAL_AI_FRAME_TEST");
    private static string FileAt(string name) { return Path.Combine(Root, name); }
    private static bool Flag(string name) { return File.Exists(FileAt(name)); }
    private static void Append(string name, string line)
    {
        File.AppendAllText(FileAt(name + ".jsonl"), line + "\n", new UTF8Encoding(false));
    }
    private static void Hold(string flag)
    {
        var deadline = DateTime.UtcNow.AddSeconds(90);
        while (!Flag(flag) && DateTime.UtcNow < deadline) Thread.Sleep(70);
        if (!Flag(flag)) throw new TimeoutException(flag);
    }

    private static int Main(string[] args)
    {
        if (String.IsNullOrEmpty(Root) || !Flag("queue-fixture") ||
            !String.Equals(Environment.CurrentDirectory, FileAt("fake-hanhua-pack"), StringComparison.OrdinalIgnoreCase))
            return 2;
        if (args.Length < 4 || args[0] != "-u" || Path.GetFileName(args[1]) != "one_click_rm.py"
            || args[args.Length-2] != "--progress-jsonl") return 3;
        var input = args[args.Length-1];
        var source = Path.GetFileName(input);
        if (!Directory.Exists(input) || input != FileAt(source) ||
            (source != "source-a" && source != "source-b" && source != "source-c")) return 4;
        var local = Array.IndexOf(args, "--local") >= 0;
        var batch = Environment.GetEnvironmentVariable("HANHUA_API_BATCH");
        var selected = Environment.GetEnvironmentVariable("HANHUA_API_SCOPE");
        var config = Environment.GetEnvironmentVariable("HANHUA_CLOUD_CONFIG");
        if (local)
        {
            if (batch != null || selected != null || config != null) return 5;
        }
        else
        {
            if (batch == null || config != FileAt(@"local-chat\data\hanhua-api.bin")
                || args.Length != 6 || args[2] != "--output-root" || args[3] != FileAt("fake-hanhua-pack")) return 6;
            var data = Json.Deserialize<Dictionary<string,object>>(batch);
            if (selected == null || (string)data["scope_id"] != selected || (int)data["limit"] != 3) return 7;
            Append("approvals", Json.Serialize(new { source, scope = selected, limit = data["limit"],
                job = data["job_id"], session = data["session_id"] }));
        }
        var glossary = Environment.GetEnvironmentVariable("HANHUA_GLOSSARY") ?? "";
        Append("calls", Json.Serialize(new object[] { source, local, glossary }));
        bool handoff = Flag("handoff-case");
        if (source == "source-b" && handoff)
        {
            var path = FileAt(@"local-chat\data\hanhua-jobs.json");
            var log = Json.Deserialize<Dictionary<string,object>>(File.ReadAllText(path));
            foreach (Dictionary<string,object> job in (System.Collections.IEnumerable)log["jobs"])
                if (Path.GetFileName((string)job["source_path"]) == "source-a")
                    Append("events", "A at B start: " + job["status"]);
        }
        Append("events", "start " + source);
        Console.WriteLine(Json.Serialize(new { type="progress", phase="translate", done=1, total=2, message="fixture running" }));
        if (source == "source-a" && handoff)
        {
            Hold("second-progress");
            Append("events", "second-progress source-a");
            Console.WriteLine(Json.Serialize(new { type="progress", phase="translate", done=1, total=3,
                                                    message="source-a second progress" }));
        }
        if (source == "source-a") Hold(Flag("submission-case") ? "release" : "queue-release");
        if (source == "source-b" && handoff) Hold("release-b");
        Console.WriteLine(Json.Serialize(new { type="done", phase="inject", done=2, total=2, message="fixture done", output="ok" }));
        return 0;
    }
}
