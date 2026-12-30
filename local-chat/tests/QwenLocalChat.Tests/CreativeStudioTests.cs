using QwenLocalChat.Core;

internal static class CreativeStudioTests
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new Exception(message);
    }

    private static void TranscriptLocations()
    {
        var old = new ConversationSession { Id="A", Title="同名稿", Transcript=[
            new("SYSTEM","当前会话为空。"), new("AI","同一段"), new("AI","同一段"), new("AI","同一段·旁稿")] };
        var source = CreativePiece.FromPassage(ChatReference.From(old,2,"同一段","raw"));
        var second = source.Passage!.Resolve([old])!;
        Check(TranscriptPresentationPolicy.VisibleIndexOf(old.Transcript,second)==1,
            "a saved row was used as a visible index after the old placeholder was hidden");
        old.Transcript.RemoveAt(2);
        Check(TranscriptPresentationPolicy.VisibleIndexOf(old.Transcript,second)==-1 &&
            source.Passage!.Resolve([old])==null,"a removed excerpt jumped to a neighboring row");

        var hit = new ConversationTurn("AI","同一段") { TurnId="second" };
        var question = new ConversationTurn("你","同一段") { TurnId="second" };
        var first = hit with { TurnId="first" };
        List<ConversationTurn> refreshed = [new("SYSTEM","正在检查本地模型服务"),first,question,hit with { },
            new("你","当前会话为空。")];
        Check(TranscriptPresentationPolicy.VisibleIndexOf(refreshed,hit)==2 &&
            TranscriptPresentationPolicy.VisibleIndexOf(refreshed,question)==1 &&
            TranscriptPresentationPolicy.VisibleIndexOf(refreshed,refreshed[4])==3,
            "a refreshed hit lost its owner, speaker or a visible user quote");
        refreshed[3] = hit with { Text="改后" };
        Check(TranscriptPresentationPolicy.VisibleIndexOf(refreshed,hit)==-1,
            "a stale hit still pointed to edited text");
        Check(TranscriptPresentationPolicy.VisibleIndexOf([hit with { },hit with { }],hit)==-1,
            "a rebuilt result guessed between two indistinguishable IDs");
    }

    private static void ManuscriptChoices(string root)
    {
        var chat = new ConversationSession { Id = "A", Title = "同名稿",
            Transcript = [new("AI","桥边。"){ TurnId = "t1" }, new("AI","红衣。"){ TurnId = "t2" }] };
        var first = ChatReference.From(chat, 0, "桥边。", "raw");
        var last = ChatReference.From(chat, 1, "红衣。", "raw");
        var manuscript = ChatManuscript.Empty.Append(first).Append(last);
        var revision = manuscript.Revise(1, "红衣。", [new ChatTextChange(0,"红","蓝")]);
        var red = CreativePiece.FromManuscript(manuscript)!;
        var blue = CreativePiece.FromManuscript(revision)!;
        var repeated = CreativePiece.FromManuscript(manuscript.Append(first))!;
        var reordered = CreativePiece.FromManuscript(manuscript.Append(first).MoveTo(2, 1))!;
        Check(repeated.Text == "桥边。\r\n\r\n红衣。\r\n\r\n桥边。" && repeated.Passage!.Count == 3 &&
            reordered.Text == "桥边。\r\n\r\n桥边。\r\n\r\n红衣。" && !repeated.Matches(reordered),
            "a repeated paragraph was dropped or reordered in the manuscript source");
        Check(ChatReference.Combine([first,first])!.Count == 1,
            "deduplication of ordinary chat references changed");
        var padded = revision.Revise(1, "蓝衣。", [new ChatTextChange(0, "蓝衣。", "  蓝衣。\n\n尾声。  ")]);
        Check(CreativePiece.FromManuscript(padded)!.Text == "桥边。\r\n\r\n  蓝衣。\n\n尾声。  ",
            "the source trimmed spaces or normalized an embedded blank line");
        var blank = ChatManuscript.Restore(manuscript with
        {
            Parts = [manuscript.Parts[0], manuscript.Parts[1] with { Text = "    " }]
        });
        Check(ChatManuscript.Empty.AsPassage() == null && blank is not null && blank.Text == "桥边。\r\n\r\n    " &&
            blank.AsPassage()?.ValidSnapshot() == false, "blank legacy section lost or offered as a valid transfer");
        var store = new CreativeStudioStore(root);
        var book = store.Load();
        var initial = book.Send(red, StudioArea.Image, "red");
        var oldPicture = book.Return(initial.Id, new(StudioArea.Image, "red", "drawing", "r1", "红图"));
        book.Adopt(oldPicture.Id, red);
        var next = book.Send(blue, StudioArea.Image, "blue");
        Check(next.PriorChoice == null && book.Chosen(next) == null && !red.Matches(blue),
            "editing the second paragraph inherited the red illustration");
        Check(red.Text == "桥边。\r\n\r\n红衣。" && blue.Text == "桥边。\r\n\r\n蓝衣。",
            "the return preview omitted a paragraph of the manuscript");
        var newPicture = book.Return(next.Id, new(StudioArea.Image, "blue", "drawing", "b1", "蓝图"));
        try { book.Adopt(newPicture.Id, red); throw new Exception("wrong manuscript accepted"); }
        catch (InvalidOperationException) { }
        book.Adopt(newPicture.Id, blue);
        var same = CreativePiece.FromPassage(first with { Title = "改名", Additional = [last] });
        var again = book.Send(same, StudioArea.Image, "again");
        Check(again.PriorChoice == oldPicture.Id && book.Chosen(again)?.Id == oldPicture.Id,
            "renaming the chat lost its original selection");
        Check(book.Chosen(initial with { Source = red with { Session = "B" } }) == null,
            "same-titled chat inherited a manuscript choice");
        var video = book.Send(blue, StudioArea.Video, "clip");
        Check(video.PriorChoice == null && video.Source.Text == "桥边。\r\n\r\n蓝衣。",
            "video inherited an image selection or lost the edit");
        store.Save(book);
        book = store.Load();
        Check(book.Chosen(initial)?.Id == oldPicture.Id && book.Chosen(next)?.Id == newPicture.Id,
            "reopening lost one manuscript selection");
        book.Undo(newPicture.Id, blue);
        store.Save(book);
        book = store.Load();
        Check(book.Chosen(initial)?.Id == oldPicture.Id && book.Chosen(next) == null && book.Returns.Count == 2,
            "undo changed the original choice or removed its return");
        var saved = book.Trips.Single(t => t.Id == next.Id).Source.Passage!.Parts();
        Check(saved.Count == 2 && saved[1].Excerpt == "蓝衣。" && saved.All(p => p.Resolve([chat]) != null),
            "edited text replaced the original transcript digest");
        Check(saved.All(p => p.Resolve([]) == null) && book.Trips.Single(t => t.Id == next.Id).Source.Text ==
            "桥边。\r\n\r\n蓝衣。", "missing chat resolved or erased the saved manuscript");
        LegacyManuscriptChoices(Path.Combine(root, "legacy"), first, red, blue);
        chat.Transcript[1] = chat.Transcript[1] with { Text = "原答已改。" };
        Check(saved[0].Resolve([chat]) != null && saved[1].Resolve([chat]) == null,
            "changed original answer was accepted on return");
    }

    private static void ManuscriptSelectionChoices(string root)
    {
        const string reply = "桥边，潮起。\n\n岸边，潮起。风起，潮起。\n\n转身。";
        var chat = new ConversationSession { Id = "A", Title = "同名稿", DraftInput = "甲未发",
            DraftAttachmentPaths = ["甲.txt"], Transcript = [new("AI",reply) { TurnId = "turn" }] };
        var other = new ConversationSession { Id = "B", Title = chat.Title, DraftInput = "乙未发",
            DraftAttachmentPaths = ["乙.txt"] };
        var tide = ChatReference.From(chat, 0, "潮起", "raw");
        var turn = ChatReference.From(chat, 0, "转身", "raw");
        var bridge = new StudioRange(0, 4, 6);
        var shore = new StudioRange(1, 4, 6);
        ChatManuscript Draft(StudioRange? range) => ChatManuscript.Empty.Append(tide, range).Append(turn);
        CreativePiece Piece(ChatManuscript draft) => CreativePiece.FromManuscript(draft)!;
        var first = Piece(Draft(bridge));
        var second = Piece(Draft(shore));
        var unknown = Piece(Draft(null));
        Check((first with { Locator="{" }).FirstPassageRange() == null &&
            (first with { Locator="""{"Parts":[{"Block":1,"Start":1,"End":3}]}""" }).FirstPassageRange() == null &&
            (first with { Locator="{" }).Text == first.Text,
            "An invalid optional range should not block the saved manuscript or select another paragraph.");
        Check(first.Text == "潮起\r\n\r\n转身" && first.Text == second.Text && !first.SamePlace(second)
            && first.Matches(Piece(Draft(bridge))) && !first.Matches(unknown) && unknown.Locator == null &&
            unknown.Matches(CreativePiece.FromPassage(Draft(null).AsPassage()!)),
            "different manuscript occurrences collided, the same one changed identity, or an old one was guessed");
        Check(Piece(ChatManuscript.Empty.Append(tide, bridge)).Matches(CreativePiece.FromPassage(tide, bridge)) &&
            !first.Matches(Piece(Draft(bridge).Revise(1, "转身", [new ChatTextChange(0, "转", "侧")]))),
            "single selected excerpt or an edited later section lost its identity");

        // A legacy opening has no position. Distinguish both later occurrences even
        // when their visible text and original message digests are identical.
        var mixed = ChatManuscript.Empty.Append(turn).Append(tide, bridge).Append(tide, shore);
        var changedMiddle = ChatManuscript.Empty.Append(turn).Append(tide, shore).Append(tide, shore);
        Check(Piece(mixed).FirstPassageRange() == null && !Piece(mixed).Matches(Piece(changedMiddle)) &&
            !Piece(mixed).Matches(Piece(mixed.MoveTo(1, 2))) &&
            !Piece(mixed).Matches(Piece(mixed.Remove(2).Append(tide, new StudioRange(1, 10, 12)))) &&
            Piece(mixed).Matches(Piece(mixed.MoveTo(1, 2).Undo())) &&
            Piece(mixed).Text == "转身\r\n\r\n潮起\r\n\r\n潮起",
            "a middle or final selection was ignored, reordered, or assigned to the first paragraph");
        chat.Manuscript = mixed.Remove(1);
        var workspace = new ConversationSessionWorkspace();
        workspace.ReplaceAll([chat, other], chat.Id);
        var sessions = new ConversationSessionStore(Path.Combine(root, "sessions.json"));
        sessions.Save(workspace);
        var reopened = new ConversationSessionWorkspace();
        Check(sessions.LoadInto(reopened).Restored && reopened.Active.Id == "A" &&
            Piece(reopened.Active.Manuscript!.Undo()).Matches(Piece(mixed)) &&
            reopened.Active.Transcript.Single().Text == reply && reopened.Active.DraftInput == "甲未发" &&
            reopened.Active.DraftAttachmentPaths.Single() == "甲.txt" && reopened.Find("B")?.DraftInput == "乙未发" &&
            reopened.Find("B")?.DraftAttachmentPaths.Single() == "乙.txt",
            "reopening and restoring a removed section lost its selection or changed another draft");

        foreach (var destination in new[] { StudioArea.Image, StudioArea.Video })
        {
            var store = new CreativeStudioStore(Path.Combine(root, destination.ToString()));
            var book = store.Load();
            CreativeReturn Select(CreativePiece source, string target)
            {
                var trip = book.Send(source, destination, target);
                Check(trip.PriorChoice == null && book.Chosen(trip) == null, "another occurrence was already selected");
                var result = book.Return(trip.Id, new(destination, target, "output", target, target));
                book.Adopt(result.Id, source);
                return result;
            }
            var legacy = Select(unknown, "unlocated");
            var a = Select(first, "bridge");
            var b = Select(second, "shore");
            store.Save(book);
            book = store.Load();
            Check(book.Send(Piece(Draft(bridge)), destination, "again").PriorChoice == a.Id &&
                book.Trips.Single(t => t.Id == b.TripId).Source.FirstPassageRange() == shore,
                "reopening lost a saved selection or tied it to the random manuscript part ID");
            try { book.Undo(b.Id, first); throw new Exception("undo accepted a different manuscript occurrence"); }
            catch (InvalidOperationException) { }
            book.Undo(b.Id, second);
            store.Save(book);
            book = store.Load();
            string? Chosen(CreativeReturn r) => book.Chosen(book.Trips.Single(t => t.Id == r.TripId))?.Id;
            Check(Chosen(legacy) == legacy.Id && Chosen(a) == a.Id && Chosen(b) == null && book.Returns.Count == 3,
                "undo changed another occurrence, dropped an old selection, or removed a saved return");
        }
    }

    private static void LegacyManuscriptChoices(string root, ChatReference first, CreativePiece red, CreativePiece blue)
    {
        // Frozen with the earlier Core assembly from the same two original chat messages.
        const string item = "passage/t1/AI/4f588a10d63f27f4e208c4259443bceb25aaf894b09dc8895d619a5002aea115";
        const string version = "509f9547eefa4bd4550f31a6bc14c83af9e6a7a74ea6caf528fd4316dfc94332";
        const string key = "17a0e88edd6014ce81cd1c1d8151e81b9044e0490fb75e03179a12e2bfcb1425";
        var single = CreativePiece.FromPassage(first);
        var unavailable = CreativePiece.FromPassage(first with { Digest = null! });
        Check(unavailable.Text == "桥边。" && unavailable.Version == CreativePiece.Digest("") &&
            unavailable.Passage!.Resolve([]) == null, "a legacy excerpt without a digest must remain readable");
        Check(single.Text == "桥边。" && single.Item == item &&
            single.Version == "cf5714f8ccbcd615f37af61fc0e87deec0bb29eb8783758f063892085ca524df",
            "single passage changed identity");
        var store = new CreativeStudioStore(root);
        var old = new CreativeStudio();
        CreativeReturn Preview(CreativePiece piece, string target, string? prior)
        {
            var source = new CreativePiece(StudioArea.Chat, "A", item, version, "同名稿", "桥边。", Passage: piece.Passage);
            var trip = old.Send(source, StudioArea.Image, target);
            old.Trips[0] = trip with { PriorChoice = prior };
            return old.Return(trip.Id, new(StudioArea.Image, target, "drawing", target, target));
        }
        var r = Preview(red, "red", null);
        var b = Preview(blue, "blue", r.Id);
        var preview = Preview(red, "preview", b.Id);
        MixedPassageChoices(Path.Combine(root, "mixed"), key, red,
            old.Trips.Single(t => t.Id == r.TripId).Source, old.Trips.Single(t => t.Id == b.TripId).Source,
            StudioArea.Image);
        old.History[key] = [r.Id];
        old.Choices[key] = b.Id;
        store.Save(old);
        var book = store.Load();
        var pending = book.Trips.Single(t => t.Id == preview.TripId);
        Check(pending.PriorChoice == r.Id && book.Chosen(pending)?.Id == r.Id &&
            book.Chosen(book.Trips.Single(t => t.Id == b.TripId))?.Id == b.Id,
            "old selection stack mixed manuscripts or adopted a preview");
        Check(pending.Source.Text == "桥边。\r\n\r\n红衣。" && pending.Source.Matches(red) &&
            book.Trips.Single(t => t.Id == b.TripId).Source.Matches(blue), "legacy manuscript lost its full source");
        store.Save(book);
        var file = Path.Combine(root, "data", "creative-studio.json");
        var stable = File.ReadAllBytes(file);
        book = store.Load();
        store.Save(book);
        Check(File.ReadAllBytes(file).SequenceEqual(stable), "second open changed already restored choices");
        book.Adopt(preview.Id, red);
        book.Undo(preview.Id, red);
        Check(book.Chosen(pending)?.Id == r.Id && book.Chosen(book.Trips.Single(t => t.Id == b.TripId))?.Id == b.Id,
            "undo failed to preserve independent choices restored from the old file");
    }

    // Two cells in the same answer, both "Open" at local offsets 1..5.
    private static (CreativePiece Left, CreativePiece Right) TableCells()
    {
        var passage = CreativePiece.FromPassage(new ChatReference("A", "日常对话", 0, "t1", "AI", "Open",
            "E044450476A897A4B4490B0BDDBC65C9A61ABE855CE5C8D2D5029312A6BA0A51", "raw"));
        var left = passage with { Item = passage.Item + "/1", Locator = """{"Block":3,"Start":1,"End":5}""" };
        return (left, left with { Locator = """{"Block":5,"Start":1,"End":5}""" });
    }

    private static void PassageChoices(string root)
    {
        var (left, right) = TableCells();
        var store = new CreativeStudioStore(root);
        var book = store.Load();
        var work = book.NewWork("两条同文");
        var first = book.Send(left, StudioArea.Translation, "first", work.Id, language: "简体中文");
        var open = book.Return(first.Id, new(StudioArea.Translation, "first", "translation", "v1", "简体中文", "打开"));
        book.Adopt(open.Id, left);
        var second = book.Send(right, StudioArea.Translation, "second", work.Id, language: "简体中文");
        Check(second.PriorChoice == null && book.Chosen(second) == null, "second cell inherited the first selection");
        Check(!left.SamePlace(right) && !left.Matches(right), "two table cells shared a source");
        var business = book.Return(second.Id, new(StudioArea.Translation, "second", "translation", "v1", "简体中文", "营业中"));
        foreach (var wrong in new[] { left, right with { Version = "edited" } })
        {
            try { book.Adopt(business.Id, wrong); throw new Exception("wrong passage accepted"); }
            catch (InvalidOperationException) { }
        }
        book.Adopt(business.Id, right);
        var revisit = book.Send(left with { Caption = "改名" }, StudioArea.Translation, "again", work.Id, language: "简体中文");
        Check(revisit.PriorChoice == open.Id && book.Chosen(revisit)?.Id == open.Id, "lost original passage on revisit");
        Check(book.Chosen(first with { Language = "英语" }) == null &&
            book.Chosen(first with { WorkId = book.NewWork(work.Name).Id }) == null &&
            book.Chosen(first with { Source = left with { Session = "B" } }) == null &&
            book.Chosen(first with { Source = left with { Version = "edited" } }) == null, "passage leaked across scopes");
        store.Save(book);
        book = store.Load();
        Check(book.Chosen(first)?.Id == open.Id && book.Chosen(second)?.Id == business.Id, "lost a cell after reopen");
        try { book.Undo(business.Id, left); throw new Exception("undo accepted a neighboring cell"); }
        catch (InvalidOperationException) { }
        book.Undo(business.Id, right);
        store.Save(book);
        book = store.Load();
        Check(book.Chosen(first)?.Id == open.Id && book.Chosen(second) == null && book.Returns.Count == 2,
            "undo changed the other cell or removed a return");
    }

    // Frozen from the old two-cell recording, independent of the new slot calculation.
    private const string LegacyWork = "32cc65c643584d82aa4e15b6e4a20e0a";
    private const string LegacyKey = "ce830d3baf73289c6d729c6fa5f092a6673a3c67d19fa4cc878310c9cf73c79c";

    // A file used by both client versions can hold a shared legacy stack and
    // a separate, more precise stack for just one of its sources.
    private static void MixedPassageChoices(string root, string legacyKey, CreativePiece current,
        CreativePiece oldSource, CreativePiece neighbor, StudioArea destination, string? work = null, string language = "")
    {
        foreach (var undone in new[] { false, true })
        {
            var store = new CreativeStudioStore(Path.Combine(root, undone ? "undone" : "selected"));
            var book = new CreativeStudio();
            if (work != null) book.Works.Add(new(work, "同名稿", []));
            CreativeReturn Preview(CreativePiece source, string target)
            {
                var sent = book.Send(source, destination, target, work, language: language);
                return book.Return(sent.Id, new(destination, target, "output", "1", target));
            }
            var older = Preview(oldSource, "older");
            var adjacent = Preview(neighbor, "adjacent");
            var first = Preview(current, "current");
            var second = book.Return(first.TripId, first.Output with { Version = "2" });
            foreach (var pick in new[] { first, second, first }) book.Adopt(pick.Id, current);
            if (undone)
                foreach (var pick in new[] { first, second, first }) book.Undo(pick.Id, current);
            book.History[legacyKey] = [older.Id];
            book.Choices[legacyKey] = adjacent.Id;
            store.Save(book);

            book = store.Load();
            CreativeReturn? Selected(CreativeReturn result) => book.Chosen(book.Trips.Single(t => t.Id == result.TripId));
            Check(Selected(first)?.Id == (undone ? null : first.Id) && Selected(adjacent)?.Id == adjacent.Id,
                "legacy migration replaced a precise selection, resurrected an undo, or skipped its neighbor");
            store.Save(book);
            book = store.Load();
            if (!undone)
                foreach (var expected in new[] { first, second, first })
                {
                    Check(Selected(first)?.Id == expected.Id, "migration changed the order of manual selections");
                    book.Undo(expected.Id, current);
                }
            store.Save(book);
            book = store.Load();
            Check(Selected(first) == null && Selected(adjacent)?.Id == adjacent.Id &&
                book.Returns.Count == 4 && book.Returns.Any(r => r.Id == older.Id),
                "a stale choice resurfaced or an original return was lost after reopen");
        }
    }

    private static void LegacyPassageChoices(string root)
    {
        const string work = LegacyWork;
        const string key = LegacyKey;
        var (left, right) = TableCells();
        MixedPassageChoices(Path.Combine(root, "mixed"), key, left, left, right,
            StudioArea.Translation, work, "简体中文");
        var store = new CreativeStudioStore(root);
        var old = new CreativeStudio();
        old.Works.Add(new(work, "两条同文", []));
        var first = old.Send(left, StudioArea.Translation, "first", work, language: "简体中文");
        var initial = old.Return(first.Id, new(StudioArea.Translation, "first", "translation", "v0", "简体中文", "开启"));
        var open = old.Return(first.Id, initial.Output with { Version = "v1", Text = "打开" });
        old.Choices[key] = open.Id;
        old.History[key] = [initial.Id];
        store.Save(old);
        var path = Path.Combine(root, "data", "creative-studio.json");
        var bytes = File.ReadAllBytes(path);
        var book = store.Load();
        Check(bytes.SequenceEqual(File.ReadAllBytes(path)), "opening an old selection rewrote the source file");
        Check(book.Chosen(first)?.Id == open.Id && book.Chosen(first with { Source = right }) == null,
            "lost or shared an existing single-cell selection");
        book.Undo(open.Id, left);
        Check(book.Chosen(first)?.Id == initial.Id, "lost the old single-cell undo chain");

        var second = old.Send(right, StudioArea.Translation, "second", work, language: "简体中文") with { PriorChoice = open.Id };
        old.Trips[0] = second;
        var business = old.Return(second.Id, new(StudioArea.Translation, "second", "translation", "v1", "简体中文", "营业中"));
        old.Return(second.Id, business.Output with { Version = "v2", Text = "未选稿" });
        old.Choices[key] = business.Id;
        old.History[key].Add(open.Id);
        store.Save(old);
        book = store.Load();
        Check(book.Chosen(first)?.Id == open.Id && book.Chosen(second)?.Id == business.Id,
            "lost the evidenced selections in a shared old slot");
        book.Undo(business.Id, right);
        store.Save(book);
        book = store.Load();
        Check(book.Chosen(second) == null && book.Chosen(first)?.Id == open.Id, "resurrected an undone or unselected return");
        book.Adopt(business.Id, right);
        book.Undo(open.Id, left);
        Check(book.Chosen(first)?.Id == initial.Id && book.Chosen(second)?.Id == business.Id,
            "old history changed the wrong cell after re-selection");

        var unlocated = left with { Locator = null };
        var older = new CreativeStudio();
        older.Works.Add(new(work, "两条同文", []));
        var unknown = older.Send(unlocated, StudioArea.Translation, "unknown", work, language: "简体中文");
        var saved = older.Return(unknown.Id, open.Output with { Session = "unknown" });
        older.Choices[key] = saved.Id;
        var olderStore = new CreativeStudioStore(Path.Combine(root, "unlocated"));
        olderStore.Save(older);
        var loaded = olderStore.Load();
        Check(loaded.Chosen(unknown)?.Id == saved.Id && loaded.Chosen(first) == null && loaded.Chosen(second) == null,
            "an unlocated old choice was guessed to be a cell");
    }

    private static void PendingPassageChoice(string root)
    {
        var (left, right) = TableCells();
        foreach (var scenario in new[] { "ready", "new-selection", "undone", "stale-same", "repeated-prior" })
        {
            var store = new CreativeStudioStore(Path.Combine(root, scenario));
            var old = new CreativeStudio();
            old.Works.Add(new(LegacyWork, "两条同文", []));
            CreativeReturn Preview(CreativePiece source, string target, string text, string? prior)
            {
                var trip = old.Send(source, StudioArea.Translation, target, LegacyWork, language: "简体中文");
                old.Trips[0] = trip with { PriorChoice = prior };
                return old.Return(trip.Id, new(StudioArea.Translation, target, "translation", "v1", "简体中文", text));
            }
            var first = Preview(left, "first", "打开", null);
            var second = Preview(right, "second", "营业中", first.Id);
            var prior = scenario == "stale-same" ? first.Id : second.Id;
            var pending = Preview(left, "A2", "启用", prior);
            var choices = new List<string> { first.Id };
            var keepRight = scenario is not ("undone" or "stale-same");
            if (keepRight) choices.Add(second.Id);
            var keepLeft = first.Id;
            if (scenario is "new-selection" or "stale-same")
            {
                keepLeft = Preview(left, "A3", "开放", prior).Id;
                choices.Add(keepLeft);
            }
            if (scenario == "repeated-prior")
            {
                choices.Add(old.Return(second.TripId, second.Output with { Version = "v2", Text = "开业" }).Id);
                choices.Add(second.Id);
            }
            old.History[LegacyKey] = choices.SkipLast(1).ToList();
            old.Choices[LegacyKey] = choices[^1];
            store.Save(old);
            var book = store.Load();
            var a = book.Trips.Single(t => t.Id == pending.TripId);
            var b = book.Trips.Single(t => t.Id == second.TripId);
            if (scenario == "ready")
            {
                Check(a.PriorChoice == first.Id, "the pending version lost its own cell's preceding choice");
                book.Adopt(pending.Id, left);
                store.Save(book);
                book = store.Load();
                Check(book.Chosen(a)?.Id == pending.Id && book.Chosen(b)?.Id == second.Id, "adoption changed the other cell");
                book.Undo(pending.Id, left);
            }
            else
            {
                try { book.Adopt(pending.Id, left); throw new Exception($"pending version overrode {scenario}"); }
                catch (InvalidOperationException) { }
            }
            store.Save(book);
            book = store.Load();
            Check(book.Chosen(a)?.Id == keepLeft && book.Chosen(b)?.Id == (keepRight ? second.Id : null),
                $"wrong passage choices after {scenario}");
        }
    }

    private static void ReselectTextReturn(string root)
    {
        var store = new CreativeStudioStore(root);
        var book = store.Load();
        var work = book.NewWork("同名稿");
        var other = book.NewWork("同名稿");
        var note = book.WriteNote(work.Id, StudioKind.Line, "台词", "还在等船。").Source;
        var neighbor = book.WriteNote(other.Id, StudioKind.Line, "台词", "还在等船。").Source;
        var draft = new CreativePiece(StudioArea.Translation, "draft", "translation", "v1", "译稿", "手改稿");
        CreativeReturn Reply(CreativeTrip trip, string text) =>
            book.Return(trip.Id, new(trip.Destination, trip.TargetSession,
                trip.Destination == StudioArea.Chat ? $"input/0/{text.Length}" : "translation",
                CreativePiece.Digest(text), "同名稿", text));

        var side = book.Send(neighbor, StudioArea.Chat, "other", other.Id);
        var keep = Reply(side, "乙的独立稿");
        book.Adopt(keep.Id, neighbor);
        foreach (var (source, target, prefix) in new[] { (note, StudioArea.Chat, "chat"),
            (note, StudioArea.Translation, "wording"), (draft, StudioArea.Chat, "discussion") })
        {
            var first = book.Send(source, target, prefix + "-1", work.Id);
            var original = Reply(first, "船来了。");
            var pending = Reply(first, "手改版。");
            book.Adopt(original.Id, source);
            var second = book.Send(source, target, prefix + "-2", work.Id);
            var same = Reply(second, "船来了。");
            book.Adopt(same.Id, source);
            store.Save(book);
            book = store.Load();
            Check(book.Chosen(first)?.Id == same.Id && original.Id != same.Id, "same text lost its second source");
            try { book.Adopt(pending.Id, source); throw new Exception("an unselected draft replaced a newer choice"); }
            catch (InvalidOperationException) { }

            try { book.Adopt(original.Id, neighbor); throw new Exception("reselection accepted another work's source"); }
            catch (InvalidOperationException) { }

            var stale = store.Load();
            book.Adopt(original.Id, source);
            store.Save(book);
            stale.Undo(same.Id, source);
            try { store.Save(stale); throw new Exception("a stale undo replaced the chosen return"); }
            catch (InvalidOperationException) { }
            foreach (var expected in new[] { original, same, original })
            {
                book = store.Load();
                Check(book.Chosen(second) == expected && book.Chosen(side) == keep,
                    "reselection or undo used the wrong return or work");
                book.Undo(expected.Id, source);
                store.Save(book);
            }
            book = store.Load();
            Check(book.Chosen(first) == null && book.Chosen(side)?.Id == keep.Id &&
                book.Returns.Single(r => r.Id == pending.Id).Output == pending.Output, "undo lost a draft or changed another work");
        }
    }

    private static void LinkedSave(string root)
    {
        var store = new CreativeStudioStore(root);
        var path = Path.Combine(root, "data", "creative-studio.json");
        var (left, right) = TableCells();
        var book = store.Load();
        var first = book.Send(left, StudioArea.Translation, "first");
        var writes = 0;
        void Reject()
        {
            writes++;
            throw new IOException("blocked target");
        }
        void CheckFailure()
        {
            try { store.Save(book, Reject); throw new Exception("rejected target accepted"); }
            catch (IOException e) when (e.Message == "blocked target") { }
        }
        CheckFailure();
        Check(!File.Exists(path) && writes == 1, "first rejected draft left a link");
        store.Save(book, () => writes++);
        var baseline = File.ReadAllBytes(path);
        var stale = store.Load();
        var second = book.Send(right, StudioArea.Translation, "second");
        CheckFailure();
        Check(writes == 3 && baseline.SequenceEqual(File.ReadAllBytes(path)) &&
            store.Load().Trips.Single().Id == first.Id, "rejected target disturbed the earlier link");
        using (File.Open(path + ".lock", FileMode.OpenOrCreate, FileAccess.Write, FileShare.None))
        {
            try { store.Save(book, () => writes++); throw new Exception("held work file ignored"); }
            catch (IOException) { }
        }
        Check(writes == 3 && baseline.SequenceEqual(File.ReadAllBytes(path)), "blocked work still wrote the target");
        store.Save(book, () => writes++);
        try { store.Save(stale, () => writes++); throw new Exception("stale work replaced linked draft"); }
        catch (InvalidOperationException) { }
        var saved = store.Load();
        Check(writes == 4 && saved.Trips.Select(t => t.Id).SequenceEqual([second.Id, first.Id]),
            "retry changed the link or invoked its target twice");
        Check(Directory.GetFiles(Path.GetDirectoryName(path)!).Length == 2, "linked save left a staging file");
    }

    // A read-only handle can span both the failed editor save and the attempt to
    // undo the ledger replacement. Never offer that rejected link on reopen.
    private static void BlockedRollback(string root, bool first, bool retryBeforeReading)
    {
        if (!OperatingSystem.IsWindows()) return;
        var store = new CreativeStudioStore(root);
        var path = Path.Combine(root, "data", "creative-studio.json");
        var (left, right) = TableCells();
        var book = store.Load();
        if (!first)
        {
            book.Send(left, StudioArea.Translation, "kept");
            store.Save(book);
        }
        var baseline = first ? null : File.ReadAllBytes(path);
        var stale = store.Load();
        var pending = book.Send(right, StudioArea.Translation, "retry");
        var writes = 0;
        FileStream? held = null;
        try
        {
            try
            {
                store.Save(book, () =>
                {
                    writes++;
                    held = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read);
                    throw new IOException("editor refused");
                });
                throw new Exception("double failure went unnoticed");
            }
            catch (IOException error) when (error.InnerException is AggregateException) { }
            Check(held != null && File.Exists(path), "rollback failure did not reach the file");
            try { store.Load(); throw new Exception("offered a link to an unsaved editor"); }
            catch (IOException) { }
            try { store.Save(book, () => writes++); throw new Exception("saved while restore was blocked"); }
            catch (IOException) { }
        }
        finally { held?.Dispose(); }
        var reopened = new CreativeStudioStore(root);
        if (!retryBeforeReading)
        {
            Check(reopened.Load().Trips.Count == (first ? 0 : 1), "a rejected link survived reopen");
            Check(baseline == null ? !File.Exists(path) : File.ReadAllBytes(path).SequenceEqual(baseline),
                "recovery changed the earlier work");
        }
        reopened.Save(book, () => writes++);
        var restored = reopened.Load();
        Check(writes == 2 && restored.Trips.Count == (first ? 1 : 2) &&
            restored.Trips.First().Id == pending.Id && (first || restored.Trips.Last().TargetSession == "kept"),
            "retry lost an old link or ran more than once");
        try { store.Save(stale); throw new Exception("stale save replaced the retried draft"); }
        catch (InvalidOperationException) { }
        Check(new FileInfo(path + ".lock").Length == 0 && Directory.GetFiles(Path.GetDirectoryName(path)!).Length == 2,
            "recovered save left pending work");
    }

    public static void Run()
    {
        TranscriptLocations();
        var root = Directory.CreateTempSubdirectory("studio-");
        try
        {
            var pictures = new ImageSessionStore(root.FullName);
            var file = Path.Combine(root.FullName, "data", "image-sessions.json");
            Directory.CreateDirectory(Path.GetDirectoryName(file)!);
            string key = Guid.NewGuid().ToString("N");
            File.WriteAllText(file, System.Text.Json.JsonSerializer.Serialize(new {
                activeId = key, sessions = new[] { new { id = key, state = "Completed", prompt = "取帧",
                    settings = new { width = 1279, height = 719 },
                    local = new { origin = "Frame", sha256 = new string('a', 64), length = 87, modifiedTicks = 1234 }
                }}
            }));
            var frames = pictures.Load();
            Check(frames.Active.Result == null && frames.Active.Settings.Width == 1279, "import claimed generation");
            var sent = frames.NewDraft();
            sent.FromWorkspace = true;
            sent.Draft = "";
            pictures.Save(frames);
            frames = pictures.Load();
            var blank = frames.NewDraft();
            Check(blank.Frame != sent.Frame && frames.NewDraft() == blank, "cleared transfer leaked to an unrelated blank");
            var imported = pictures.Import(frames,[1,2,3],1024,768,"第 2 镜",ImageOrigin.Frame);
            var casting = new ImageMaterial(Guid.NewGuid().ToString("N"),"阿青", MaterialKind.Person,new string('a',64));
            imported.Plan = imported.DraftPlan = imported.Plan with { Materials = [casting] };
            imported.Draft = "只换鞋";
            var submitted = frames.Begin(imported.Draft);
            var prepared = submitted.Plan.Prepare(submitted.Prompt);
            Check(prepared.Labels.SequenceEqual(new[]{"原画","阿青"}) && prepared.Prompt.Contains("只换鞋") &&
                frames.Active.Frame == imported.Frame && frames.Active.Plan.Canvas?.Sha256 == imported.PictureHash,
                "submitted without the selected frame, cast or directions");
            var library = new CreativeStudioStore(root.FullName);
            var book = library.Load();
            var ferry = book.NewWork("渡船");
            var other = book.NewWork("渡船");
            var shot = new CreativePiece(StudioArea.Video, "film", "take-A/2", "clip-v1", "第 2 镜", "船靠岸");
            var character = book.Keep(ferry.Id, StudioKind.Person, "小秋", shot);
            var trip = book.Send(shot, StudioArea.Image, "frame", ferry.Id, [character.Id]);
            book.Rename(character.Id, "秋");
            book.Keep(other.Id, StudioKind.Person, "小秋", shot with { Session = "film-copy" });
            library.Save(book);
            book = library.Load();
            trip = book.Trips.Single();
            Check(trip.Picks.Single().Name == "小秋" && book.Uses(character.Id).Single().Id == trip.Id, "frozen cast");
            Check(book.Works.Single(w => w.Id == other.Id).Items.Single().Latest.Name == "小秋", "same-name isolation");
            var result = new CreativePiece(StudioArea.Image, "frame", "revision", "image2", "圈修后", "修正鞋子");
            var choice = book.Return(trip.Id, result);
            Check(book.Chosen(trip) == null, "return is a preview");
            foreach (var wrong in new[] { shot with { Session = "film-copy" }, shot with { Item = "take-A/3" },
                shot with { Version = "clip-v2" }, null })
            {
                try { book.Adopt(choice.Id, wrong); throw new Exception("wrong source accepted"); }
                catch (InvalidOperationException) { }
            }
            book.Adopt(choice.Id, shot with { Caption = "同名" });
            library.Save(book);
            var reopened = library.Load();
            Check(reopened.Chosen(trip)?.Output == result, "shot 2 lost its new frame");
            reopened.Undo(choice.Id, shot);
            Check(reopened.Chosen(trip) == null && reopened.Returns.Count == 1, "undo or version lost");
            library.Save(reopened);
            try { library.Save(book); throw new Exception("stale overwrite"); }
            catch (InvalidOperationException) { }
            Check(library.Load().Chosen(trip) == null, "stale editor undid the undo");
            var b = reopened.Return(trip.Id, result with { Version = "B" });
            var c = reopened.Return(trip.Id, result with { Version = "C" });
            foreach (var version in new[] { choice, b, c, b, b })
                reopened.Adopt(version.Id, shot);
            library.Save(reopened);
            var history = library.Load();
            foreach (var expected in new CreativeReturn?[] { c, b, choice, null })
            {
                history.Undo(history.Chosen(trip)!.Id, shot);
                Check(history.Chosen(trip)?.Id == expected?.Id,
                    $"undo skipped {expected?.Output.Version ?? "original"}");
            }
            ManuscriptChoices(Path.Combine(root.FullName, "manuscript"));
            ManuscriptSelectionChoices(Path.Combine(root.FullName, "manuscript-selections"));
            PassageChoices(Path.Combine(root.FullName, "cells"));
            LegacyPassageChoices(Path.Combine(root.FullName, "old-cells"));
            PendingPassageChoice(Path.Combine(root.FullName, "pending-cells"));
            ReselectTextReturn(Path.Combine(root.FullName, "text-returns"));
            LinkedSave(Path.Combine(root.FullName, "linked"));
            foreach (var first in new[] { true, false })
                foreach (var retry in new[] { true, false })
                    BlockedRollback(Path.Combine(root.FullName, $"blocked-{first}-{retry}"), first, retry);
        }
        finally { root.Delete(true); }
    }
}
