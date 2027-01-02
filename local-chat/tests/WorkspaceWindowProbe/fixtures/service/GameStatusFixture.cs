// A private process receiver for the game panel. Exercise the shipped script selection
// without running any model, opening a network connection or launching an actual game.
using System;
using System.IO;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

internal static class GameStatusFixture
{
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);
    static string Env(string name) { return Environment.GetEnvironmentVariable(name); }
    static bool Flag(string name) { return File.Exists(name); }
    static void Hold(string name)
    {
        var end = DateTime.UtcNow.AddSeconds(75);
        while (!Flag(name) && DateTime.UtcNow < end) Thread.Sleep(90);
        if (!Flag(name)) throw new TimeoutException(name);
    }
    static void Send(object data) { Console.WriteLine(Json.Serialize(data)); }

    static int Main(string[] args)
    {
        var root = Env("LOCAL_AI_FRAME_TEST");
        if (String.IsNullOrEmpty(root)) return 2;
        var pack = Path.Combine(root, "pack");
        if (!String.Equals(Environment.CurrentDirectory, pack, StringComparison.OrdinalIgnoreCase)
            || !Flag("game-status-fixture") || args.Length != 6 || args[0] != "-u"
            || Path.GetFileName(args[1]) != "one_click_rm.py" || args[2] != "--output-root" || args[3] != pack
            || args[4] != "--progress-jsonl" || args[5] != Path.Combine(Path.GetDirectoryName(root), "demo")) return 3;
        if (String.IsNullOrEmpty(Env("HANHUA_API_BATCH")) || String.IsNullOrEmpty(Env("HANHUA_JOB_ID"))
            || String.IsNullOrEmpty(Env("HANHUA_COVERAGE_RUN_ID"))) return 4;
        Console.OutputEncoding = Utf8;
        var output = Path.Combine(pack, "demo-cn");
        Directory.CreateDirectory(Path.Combine(output, "data"));
        File.WriteAllText(Path.Combine(output, "data/System.json"), "{\"gameTitle\":\"中文\"}", Utf8);
        File.WriteAllText(Path.Combine(output, "来源.txt"), args[5], Utf8);
        File.Copy(Path.Combine(args[5], "Game.exe"), Path.Combine(output, "Game.exe"));
        if (Flag("progress"))
        {
            Console.WriteLine(new string('=', 60));
            Console.WriteLine("正在复制游戏到: " + output);
            Console.WriteLine("翻译走填字口 127.0.0.1:7770。先开 Local AI，不要同时开 MiniMax H3。");
            Console.WriteLine("开始翻译 32 句，可以去干别的，别关这个窗口。");
            Send(new { type="phase", phase="translate", total=32, message="开始翻译 32 句" });
            Console.WriteLine("translate 32/743 empty keys engine=local model=unit-test");
            Console.WriteLine("batch failed, trying one by one: GaltranslLineCountError: unexpected galtransl reply length");
            for (int n = 8; n <= 32; n += 8)
                Send(new { type="progress", phase="translate", done=n, total=32,
                    message="已处理 " + n + "/32，有效 1，待复核 0，同形短词 " + (n-1) + (n == 32 ? "，预计剩余 0 秒" : "") });
            Console.WriteLine("done filled=1 attention=31 total=743");
            Console.WriteLine("正在写回游戏文件…");
            Send(new { type="phase", phase="inject", message="正在写回游戏文件" });
            Console.WriteLine("已保留原文，有 2 处需要确认。");
        }
        Send(new { type="phase", phase="inject", outcome="not_ready", output, message="QA" });
        Hold("ready");
        if (Flag("unverified"))
        {
            Send(new { type="done", phase="inject", outcome="writeback_review", output, message="QA" });
            return 0;
        }
        Send(new { type="phase", phase="inject", outcome="game_ready", output, message=Flag("busy-reader") ? "QA ready" : "QA" });
        if (Flag("busy-reader"))
        {
            Hold("released");
            for (int i = 1; i < 32; ++i)
                Send(new { type="phase", phase="inject", message="正在本机识别第 " + i + " 张游戏贴图" });
            File.WriteAllText("counters", "");
            Hold("checked");
        }
        Send(new { type="phase", phase="inject", message="正在识别第 2 张贴图" });
        Hold("end");
        if (Flag("coverage"))
        {
            var folder = Directory.CreateDirectory(Path.Combine(pack, "work/demo-cn"));
            var report = new { version=1, job_id=Env("HANHUA_JOB_ID"), run_id=Env("HANHUA_COVERAGE_RUN_ID"),
                unit="distinct_source_keys", extracted=32, translated_before_review=17,
                write_key_operations=18, write_location_operations=29 };
            File.WriteAllText(Path.Combine(folder.FullName, "coverage-summary.json"), Json.Serialize(report), Utf8);
        }
        Send(new { type="done", phase="inject", outcome="writeback_complete", output, message="QA" });
        return 0;
    }
}
