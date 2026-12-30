using System.Text.Json.Nodes;
using QwenLocalChat.Core;

internal static class HistoryIdentityTests
{
    private const string ChatFile = """
        {"version":1,"activeId":"left","sessions":[
          {"id":"left","title":"同名稿","draftInput":"甲原稿","project":"小组A","draftAttachmentPaths":["A/同名素材.txt"]},
          {"id":"right","title":"同名稿","draftInput":"乙原稿","project":"小组B","draftAttachmentPaths":["B/同名素材.txt"],
           "draftReference":{"sessionId":"left","title":"同名稿","row":0,"speaker":"你","excerpt":"甲","digest":"first","purpose":"参考"}}]}
        """;
    private const string VideoFile = """
        {"version":1,"activeId":"left","sessions":[
          {"id":"left","title":"同名稿","draftPrompt":"甲手写稿","seed":797,"steps":9,"firstFramePath":"A/首图.png",
           "extraSound":"甲的声音","lastOutputPath":"b.mp4","selectedVersionId":"b","draftSourceId":"a",
           "versions":[{"id":"a","outputPath":"a.mp4","outputSha256":"aa"},
                       {"id":"b","outputPath":"b.mp4","outputSha256":"bb",
                        "edit":{"parentId":"a","changes":{"mute":true},"width":256,"height":256,"durationSeconds":5}}]},
          {"id":"right","title":"同名稿","draftPrompt":"乙原稿","seed":798,"steps":10,"firstFramePath":"B/首图.png",
           "referenceImagePaths":["B/一.png","B/二.png"],"selectedVersionId":"a",
           "versions":[{"id":"a","outputPath":"other.mp4","outputSha256":"cc"}]}]}
        """;
    // Older documents have no version. The editable glossary and the queued one are independent.
    private const string TranslationFile = """
        {"active_id":"left","sessions":[
          {"id":"left","title":"同名稿","sourcePath":"A/同名文件.png","kind":"image","engine":"localQwen",
           "jobId":"left","glossary":"港 = 甲"},
          {"id":"right","title":"同名稿","sourcePath":"B/同名文件.png","kind":"image","engine":"localQwen",
           "glossary":"港 = 乙","isUnsubmittedDraft":true}],
         "queue":[{"sessionId":"left","sourcePath":"A/同名文件.png","kind":"image","engine":"localQwen","glossary":"港 = 已提交"}]}
        """;

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private static void WithFile(string json, Action<string> test)
    {
        var root = Directory.CreateTempSubdirectory("local-ai-history-id-");
        try
        {
            var path = Path.Combine(root.FullName, "sessions.json");
            File.WriteAllText(path, json);
            test(path);
        }
        finally { root.Delete(recursive: true); }
    }

    private static void Intact(string path, byte[] bytes)
    {
        Check(File.ReadAllBytes(path).SequenceEqual(bytes) && Directory.GetFiles(Path.GetDirectoryName(path)!).Length == 1,
            "A rejected history was replaced, moved, or left temporary files.");
    }

    private static void Refuses(Action save)
    {
        try { save(); }
        catch (IOException) { return; }
        throw new InvalidOperationException("A partial or ambiguous history was accepted for saving.");
    }

    // One changed definition per case. References (active, selected, source, parent, job, queue)
    // do not define extra sessions or versions. The same take ID is legal in another session.
    private static IEnumerable<string> InvalidIds(string good, bool versions = false)
    {
        var other = versions ? "b" : "left";
        foreach (var replacement in new[] { "   ", other, " " + other + "\t", "", null, "missing", "number", "null-row" })
        {
            var document = JsonNode.Parse(good)!;
            var rows = document["sessions"]!.AsArray();
            if (versions) rows = rows[0]!["versions"]!.AsArray();
            var index = versions ? 0 : 1;
            if (replacement == "null-row") rows[index] = null;
            else if (replacement == "missing") rows[index]!.AsObject().Remove("id");
            else if (replacement == "number") rows[index]!["id"] = 7;
            else rows[index]!["id"] = replacement;
            yield return document.ToJsonString();
        }
        // An omitted legacy selection is different from a saved pointer that
        // no longer names any owner. The latter must not fall through to row one.
        var pointer = versions ? "selectedVersionId" : good.Contains("\"active_id\"") ? "active_id" : "activeId";
        var data = JsonNode.Parse(good)!;
        var owner = versions ? data["sessions"]![0]! : data;
        owner[pointer] = "absent";
        yield return data.ToJsonString();
        owner[pointer] = 7;
        yield return data.ToJsonString();
    }

