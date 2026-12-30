using System.Text;
using QwenLocalChat.Captions;
using QwenLocalChat.Core;

internal static class CaptionFileIntegrityTests
{
    public static void CancelAndRetry()
    {
        WithFolder((renderer, root) =>
        {
            var path = Path.Combine(root, "风铃.srt");
            var cue = new VideoCue("风铃", 1.125, 2.75);
            var token = new CancellationToken(canceled: true);
            try
            {
                renderer.WriteSrtAsync(cue, path, token).GetAwaiter().GetResult();
                throw new Exception("A cancelled cue was reported as saved.");
            }
            catch (OperationCanceledException e) when (e.CancellationToken == token) { }

            if (Directory.EnumerateFileSystemEntries(root).Any())
                throw new Exception("Cancelled SRT export left a file that can block a retry.");
            var saved = renderer.WriteSrtAsync(cue, path).GetAwaiter().GetResult();
            if (saved != path) throw new Exception("Retry changed the chosen output path.");
            CheckFile(path, "1\r\n00:00:01,125 --> 00:00:02,750\r\n风铃\r\n");
            if (Directory.GetFileSystemEntries(root).Length != 1)
                throw new Exception("A successful retry left another file.");
        });
    }

    public static void PreserveCueLines()
    {
        WithFolder((renderer, root) =>
        {
            const string text = "　　风铃 \"羽毛\" 🪶\r\n    {name}\\n";
            var path = Path.Combine(root, "风铃.srt");
            renderer.WriteSrtAsync(new(text, 3599.5, 3600.0625), path).GetAwaiter().GetResult();
            CheckFile(path, "1\r\n00:59:59,500 --> 01:00:00,063\r\n　　风铃 \"羽毛\" 🪶\r\n    {name}\\n\r\n");
        });
    }

    public static void KeepOneCueAcrossBreaks()
    {
        WithFolder((renderer, root) =>
        {
            var other = Path.Combine(root, "mixed.srt");
            renderer.WriteSrtAsync(new("上句\r\r\n \t\n    中句\n下句\r尾声", 0, 3), other).GetAwaiter().GetResult();
            CheckFile(other, "1\r\n00:00:00,000 --> 00:00:03,000\r\n上句\r\n    中句\r\n下句\r\n尾声\r\n");
        });
    }

    public static void RejectBadCues()
    {
        WithFolder((renderer, root) =>
        {
            var path = Path.Combine(root, "bad.srt");
            VideoCue[] invalid = [new("　\r\n ", 0, 1), new("甲", -1, 2), new("乙", 3, 3), new("丙", 4, 3),
                new("丁", double.NaN, 1), new("戊", 1, double.PositiveInfinity),
                new("毫秒舍入后没有时长", 1.0001, 1.0002), new("计时溢出", 2, double.MaxValue)];
            foreach (var cue in invalid)
            {
                try
                {
                    renderer.WriteSrtAsync(cue, path).GetAwaiter().GetResult();
                    throw new Exception("Invalid cue was accepted.");
                }
                catch (InvalidDataException e) when (e.Message == "bad-cue") { }
                if (Directory.EnumerateFileSystemEntries(root).Any())
                    throw new Exception("Invalid cue left an output file.");
            }

            renderer.WriteSrtAsync(new("最短可见间隔", 1.0004, 1.0006), path).GetAwaiter().GetResult();
            CheckFile(path, "1\r\n00:00:01,000 --> 00:00:01,001\r\n最短可见间隔\r\n");
        });
    }

    public static void KeepExistingOutputs()
    {
        WithFolder((renderer, root) =>
        {
            var old = Path.Combine(root, "风铃.srt");
            var empty = Path.Combine(root, "reserved.srt");
            var blocked = Path.Combine(root, "folder.srt");
            File.WriteAllText(old, "另一份风铃");
            File.WriteAllBytes(empty, Array.Empty<byte>());
            Directory.CreateDirectory(blocked);
            var marker = Path.Combine(blocked, "keep.txt");
            File.WriteAllText(marker, "保留");

            foreach (var target in new[] { old, empty, blocked })
            {
                try
                {
                    renderer.WriteSrtAsync(new("这句不能覆盖旧文件", 0, 1), target).GetAwaiter().GetResult();
                    throw new Exception("SRT export replaced or reused an existing path.");
                }
                catch (InvalidDataException e) when (e.Message == "bad-output") { }
                catch (Exception e) when (target == blocked && (e is IOException or UnauthorizedAccessException)) { }
            }
            CheckFile(old, "另一份风铃");
            CheckFile(empty, "");
            CheckFile(marker, "保留");
            if (Directory.GetFileSystemEntries(root).Length != 3)
                throw new Exception("Failed SRT export left a temporary file.");
        });
    }

    private static void CheckFile(string path, string expected)
    {
        if (!File.ReadAllBytes(path).SequenceEqual(Encoding.UTF8.GetBytes(expected)))
            throw new Exception($"Unexpected file bytes for {Path.GetFileName(path)}.");
    }

    private static void WithFolder(Action<VideoCaptionRenderer, string> test)
    {
        var root = Directory.CreateTempSubdirectory("caption-write-");
        try
        {
            var renderer = new VideoCaptionRenderer(new("", root.FullName));
            test(renderer, root.FullName);
        }
        finally { root.Delete(recursive: true); }
    }
}
