using System.Text.Json;
using QwenLocalChat.Core;

internal static class DialogueMarkdownIntegrityTests
{
    public static void PreservesBodyWhitespace()
    {
        const string prompt = "\u3000\u3000风铃, \"羽毛\"\r\n{hero}\\N[1]🪶  ";
        const string code = "    # 风铃\r\n    print(\"{hero}\")\r\n";
        var turns = ConversationExport.FromTranscript([("你", prompt), ("AI", code)]);

        ExpectMarkdown(turns,
            "## 你", "", prompt, "",
            "## AI", "", code, "", "");
    }

    public static void KeepsFiltersAndLayout()
    {
        var turns = ConversationExport.FromTranscript([
            ("你", "你好"),
            ("旁白", "不要导出"),
            ("AI", "\t\u3000\r\n"),
            ("SYSTEM", "说明"),
            ("Qwen", "旧回复"),
            ("AI", "新回复"),
        ]);
        if (turns.Count != 4)
            throw new InvalidOperationException("Transcript filtering must skip blank and unsupported rows.");

        ExpectMarkdown([.. turns, new("你", " \t\u3000")],
            "## 你", "", "你好", "",
            "## SYSTEM", "", "说明", "",
            "## Qwen", "", "旧回复", "",
            "## AI", "", "新回复", "", "");
    }

    public static void RepeatedSave()
    {
        var root = Directory.CreateTempSubdirectory("markdown-export-");
        try
        {
            var a = root.CreateSubdirectory("甲 交付").FullName;
            var b = root.CreateSubdirectory("乙 交付").FullName;
            var target = Path.Combine(a, "同名稿.md");
            var other = Path.Combine(b, "同名稿.md");
            var attachment = Path.Combine(a, "附件.txt");
            File.WriteAllText(target, "甲的手改稿");
            File.WriteAllText(other, "乙的独立稿");
            File.WriteAllText(attachment, "甲的附件");

            void Save(string body) => ConversationExport.SaveMarkdownAsync(target, body).GetAwaiter().GetResult();
            void CheckFiles(string expected)
            {
                if (!File.ReadAllBytes(target).SequenceEqual(System.Text.Encoding.UTF8.GetBytes(expected))
                    || File.ReadAllText(other) != "乙的独立稿" || File.ReadAllText(attachment) != "甲的附件"
                    || Directory.EnumerateFiles(a).Count() != 2 || Directory.EnumerateFiles(b).Count() != 1)
                    throw new InvalidOperationException("A repeated export changed the wrong file or left partial output.");
            }

            // Fail after a valid prefix longer than the writer's buffer, with and without a prior file.
            var fresh = Path.Combine(root.FullName, "同名稿.md");
            var broken = new string('稿', 8192) + "\ud83d";
            foreach (var path in new[] { target, fresh })
            {
                try
                {
                    ConversationExport.SaveMarkdownAsync(path, broken).GetAwaiter().GetResult();
                    throw new Exception("Broken text was reported as saved.");
                }
                catch (System.Text.EncoderFallbackException) { }
                if (root.EnumerateFiles().Any()) throw new Exception("Failed export left a new file.");
                CheckFiles("甲的手改稿");
            }
            const string revised = "    甲的修改 🪶  \r\n第二行\n";
            ConversationExport.SaveMarkdownAsync(fresh, revised).GetAwaiter().GetResult();
            if (root.EnumerateFiles().Count() != 1 || !File.ReadAllBytes(fresh).SequenceEqual(System.Text.Encoding.UTF8.GetBytes(revised)))
                throw new Exception("New Markdown file did not preserve the selected content.");
            CheckFiles("甲的手改稿");
            if (OperatingSystem.IsWindows())
            {
                // Preserve both a reader denying replacement and one denying direct writes.
                foreach (var share in new[] { FileShare.ReadWrite, FileShare.Delete })
                {
                    using (File.Open(target, FileMode.Open, FileAccess.Read, share))
                    {
                        try { Save(revised); throw new Exception("Export rewrote a file in use."); }
                        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
                    }
                    CheckFiles("甲的手改稿");
                }
            }
            Save(revised);
            CheckFiles(revised);
            Save("甲");
            CheckFiles("甲");
            if (File.ReadAllText(fresh) != revised) throw new Exception("Replaced a different copy with the same name.");
        }
        finally { root.Delete(true); }
    }

    private static void ExpectMarkdown(IReadOnlyList<ConversationTurn> turns, params string[] sections)
    {
        var stamp = new DateTimeOffset(2026, 12, 27, 15, 30, 0, TimeSpan.FromHours(8));
        string[] lines = [
            "# Local AI 对话导出", "", $"导出时间：{stamp:yyyy-MM-dd HH:mm:ss zzz}", "", "---", "",
            .. sections,
        ];
        var expected = string.Join(Environment.NewLine, lines);
        var actual = ConversationExport.ToMarkdown(turns, stamp);
        if (!string.Equals(expected, actual, StringComparison.Ordinal))
            throw new InvalidOperationException(
                $"Expected Markdown {JsonSerializer.Serialize(expected)}, got {JsonSerializer.Serialize(actual)}.");
    }
}