    public static void Controls()
    {
        WithFile(ChatFile, path =>
        {
            var store = new ConversationSessionStore(path);
            var work = new ConversationSessionWorkspace();
            Check(store.LoadInto(work).Restored && work.Active.Id == "left" &&
                work.TryActivate("right", _ => { }, out _) && work.Active.DraftInput == "乙原稿", "Cannot edit the second chat.");
            work.Active.DraftInput = "只改乙";
            store.Save(work);
            var opened = new ConversationSessionWorkspace();
            Check(new ConversationSessionStore(path).LoadInto(opened).Restored && opened.Active.Id == "right", "Wrong chat reopened.");
            CheckChats(opened, "只改乙");
        });

        WithFile(VideoFile, path =>
        {
            var store = new VideoSessionStore(path);
            var work = new VideoSessionWorkspace();
            Check(store.LoadInto(work).Restored && work.Active.Id == "left" &&
                work.TryActivate("right", _ => { }, out _) && work.Active.DraftPrompt == "乙原稿", "Cannot edit the second video.");
            work.Active.DraftPrompt = "只改乙";
            store.Save(work);
            var opened = new VideoSessionWorkspace();
            Check(new VideoSessionStore(path).LoadInto(opened).Restored && opened.Active.Id == "right", "Wrong video reopened.");
            CheckVideos(opened, "只改乙");
        });
        var shared = JsonNode.Parse(VideoFile)!;
        shared["sessions"]![0]!["draftSourceId"] = "b";
        WithFile(shared.ToJsonString(), path =>
        {
            var store = new VideoSessionStore(path);
            var work = new VideoSessionWorkspace();
            Check(store.LoadInto(work).Restored && work.Active.SelectedVersionId == "b", "A source may be the selected take.");
            work.Active.DraftPrompt = "只改甲";
            store.Save(work);
            Check(new VideoSessionStore(path).LoadInto(work).Restored && work.Active is
                { DraftPrompt: "只改甲", DraftSourceId: "b", SelectedVersionId: "b", LastOutputPath: "b.mp4", Versions.Count: 2 } &&
                work.Find("right")?.DraftPrompt == "乙原稿", "Selecting a source displaced a different choice.");
        });
        // A file without a version array predates the picker. Preserve the one known path.
        WithFile("""{"sessions":[{"id":"old","lastOutputPath":"legacy.mp4"}]}""", path =>
        {
            var work = new VideoSessionWorkspace();
            var store = new VideoSessionStore(path);
            Check(store.LoadInto(work).Restored && work.Active.SelectedVersion?.OutputPath == "legacy.mp4", "Legacy clip rejected.");
            store.Save(work);
            Check(new VideoSessionStore(path).LoadInto(work).Restored && work.Active.Versions.Single().OutputPath == "legacy.mp4",
                "Legacy clip was lost or duplicated.");
        });
        WithFile(TranslationFile, path =>
        {
            var store = new HanhuaSessionStore(path);
            var state = store.Load([]);
            var work = state.Workspace;
            Check(state.HasSavedSessions && work.Active.Id == "left", "Legacy translation history was refused.");
            work.Select("right");
            Check(work.Active.Glossary == "港 = 乙", "Selected the wrong translation.");
            work.Remember(work.Active with { Glossary = "只改乙" });
            store.Save(work, state.Queue);
            var reopened = new HanhuaSessionStore(path).Load([]);
            Check(reopened.Workspace.Active.Id == "right", "Wrong translation reopened.");
            CheckTranslations(reopened, "只改乙");
        });
    }

