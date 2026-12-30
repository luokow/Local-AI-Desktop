using System.Text;
using QwenLocalChat.Core;

internal static class TextImportIntegrityTests
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    public static void Selection()
    {
        var first = Path.GetFullPath(Path.Combine("甲", "同名.txt"));
        var saved = Path.Combine(Path.GetDirectoryName(first)!, "草稿", "..", "同名.txt");
        var other = Path.GetFullPath(Path.Combine("乙", "同名.txt"));
        var picture = Path.GetFullPath(Path.Combine("甲", "图片.png"));
        string[] current = [saved, picture];

        var added = ChatAttachmentComposer.AdditionalPaths(current, [picture, first, other, "尾项.txt"], 1);
        Check(added.SequenceEqual([other]) && current.SequenceEqual([saved, picture]),
            "Repeated picks must not use the last slot or rewrite a restored path.");
        Check(ChatAttachmentComposer.AdditionalPaths([], [first, first.ToUpperInvariant(), other], 2)
            .SequenceEqual([first, other]), "Deduplicate within a pick, not by filename.");
        Check(ChatAttachmentComposer.AdditionalPaths(current, [other], 0).Count == 0,
            "A full draft must not accept a new attachment.");

        // Reselect the picture: only the other slot participates in duplicate detection.
        Check(ChatAttachmentComposer.AdditionalPaths([saved], [first], 1).Count == 0
            && ChatAttachmentComposer.AdditionalPaths([saved], [picture], 1).SequenceEqual([picture]),
            "Replacing a file must not alias a neighbor, but refreshing its own path is valid.");

        var loaded = new ChatAttachmentLoadResult([
            new(first, "同名.txt", ChatAttachmentKind.Text, "甲原文"),
            new(picture, "图片.png", ChatAttachmentKind.Image) { ImageBytes = [1] }], []);
        Check(loaded.UnavailablePaths([saved, picture, first, other]).SequenceEqual([first, other])
            && loaded.UnavailablePaths(current).Count == 0,
            "Name each unserved slot in a legacy draft, including a duplicate spelling of a readable file.");
    }

    public static void Decode()
    {
        var dir = Directory.CreateTempSubdirectory("local-ai-text-");
        try
        {
            const string body = "中文稿 $E=mc^2$ 𠀀\r\n第二行\n";
            var paths = new[]
            {
                Path.Combine(dir.FullName, "同名.txt"),
                Path.Combine(dir.FullName, "大端.md"),
                Path.Combine(dir.FullName, "有标记.csv"),
                Path.Combine(dir.CreateSubdirectory("另一份").FullName, "同名.txt"),
            };
            Encoding[] encodings = [Encoding.Unicode, Encoding.BigEndianUnicode, Encoding.UTF8, new UTF8Encoding(false)];
            var expected = new[] { body, "乙" + body, "丙" + body, "丁\uFFFD" + body };
            for (var i = 0; i < paths.Length; i++)
                File.WriteAllText(paths[i], expected[i], encodings[i]);

            var loaded = ChatAttachmentComposer.Load(paths, ChatAttachmentPolicy.SafeDefaults);
            Check(loaded.Errors.Count == 0 && loaded.Readable.Select(a => a.TextContent).SequenceEqual(expected),
                $"BOM decoding, literal U+FFFD or file order changed. {string.Join(" ", loaded.Errors)}");
            var fit = Fit(loaded.Attachments, 2048);
            Check(!fit.HasMissingAttachmentContent && fit.IncludedAttachmentCharacters == expected.Sum(s => s.Length)
                && fit.OmittedAttachmentCharacters == 0 && fit.PromptTokens == fit.Message.Length,
                "Complete text should fit without warnings.");
            var restored = ChatTurnInput.Restore("", new ChatMessage("user", fit.Message) { Sources = fit.Sources });
            Check(!restored.Missing && restored.Prompt == "核对"
                && restored.Files.Select(f => f.FileName).SequenceEqual(paths.Select(p => Path.GetFileName(p)))
                && restored.Files.Select(f => f.TextContent).SequenceEqual(expected),
                "Stored source offsets must keep same-named files separate, including formulas and line endings.");

            var path = paths[0];
            void Reject(byte[] bytes, string reason)
            {
                File.WriteAllBytes(path, bytes);
                var result = ChatAttachmentComposer.Load([path], ChatAttachmentPolicy.SafeDefaults);
                var item = result.Attachments.Single();
                Check(!item.IsReadable && item.TextContent is null && item.Error is { } error
                    && result.Errors.Single() == error && error.Contains(Path.GetFileName(path)) && error.Contains(reason),
                    $"Damaged or binary input {Convert.ToHexString(bytes)} must fail with a useful file error.");
            }

            Reject([0x41, 0xC3, 0x28, 0x42], "编码");
            Reject([0xEF, 0xBB, 0xBF, 0xE4, 0xB8], "编码");
            Reject([0xFF, 0xFE, 0x41, 0, 0x42], "编码");
            Reject([0xFE, 0xFF, 0xD8, 0], "编码");
            Reject([0x41, 0, 0x42], "文本");
            Reject([0xFF, 0xFE, 0x41, 0, 0, 0, 0x42, 0], "文本");
            Reject([0xFE, 0xFF, 0, 0x41, 0, 0, 0, 0x42], "文本");
        }
        finally { dir.Delete(true); }
    }

    public static void Limits()
    {
        var dir = Directory.CreateTempSubdirectory("local-ai-limits-");
        try
        {
            var path = Path.Combine(dir.FullName, "长稿.txt");
            var policy = ChatAttachmentPolicy.SafeDefaults;
            var prefix = new string('前', 11_999);
            File.WriteAllText(path, prefix + "😀尾");
            var clipped = ChatAttachmentComposer.Load([path], policy).Readable.Single();
            Check(clipped.Truncated && clipped.TextContent == prefix && File.ReadAllText(path) == prefix + "😀尾",
                "The default limit must back off a split pair without modifying the original.");
            var fitted = Fit([clipped], 20_000);
            Check(fitted.PerFileTruncatedFiles.SequenceEqual(["长稿.txt"]) && fitted.ContextTruncatedFiles.Count == 0
                && fitted.IncludedAttachmentCharacters == 11_999 && fitted.OmittedAttachmentCharacters == 0
                && fitted.Sources!.Files.Single() is { Length: 11_999, Truncated: true },
                "A file cap must remain distinguishable from context clipping.");

            var large = new string('文', 59_999) + "😀" + new string('文', 59_997) + "𠀀";
            File.WriteAllText(path, large, Encoding.BigEndianUnicode);
            var max = policy with { MaxCharsPerFile = 120_000 };
            var full = ChatAttachmentComposer.Load([path], max).Readable.Single();
            Check(!full.Truncated && full.TextContent == large, "Keep the last complete pair at the upper limit.");
            var reduced = Fit([full], 60_000);
            var slice = reduced.Sources!.Files.Single();
            Check(reduced.PromptTokens == 60_000 && slice.Truncated && slice.Length == reduced.IncludedAttachmentCharacters
                && reduced.Message.Substring(slice.Offset, slice.Length) == large[..slice.Length]
                && reduced.OmittedAttachmentCharacters == 120_000 - slice.Length,
                "A split at the first search probe must not corrupt a large file or waste the remaining budget.");
            var shorter = ChatAttachmentComposer.Load([path], max with { MaxCharsPerFile = 119_999 }).Readable.Single();
            Check(shorter.Truncated && shorter.TextContent == large[..119_998], "Honor the user's smaller cap.");

            var custom = Path.Combine(dir.FullName, "附录.tex");
            File.WriteAllText(custom, new string('a', 4096));
            var small = policy with { MaxBytesPerFile = 4096, MaxFiles = 1, ExtraExtensions = ".tex" };
            Check(ChatAttachmentComposer.Load([custom], policy).Errors.Single().Contains("类型")
                && ChatAttachmentComposer.Load([path], policy with { AllowText = false }).Errors.Single().Contains("类型"),
                "Decoding must respect file type and disabled text settings.");
            var allowed = ChatAttachmentComposer.Load([custom, path], small);
            Check(allowed.Attachments.Count == 1 && allowed.Readable.Single().TextContent!.Length == 4096,
                "Custom extension, exact byte cap and file count must all apply.");
            File.AppendAllText(custom, "b");
            Check(ChatAttachmentComposer.Load([custom], small).Errors.Single().Contains("上限"),
                "Reject one byte beyond the user's file size limit.");
        }
        finally { dir.Delete(true); }
    }

    public static void Context()
    {
        var nl = Environment.NewLine;
        var header = "核对" + nl + nl + "<attached_file name=\"red-104.txt\">" + nl;
        var end = nl + "[truncated]" + nl + "</attached_file>";
        var original = new ChatAttachment("red-104.txt", "red-104.txt", ChatAttachmentKind.Text,
            "甲😀" + new string('乙', 61));
        foreach (var (room, expected) in new[] { (3, "甲😀"), (2, "甲"), (4, "甲😀乙") })
        {
            var preview = ChatAttachmentComposer.FitToContext([original], room);
            Check(preview == new ChatAttachmentBudget(64, expected.Length, 64 - expected.Length, 1),
                $"Preview counts half a character for room {room}.");
            var budget = header.Length + room + end.Length;
            var fitted = Fit([original], budget);
            Check(fitted.Message == header + expected + end && fitted.PromptTokens == fitted.Message.Length
                && fitted.PromptTokens <= budget && fitted.IncludedAttachmentCharacters == expected.Length
                && fitted.OmittedAttachmentCharacters == 64 - expected.Length
                && fitted.ContextTruncatedFiles.SequenceEqual(["red-104.txt"])
                && fitted.Sources!.Files.Single() == new ChatFileSlice("red-104.txt", header.Length, expected.Length, true),
                $"Retain the longest complete prefix and its source at room {room}.");
        }

        var first = original with { TextContent = "😀𠀀" + new string('尾', 60) };
        var later = new ChatAttachment("后.txt", "后.txt", ChatAttachmentKind.Text, "后");
        Check(ChatAttachmentComposer.FitToContext([first, later], 1) == new ChatAttachmentBudget(65, 0, 65, 2),
            "A spare half-pair must not let a later file jump the queue.");
        var omitted = Fit([first, later], header.Length + 1 + end.Length);
        Check(omitted.Message == "核对" && omitted.Sources is null && omitted.IncludedAttachmentCharacters == 0
            && omitted.OmittedAttachmentCharacters == 65 && omitted.ContextTruncatedFiles.Count == 0
            && omitted.ContextOmittedFiles.SequenceEqual(["red-104.txt", "后.txt"]),
            "If the first scalar cannot fit, omit the entire suffix in order.");
        var partial = Fit([first, later], header.Length + 3 + end.Length);
        Check(partial.Message == header + "😀" + end && partial.ContextTruncatedFiles.SequenceEqual(["red-104.txt"])
            && partial.ContextOmittedFiles.SequenceEqual(["后.txt"]) && partial.OmittedAttachmentCharacters == 63,
            "Adjacent pairs must preserve the file-specific truncation and omission warnings.");

        // Token costs may decrease when another character completes a token.
        // Keep the existing probes for ordinary text; the third character here fits.
        var variable = new CharacterCounter(text => text.Count(ch => ch == '字') switch
        {
            0 => 40, 3 => 200, _ => 201,
        });
        var chosen = ChatAttachmentContextFitter.FitAttachmentsAsync([], "核对",
            [original with { TextContent = new string('字', 13) }], 200, variable).GetAwaiter().GetResult();
        Check(chosen.Message == header + "字字字" + end && chosen.PromptTokens == 200
            && variable.Probes.Count(text => text == chosen.Message) == 1,
            "Keep the fitted content and reuse the actual count of the chosen prefix.");
        var empty = new CharacterCounter();
        var none = ChatAttachmentContextFitter.FitAttachmentsAsync([], "核对", [original], 2, empty)
            .GetAwaiter().GetResult();
        Check(none.Message == "核对" && none.PromptTokens == 2 && none.ContextOmittedFiles.Count == 1
            && empty.Probes.Count(text => text == none.Message) == 1,
            "Use the measured base prompt when all files are omitted.");
    }

    private static FittedAttachmentMessage Fit(IReadOnlyList<ChatAttachment> files, int budget)
        => ChatAttachmentContextFitter.FitAttachmentsAsync([], "核对", files, budget, new CharacterCounter())
            .GetAwaiter().GetResult();

    private sealed class CharacterCounter(Func<string,int>? cost = null) : IPromptTokenCounter
    {
        private static readonly UTF8Encoding Strict = new(false, true);
        public List<string> Probes { get; } = [];

        public Task<int> CountAsync(IReadOnlyList<ChatMessage> messages, CancellationToken cancellationToken = default)
        {
            // A correct final message can hide an invalid intermediate binary-search probe.
            foreach (var message in messages) Strict.GetByteCount(message.Content);
            var payload = messages.Last().Content;
            Probes.Add(payload);
            return Task.FromResult(cost?.Invoke(payload) ?? messages.Sum(m => m.Content.Length));
        }
    }
}