    public static void Chat()
    {
        foreach (var bad in InvalidIds(ChatFile)) WithFile(bad, path =>
        {
            var bytes = File.ReadAllBytes(path);
            var store = new ConversationSessionStore(path);
            var live = new ConversationSessionWorkspace();
            var fresh = live.EnsureBootstrap();
            fresh.DraftInput = "等待读取时写的新稿";
            var opened = store.LoadInto(live);
            Check(!opened.Restored && opened.Warning != null && opened.CorruptBackupPath == null &&
                live.Active == fresh && live.Sessions.Count == 1, "Presented a partial chat picker or discarded live input.");
            Refuses(() => store.Save(live));
            // The window retries without moving the old file, and merges only after a complete read.
            var retry = new ConversationSessionStore(path);
            var recovered = new ConversationSessionWorkspace();
            Refuses(() => retry.LoadInto(recovered, backupOnError: false));
            Intact(path, bytes);
            Check(fresh.DraftInput == "等待读取时写的新稿", "Rejected exit lost the draft.");
            File.WriteAllText(path, ChatFile);
            Check(retry.LoadInto(recovered, backupOnError: false).Restored, "Corrected chat history could not be retried.");
            recovered.ReplaceAll([fresh, .. recovered.Sessions], fresh.Id);
            retry.Save(recovered);
            var final = new ConversationSessionWorkspace();
            Check(new ConversationSessionStore(path).LoadInto(final).Restored && final.Sessions.Count == 3 &&
                final.Active.Id == fresh.Id && final.Active.DraftInput == "等待读取时写的新稿", "Retry lost the new chat.");
            CheckChats(final, "乙原稿");
        });
        WithFile(ChatFile, path =>
        {
            var bytes = File.ReadAllBytes(path);
            var work = new ConversationSessionWorkspace();
            work.ReplaceAll([new() { Id = "right" }, new() { Id = " right " }], "right");
            Refuses(() => new ConversationSessionStore(path).Save(work));
            Intact(path, bytes);
        });

        foreach (var (history, transcript) in new[] { (true, false), (false, true), (true, true) })
        foreach (var (draft, retry) in new[] { (true, false), (false, true), (true, true) })
            CheckAmbiguousEdits(history, transcript, draft, retry);
        CheckLegacyQuestionOwners();
        CheckIndependentEditsAndBackup();
    }

    // Turn IDs are local to a chat. All attachments deliberately have the same
    // name, including the new materials in the unsent edit and the failed retry.
    private static string QuestionFile(bool draft, bool retry)
    {
        static JsonNode Encode<T>(T value) => System.Text.Json.JsonSerializer.SerializeToNode(value)!;
        static ChatTurnInput Input(string text) => new(text,
            [new ChatAttachment("同名.txt", "同名.txt", ChatAttachmentKind.Text, text + "的附件正文")]);
        var file = JsonNode.Parse(ChatFile)!;
        foreach (var row in file["sessions"]!.AsArray().OfType<JsonObject>())
        {
            var left = row["id"]!.GetValue<string>() == "left";
            var who = left ? "甲" : "乙";
            var sent = Input(who + "原问");
            var content = sent.Build(out var sources);
            row["history"] = new JsonArray(
                Encode(new { role = "user", content, sources, turnId = "t" }),
                Encode(new { role = "assistant", content = who + "原答", turnId = "t" }));
            row["transcript"] = new JsonArray(
                Encode(new { label = "你", text = sent.Visible, turnId = "t" }),
                Encode(new { label = "AI", text = who + "原答", turnId = "t" }));
            if (!left || draft)
                row["questionDraft"] = Encode(ChatQuestionDraft.Capture("t", sent, Input(who + "未发修改")));
            if (!left || retry)
                row["retryEdit"] = Encode(ChatEditRetry.Create("t", Input(who + "失败重试")));
        }
        return file.ToJsonString();
    }

    private static void CheckQuestions(ConversationSession chat, string who, bool draft, bool retry,
        bool extraHistory = false, bool extraTranscript = false)
    {
        static bool Matches(ChatTurnInput? input, string text) =>
            input is { Files: [{ FileName: "同名.txt", IsReadable: true } file] }
            && input.Prompt == text && file.TextContent == text + "的附件正文";
        var sent = chat.History;
        var seen = chat.Transcript;
        Check(sent.Count == (extraHistory ? 3 : 2) && seen.Count == (extraTranscript ? 3 : 2)
            && sent[0] is { Role: "user", TurnId: "t" } && sent[1] is { Role: "assistant", TurnId: "t" }
            && seen[0] is { Label: "你", TurnId: "t" } && seen[1] is { Label: "AI", TurnId: "t" }
            && sent[1].Content == who + "原答" && seen[1].Text == who + "原答"
            && (!extraHistory || sent[2] is { Role: "user", Content: "甲另问", TurnId: "t" })
            && (!extraTranscript || seen[2] is { Label: "你", Text: "甲另问", TurnId: "t" }),
            "Lost or reassigned an original question or answer in " + chat.Id);
        var original = ChatTurnInput.Restore(seen[0].Text, sent[0]);
        Check(Matches(original, who + "原问") && seen[0].Text == original.Visible,
            "Changed the visible question or its original attachment in " + chat.Id);
        Check(draft ? chat.QuestionDraft is { TurnId: "t" } q && Matches(q.Restore(original), who + "未发修改")
                    : chat.QuestionDraft is null, "Wrong question draft or replacement in " + chat.Id);
        Check(retry ? chat.RetryEdit is { TurnId: "t" } r && Matches(r.Restore(), who + "失败重试")
                    : chat.RetryEdit is null, "Wrong retry text or attachment in " + chat.Id);
        if (extraHistory || extraTranscript)
            Check(ConversationEdit.GetInput(chat, "t", seen[0].Text, 0) is null
                && !ConversationEdit.TryPrepareRegenerate(sent, seen, seen[0].Text, 0, "重写", out _, out _, "t"),
                "Ambiguous materials could be reused for regeneration.");
    }

    private static void CheckAmbiguousEdits(bool history, bool transcript, bool draft, bool retry)
    {
        WithFile(QuestionFile(draft, retry), path =>
        {
            var clean = File.ReadAllBytes(path);
            var work = new ConversationSessionWorkspace();
            var store = new ConversationSessionStore(path);
            var normal = store.LoadInto(work);
            Check(normal.Restored && normal.PreservedEditsPath is null && normal.Warning is null
                && work.Active.Id == "left", "A question, its answer and another chat may share the same ID.");
            CheckQuestions(work.Active, "甲", draft, retry);
            CheckQuestions(work.Find("right")!, "乙", true, true);

            // A live ambiguous edit must not overwrite the known-good file.
            if (history) work.Active.History.Add(new("user", "甲另问") { TurnId = "t" });
            if (transcript) work.Active.Transcript.Add(new("你", "甲另问") { TurnId = "t" });
            Refuses(() => store.Save(work));
            Intact(path, clean);
            CheckQuestions(work.Active, "甲", draft, retry, history, transcript);

            // Install the same fault on disk without using the writer under test.
            var file = JsonNode.Parse(clean)!;
            var row = file["sessions"]![0]!;
            if (history) row["history"]!.AsArray().Add(
                new JsonObject { ["role"] = "user", ["content"] = "甲另问", ["turnId"] = "t" });
            if (transcript) row["transcript"]!.AsArray().Add(
                new JsonObject { ["label"] = "你", ["text"] = "甲另问", ["turnId"] = "t" });
            File.WriteAllText(path, "\r\n " + file.ToJsonString() + "\r\n");
            var bytes = File.ReadAllBytes(path);
            store = new ConversationSessionStore(path);
            work = new ConversationSessionWorkspace();
            var opened = store.LoadInto(work);
            var backup = opened.PreservedEditsPath;
            var folder = Path.GetDirectoryName(path)!;
            Check(opened.Restored && opened.SessionCount == 2 && work.Active.Id == "left" && !store.HasIdentityConflict
                && opened.CorruptBackupPath is null && !string.IsNullOrWhiteSpace(backup)
                && Path.GetDirectoryName(Path.GetFullPath(backup)) == folder
                && !string.Equals(Path.GetFullPath(backup), path, StringComparison.OrdinalIgnoreCase)
                && File.ReadAllBytes(path).SequenceEqual(bytes) && File.ReadAllBytes(backup).SequenceEqual(bytes)
                && Directory.GetFiles(folder, "*.corrupt*").Length == 0, "Did not preserve the entire readable original.");
            CheckQuestions(work.Active, "甲", false, false, history, transcript);
            CheckQuestions(work.Find("right")!, "乙", true, true);
            CheckChats(work, "乙原稿");

            Check(work.TryActivate("right", _ => { }, out _), "Could not switch to the unaffected chat.");
            work.Active.DraftInput = "只改乙";
            store.Save(work);
            var reopened = new ConversationSessionWorkspace();
            var result = new ConversationSessionStore(path).LoadInto(reopened);
            Check(result.Restored && result.SessionCount == 2 && reopened.Active.Id == "right" && result.Warning is null
                && result.PreservedEditsPath is null && result.CorruptBackupPath is null
                && File.ReadAllBytes(backup!).SequenceEqual(bytes) && Directory.GetFiles(folder).Length == 2,
                "Repeated recovery, lost the backup, or lost the active chat after saving.");
            CheckChats(reopened, "只改乙");
            CheckQuestions(reopened.Find("left")!, "甲", false, false, history, transcript);
            CheckQuestions(reopened.Active, "乙", true, true);
        });
    }

    private static void CheckIndependentEditsAndBackup()
    {
        // Same chat, different owners. Only the edit for the duplicate input is unsafe.
        foreach (var repeated in new[] { "t", "other" })
        {
            var json = JsonNode.Parse(QuestionFile(true, true))!;
            var row = json["sessions"]![0]!;
            row["retryEdit"]!["turnId"] = "other";
            foreach (var id in new[] { "other", repeated })
            {
                row["history"]!.AsArray().Add(new JsonObject
                    { ["role"] = "user", ["content"] = "另一问", ["turnId"] = id });
                row["transcript"]!.AsArray().Add(new JsonObject
                    { ["label"] = "你", ["text"] = "另一问", ["turnId"] = id });
            }
            WithFile(json.ToJsonString(), path =>
            {
                File.WriteAllText(path, json.ToJsonString(), new System.Text.UTF8Encoding(true));
                var original = File.ReadAllBytes(path);
                var store = new ConversationSessionStore(path);
                var work = new ConversationSessionWorkspace();
                var restored = store.LoadInto(work, backupOnError: false);
                var backup = restored.PreservedEditsPath!;
                Check(restored.Restored && backup is not null && File.ReadAllBytes(backup).SequenceEqual(original),
                    "Recovery must keep the byte order mark and original attachment snapshots.");
                var next = store.LoadInto(work);
                Check(next.PreservedEditsPath == backup && Directory.GetFiles(Path.GetDirectoryName(path)!).Length == 2,
                    "Reading an unchanged original created another backup.");
                Check(repeated == "t"
                    ? work.Active.QuestionDraft is null && work.Active.RetryEdit is { TurnId: "other" } onlyRetry
                        && onlyRetry.Restore().Prompt == "甲失败重试"
                    : work.Active.RetryEdit is null && work.Active.QuestionDraft is { TurnId: "t", Prompt: "甲未发修改" },
                    "An ambiguous edit displaced the other edit in the same session.");
                var altered = original.ToArray();
                altered[^1] ^= 1;
                File.WriteAllBytes(backup!, altered);
                foreach (var tryBackup in new[] { true, false })
                {
                    var blocked = new ConversationSessionStore(path);
                    if (tryBackup)
                    {
                        var failed = blocked.LoadInto(new ConversationSessionWorkspace());
                        Check(!failed.Restored && failed.PreservedEditsPath is null && failed.CorruptBackupPath is null,
                            "A backup with the expected name and length but wrong content was trusted.");
                    }
                    else Refuses(() => blocked.LoadInto(new ConversationSessionWorkspace(), backupOnError: false));
                    Check(blocked.HasIdentityConflict, "A failed backup did not protect subsequent saves.");
                    Refuses(() => blocked.Save(work));
                    Check(File.ReadAllBytes(path).SequenceEqual(original)
                        && File.ReadAllBytes(backup!).SequenceEqual(altered)
                        && Directory.GetFiles(Path.GetDirectoryName(path)!).Length == 2,
                        "A failed backup must leave the original and the previous copy intact.");
                }
            });
        }
    }

    private static void CheckLegacyQuestionOwners()
    {
        var file = JsonNode.Parse(QuestionFile(true, true))!;
        var row = file["sessions"]![0]!;
        foreach (var key in new[] { "history", "transcript" })
            foreach (var turn in row[key]!.AsArray()) turn!.AsObject().Remove("turnId");
        WithFile(file.ToJsonString(), path =>
        {
            var bytes = File.ReadAllBytes(path);
            var work = new ConversationSessionWorkspace();
            var result = new ConversationSessionStore(path).LoadInto(work);
            var id = work.Active.History[0].TurnId;
            Check(result.Restored && result.PreservedEditsPath is null && result.Warning is null
                && !string.IsNullOrWhiteSpace(id) && work.Active.History.All(m => m.TurnId == id)
                && work.Active.Transcript.All(t => t.TurnId == id)
                && work.Active.QuestionDraft is null && work.Active.RetryEdit is null,
                "An unnumbered legacy pair was treated as a duplicate or adopted an orphaned draft.");
            CheckQuestions(work.Find("right")!, "乙", true, true);
            Intact(path, bytes);
        });
    }

    private static void CheckChats(ConversationSessionWorkspace work, string right)
    {
        Check(work.Find("left") is { DraftInput: "甲原稿", Project: "小组A", DraftAttachmentPaths: ["A/同名素材.txt"] } &&
            work.Find("right") is { Project: "小组B", DraftAttachmentPaths: ["B/同名素材.txt"], DraftReference.SessionId: "left" } b &&
            b.DraftInput == right, "A chat edit, attachment, project or link changed owner.");
    }

    public static void Video()
    {
        foreach (var bad in InvalidIds(VideoFile)) CheckRejectedVideo(bad);
        WithFile(VideoFile, path =>
        {
            var store = new VideoSessionStore(path);
            var work = new VideoSessionWorkspace();
            var bytes = File.ReadAllBytes(path);
            work.ReplaceAll([new() { Id = "right" }, new() { Id = "right" }], "right");
            Refuses(() => store.Save(work));
            Intact(path, bytes);
        });
        var padded = JsonNode.Parse(VideoFile)!;
        padded["sessions"]![1]!["id"] = " right ";
        padded["activeId"] = " right ";
        WithFile(padded.ToJsonString(), path =>
        {
            var store = new VideoSessionStore(path);
            var work = new VideoSessionWorkspace();
            Check(store.LoadInto(work).Restored && work.Active.Id == " right ", "A unique old ID must not be renamed.");
            store.Save(work);
            Check(new VideoSessionStore(path).LoadInto(work).Restored &&
                work.Active is { Id: " right ", DraftPrompt: "乙原稿" }, "A padded ID was redirected on save.");
        });
    }

    public static void Versions()
    {
        foreach (var bad in InvalidIds(VideoFile, versions: true)) CheckRejectedVideo(bad);
        var missing = JsonNode.Parse(VideoFile)!;
        missing["sessions"]![0]!["versions"]![0]!["outputPath"] = " ";
        CheckRejectedVideo(missing.ToJsonString());
        var conflict = JsonNode.Parse(VideoFile)!;
        conflict["sessions"]![0]!["selectedVersionId"] = "a";
        CheckRejectedVideo(conflict.ToJsonString());
        var renamed = JsonNode.Parse(VideoFile)!;
        renamed["sessions"]![0]!["versions"]![1]!["id"] = "another";
        CheckRejectedVideo(renamed.ToJsonString());
        // An inactive session must be checked before another session's save.
        var inactive = JsonNode.Parse(InvalidIds(VideoFile, versions: true).First())!;
        inactive["activeId"] = "right";
        CheckRejectedVideo(inactive.ToJsonString());
        CheckRejectedVideo("""
            {"sessions":[{"id":"old","lastOutputPath":"unlisted.mp4",
              "versions":[{"id":"legacy-old","outputPath":"first.mp4"}]}]}
            """);
        WithFile(VideoFile, path =>
        {
            var work = new VideoSessionWorkspace();
            var store = new VideoSessionStore(path);
            var bytes = File.ReadAllBytes(path);
            Check(store.LoadInto(work).Restored, "Could not prepare a conflicting output selection.");
            work.Active.LastOutputPath = "a.mp4";
            Refuses(() => store.Save(work));
            Intact(path, bytes);
        });
    }

    private static void CheckRejectedVideo(string bad) => WithFile(bad, path =>
    {
        var bytes = File.ReadAllBytes(path);
        var store = new VideoSessionStore(path);
        var work = new VideoSessionWorkspace();
        var result = store.LoadInto(work);
        Check(!result.Restored && result.Warning != null && result.CorruptBackupPath == null && store.HistoryReadPending &&
            work.Sessions.Count == 1 && work.Active.Versions.Count == 0 && work.Active.LastOutputPath == null,
            "Presented partial video history or selected the wrong file.");
        store.Save(work); // merely leaving a blank fallback must not replace history
        Intact(path, bytes);
        var fresh = work.Active;
        fresh.DraftPrompt = "临时独立稿";
        Refuses(() => store.Save(work));
        Refuses(() => work.CreateTransferredDraft(s => s.DraftPrompt = "不得残留", () => store.Save(work), null));
        Check(work.Active == fresh && work.Sessions.Count == 1 && store.HistoryReadPending, "A rejected transfer leaked a draft.");
        Intact(path, bytes);
        File.WriteAllText(path, VideoFile);
        store.Save(work);
        store.Save(work);
        var opened = new VideoSessionWorkspace();
        Check(!store.HistoryReadPending && new VideoSessionStore(path).LoadInto(opened).Restored &&
            opened.Sessions.Count == 3 && opened.Active.Id == fresh.Id && opened.Active.DraftPrompt == "临时独立稿",
            "Retry did not keep exactly one independent new video draft.");
        CheckVideos(opened, "乙原稿");
    });

    private static void CheckVideos(VideoSessionWorkspace work, string right)
    {
        Check(work.Find("left") is { DraftPrompt: "甲手写稿", ExtraSound: "甲的声音", FirstFramePath: "A/首图.png",
            JobOverrides: { Seed: 797, Steps: 9 }, DraftSourceId: "a", LastOutputPath: "b.mp4",
            SelectedVersion: { Id: "b", OutputPath: "b.mp4", OutputSha256: "bb", Edit.ParentId: "a" },
            Versions: [{ Id: "a", OutputPath: "a.mp4", OutputSha256: "aa" }, { Id: "b" }] },
            "Changed the selected file, its parent, or another version of the first video.");
        Check(work.Find("right") is { FirstFramePath: "B/首图.png", ReferenceImagePaths: ["B/一.png", "B/二.png"],
            JobOverrides: { Seed: 798, Steps: 10 }, SelectedVersion: { Id: "a", OutputPath: "other.mp4" } } b &&
            b.DraftPrompt == right, "Video media, settings or another session's same-named take changed owner.");
    }

    public static void Translation()
    {
        var queueAlias = JsonNode.Parse(TranslationFile)!;
        var queue = queueAlias["queue"]!.AsArray();
        queue.Add(queue[0]!.DeepClone());
        queue[1]!["glossary"] = "不能覆盖另一份排队内容";
        var unknownOwner = JsonNode.Parse(TranslationFile)!;
        unknownOwner["queue"]![0]!["sessionId"] = "absent";
        foreach (var bad in InvalidIds(TranslationFile).Append(queueAlias.ToJsonString()).Append(unknownOwner.ToJsonString()))
            CheckRejectedTranslation(bad);
        WithFile(TranslationFile, path =>
        {
            var bytes = File.ReadAllBytes(path);
            var work = HanhuaSessionWorkspace.FromJobs([]);
            work.ReplaceAll([work.Active, work.Active with { Id = " " }], work.Active.Id);
            Refuses(() => new HanhuaSessionStore(path).Save(work, []));
            Intact(path, bytes);
        });

        // A queued receipt must not be used to invent submission details from an unreadable editor.
        WithFile(InvalidIds(TranslationFile).First(), path =>
        {
            var queued = new HanhuaJob("left", HanhuaKind.Image, HanhuaEngine.LocalQwen, HanhuaPhase.Translate,
                HanhuaJobStatus.Queued, "A/同名文件.png", null, null, 0, 1, null, null, DateTimeOffset.UnixEpoch, DateTimeOffset.UnixEpoch);
            var fallback = new HanhuaSessionStore(path).Load([queued]);
            Check(!fallback.HasSavedSessions && fallback.Queue.Count == 0 && fallback.UnconfirmedJobs.Count == 0,
                "An unreadable document started or cancelled a job using an unverified queue.");
        });
    }

    private static void CheckRejectedTranslation(string bad) => WithFile(bad, path =>
    {
        var bytes = File.ReadAllBytes(path);
        var store = new HanhuaSessionStore(path);
        var state = store.Load([]);
        var work = state.Workspace;
        Check(!state.HasSavedSessions && state.Queue.Count == 0 && work.Sessions.Count == 1 &&
            store.SaveWindowDraft(work, state.Queue) == null, "Presented partial translation sessions or scheduled an ambiguous queue.");
        Refuses(() => store.Save(work, state.Queue));
        var draft = work.Active with { SourcePath = "C/同名文件.png", Glossary = "只属于新稿" };
        work.Restore(draft);
        Refuses(() => store.SaveWindowDraft(work, state.Queue));
        Intact(path, bytes);
        Check(work.Active == draft, "Failed exit discarded the live glossary.");
        File.WriteAllText(path, TranslationFile);
        var recovered = store.SaveWindowDraft(work, state.Queue) ?? throw new InvalidOperationException("Retry did not merge.");
        store.SaveWindowDraft(recovered.Workspace, recovered.Queue);
        var reopened = new HanhuaSessionStore(path).Load([]);
        Check(reopened.Workspace.Sessions.Count == 3 && reopened.Workspace.Active == draft,
            "Retry lost or duplicated the new translation.");
        CheckTranslations(reopened, "港 = 乙");
    });

    private static void CheckTranslations(HanhuaSessionState state, string right)
    {
        Check(state.Workspace.Sessions.Single(s => s.Id == "left") is
            { JobId: "left", Glossary: "港 = 甲", SourcePath: "A/同名文件.png" } &&
            state.Workspace.Sessions.Single(s => s.Id == "right" && s.IsUnsubmittedDraft && s.SourcePath == "B/同名文件.png")
                .Glossary == right &&
            state.Queue.Single() is { SessionId: "left", Glossary: "港 = 已提交", SourcePath: "A/同名文件.png" },
            "An edit changed another translation draft or its queued submission.");
    }
}
