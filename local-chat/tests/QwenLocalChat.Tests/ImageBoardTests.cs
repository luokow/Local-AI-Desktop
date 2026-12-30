using QwenLocalChat.Core;

internal static class ImageBoardTests
{
    private static void Check(bool value, string message) { if (!value) throw new Exception(message); }

    public static void Run()
    {
        var workspace = new ImageWorkspace();
        var a = Add(workspace, "码头", "a");
        var b = Add(workspace, "船舱", "b", series: a.Series);
        var alternate = Add(workspace, "码头雨衣", "c", a.Frame, a.Series);
        workspace.Reorder(a.Series, [a.Frame, b.Frame]);

        // A replacement is reversible and never deletes its original or an unsubmitted draft.
        workspace.Adopt(alternate);
        Check(workspace.Chosen(a.Frame) == alternate && workspace.UndoAdopt(a.Frame) && workspace.Chosen(a.Frame) == a,
            "undo must restore the prior chosen version");
        Check(workspace.Sessions.Contains(a) && workspace.Sessions.Contains(alternate), "undo must retain both versions");

        var exported = workspace.ExportBoard(a.Series, [b.Frame, a.Frame]);
        Check(exported.Select(x => x.VersionId).SequenceEqual([b.Id, a.Id]), "export must use explicit board selection and order");
        try { workspace.ExportBoard(a.Series, [a.Frame, a.Frame]); throw new Exception("duplicate export accepted"); }
        catch (InvalidDataException) { }

        var bytes = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=");
        var meta = new byte[] { 0,0,0,6,116,69,88,116,115,101,99,114,101,116,0,0,0,0 };
        byte[] annotated = [.. bytes[..33],.. meta,.. bytes[33..]];
        var sources = new ImageBoardExportSource[] { new("one.png","<a>",()=>new MemoryStream(annotated)), new("two.png","B",()=>new MemoryStream(bytes)) };
        using var zip = new MemoryStream();
        ImageBoardExporter.WriteVideoMaterialsZip(zip,sources);
        zip.Position = 0;
        using var files = new System.IO.Compression.ZipArchive(zip);
        Check(files.Entries.Select(e=>e.Name).SequenceEqual(["frame-001.png","frame-002.png"]),"invalid video export order");
        using var entry = files.Entries.First().Open();
        using var copied = new MemoryStream();
        entry.CopyTo(copied);
        Check(copied.ToArray().SequenceEqual(bytes),"metadata in exported pixels");
        foreach (bool board in new[] { true, false })
        {
            using var html = new MemoryStream();
            ImageBoardExporter.WriteAlbumHtml(html,sources,"画组",board);
            var page = System.Text.Encoding.UTF8.GetString(html.ToArray());
            Check(page.Contains("&lt;a&gt;") && page.Contains(Convert.ToBase64String(bytes)) && !page.Contains("<a>"),"offline album content");
        }
        try { ImageBoardExporter.CopyPngPixelsOnly(new MemoryStream([.. bytes[..33],.. bytes[^12..]]),Stream.Null); throw new Exception("PNG without pixels exported"); }
        catch (InvalidDataException) { }

        var folder = Directory.CreateTempSubdirectory("board-publish-").FullName;
        try
        {
            CrossSeriesFrame(new ImageSessionStore(folder),bytes);
            var temp = Path.Combine(folder,"export.tmp");
            var target = Path.Combine(folder,"picked.zip");
            var opened = DateTime.UtcNow.AddSeconds(-1);
            File.WriteAllBytes(temp,bytes);
            File.WriteAllBytes(target,[]);
            ImageBoardExporter.PublishAsync(temp,target,opened).GetAwaiter().GetResult();
            Check(File.ReadAllBytes(target).SequenceEqual(bytes),"native picker placeholder stayed empty");
            File.WriteAllText(target,"saved by someone else");
            try { ImageBoardExporter.PublishAsync(temp,target,opened).GetAwaiter().GetResult(); throw new Exception("overwrote output"); }
            catch (IOException) { }
            Check(File.ReadAllText(target)=="saved by someone else","clobbered existing output");
            File.WriteAllBytes(target,[]);
            try { ImageBoardExporter.PublishAsync(temp,target,DateTime.UtcNow.AddDays(1)).GetAwaiter().GetResult(); throw new Exception("overwrote older file"); }
            catch (IOException) { }
        }
        finally { Directory.Delete(folder,true); }
        var pending = workspace.CreateFrom(a,ImageDestination.Next);
        pending.Draft = "未采用的下一幕";
        try { workspace.ExportBoard(a.Series,[pending.Frame]); throw new Exception("draft escaped into exported board"); }
        catch (InvalidDataException) { }
        var branch = workspace.BranchFrom(alternate);
        Check(branch.Series != a.Series && branch.ParentId == alternate.Id && workspace.Sequence(a.Series).Length == 3 && pending.Draft == "未采用的下一幕",
            "branch must be independent and leave original storyboard intact");
        alternate.Continuity = [];
        var unlinked = workspace.CreateFrom(alternate,ImageDestination.Branch,linkComposition:false);
        Check(unlinked.DraftPlan.Canvas==null && unlinked.DraftPlan.Prepare("新画").Input==null,
            "unchecked branch linked the original image when no materials were selected");
        foreach (var action in new[] {ImageDestination.Branch,ImageDestination.Next})
        {
            Check(workspace.CreateFrom(alternate,action,linkComposition:true).DraftPlan.Canvas?.Id==alternate.Id &&
                workspace.CreateFrom(alternate,action,linkComposition:false).DraftPlan.Canvas==null,
                "reference choice was not respected");
        }
        Check(workspace.CreateFrom(alternate,ImageDestination.Borrow,linkComposition:true).DraftPlan.Canvas==null,
            "borrowing a material carried the whole canvas");
    }

    private static void CrossSeriesFrame(ImageSessionStore store,byte[] original)
    {
        // A legacy board can have distinct version ids but reuse a frame id in two series.
        var work = new ImageWorkspace();
        var a = store.Import(work,original,1,1,"同名画面",ImageOrigin.Disk);
        a.Draft = "甲的手改稿";
        var person = new ImageMaterial(Guid.NewGuid().ToString("N"),"人物",MaterialKind.Person,store.KeepAsset(original));
        a.Plan = a.DraftPlan = a.Plan with { Materials = [person] };
        a.Subjects[person.Id] = new(.1,.2,.4,.6);
        var prior = Add(work, "同名画面", "1", a.Frame, a.Series);
        var neighbor = Add(work, "甲的旁稿", "2", series:a.Series);
        work.Adopt(prior);
        work.Adopt(a);
        var blue = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAAD0lEQVR4AQEEAPv/AAAA/wEDAQB8wnTbAAAAAElFTkSuQmCC");
        var b = store.Import(work,blue,1,1,"同名画面",ImageOrigin.Disk);
        b.SeriesId = b.Id;
        b.FrameId = a.Frame;
        b.Draft = "乙的独立稿";
        var variant = Add(work, "同名画面", "3", b.Frame, b.Series);
        var next = Add(work, "同名画面", "c", series: b.Series);
        var legacy = Add(work, "旧图", "d", series: b.Series);
        legacy.Result = new ImageResult(1, 1);
        work.FrameOrder = [a.Frame, neighbor.Frame, next.Frame, legacy.Frame];
        store.Save(work);
        work = store.Load();
        Check(work.Select(b.Id) && work.Active.Id == b.Id, "failed to reopen the second series");
        Check(work.Sequence(b.Series).All(s => s.Series == b.Series) &&
            work.Versions(b.Series,b.Frame).Select(s => s.Id).SequenceEqual([b.Id,variant.Id]) &&
            work.StoryboardImages(work.Sessions.Single(s => s.Id == next.Id)).All(s => s.Frame != b.Frame) &&
            !work.UndoAdopt(b.Frame) &&
            work.PreviousVersion(b.Series,b.Frame) == null && work.Chosen(b.Series,b.Frame) == null,
            "a shared frame leaked the other series into the version, marking or undo list");
        var selected = work.Sequence(b.Series).Where(s => work.CanExportFrame(b.Series, s)).Select(s => s.Frame).ToArray();
        Check(selected.SequenceEqual([next.Frame]) && work.ExportBoard(b.Series, selected).Single().VersionId == next.Id,
            "the default selection must keep the valid frame without a foreign version or a hashless preview");
        try { work.ExportBoard(b.Series, [next.Frame, legacy.Frame]); throw new Exception("unverified frame exported"); }
        catch (InvalidDataException) { }
        try
        {
            work.ExportBoard(b.Series, [next.Frame, b.Frame]);
            throw new Exception("export included a chosen version from a different series");
        }
        catch (InvalidDataException) { }
        var bOrder = new[] { next.Frame, b.Frame, legacy.Frame };
        bool Save() { store.Save(work); return true; }
        var before = System.Text.Json.JsonSerializer.Serialize(work);
        Check(!work.SaveSequence(b.Series,bOrder,work.Active,true,() => false) &&
            !work.SaveSequence(b.Series,bOrder,work.Sessions.Single(s => s.Id == a.Id),true,Save) &&
            System.Text.Json.JsonSerializer.Serialize(work) == before, "a failed or foreign adoption modified either board");
        Check(work.SaveSequence(b.Series,bOrder,work.Active,true,Save) && work.PreviousVersion(b.Series,b.Frame) == null,
            "the first local choice imported a foreign undo");
        Check(work.ExportBoard(b.Series, [next.Frame, b.Frame]).Select(x => x.VersionId).SequenceEqual([next.Id, b.Id]),
            "the selected version in this series must remain exportable");
        var verified = work.Sessions.Single(s => s.Id == legacy.Id);
        verified.Result = new ImageResult(1, 1, new string('d', 64));
        Check(work.CanExportFrame(b.Series, verified)
            && work.ExportBoard(b.Series, [legacy.Frame]).Single().VersionId == legacy.Id, "verified legacy frame stayed blocked");
        var second = work.Sessions.Single(s => s.Id == variant.Id);
        Check(work.SaveSequence(b.Series,bOrder,second,true,Save), "could not choose another version in series B");
        work = store.Load();
        Check(work.Active.Id == variant.Id && work.PreviousVersion(b.Series,b.Frame)?.Id == b.Id &&
            work.StoryboardImages(work.Sessions.Single(s => s.Id == next.Id)).Select(s => s.Id)
                .SequenceEqual([next.Id,variant.Id,legacy.Id]), "storyboard used an unrelated series or order");
        Check(work.SaveSequence(b.Series,bOrder,work.PreviousVersion(b.Series,b.Frame),true,Save),
            "could not restore the previous version in series B");
        work = store.Load();
        Check(work.ActiveId == b.Id && work.Active.Draft == "乙的独立稿" &&
            work.PreviousVersion(b.Series,b.Frame)?.Id == variant.Id &&
            File.ReadAllBytes(store.Output(b.Id)).SequenceEqual(blue) &&
            work.ExportBoard(b.Series,[b.Frame]).Single().VersionId == b.Id, "B's undo did not survive reopening");
        Check(work.Select(a.Id) && work.Active.Draft == "甲的手改稿" && work.Active.DraftPlan.Materials.Single() == person &&
            File.ReadAllBytes(store.Output(a.Id)).SequenceEqual(original) &&
            File.ReadAllBytes(store.AssetPath(person.Sha256)).SequenceEqual(original) &&
            work.Active.Subjects[person.Id] == a.Subjects[person.Id] && work.PreviousVersion(a.Series,a.Frame)?.Id == prior.Id &&
            work.Sequence(a.Series).Select(s => s.Id).SequenceEqual([a.Id,neighbor.Id]) &&
            work.ExportBoard(a.Series,[a.Frame]).Single().VersionId == a.Id, "B disturbed A's selection, undo, order or draft");
        Check(work.UndoAdopt(a.Series,a.Frame) && work.Chosen(a.Series,a.Frame)?.Id == prior.Id &&
            work.Chosen(b.Series,b.Frame)?.Id == b.Id, "A's undo reached B");
        work.CreateFrom(work.Active, ImageDestination.Next, insertAfter:true);
        Check(work.Sequence(b.Series).Select(s => s.Frame).SequenceEqual(bOrder), "inserting in A reordered B");
        work.Sessions.RemoveAll(s => s.Series == a.Series);
        work.Select(b.Id);
        store.Save(work);
        var remaining = store.Load();
        Check(remaining.TargetSeries(b.Frame) == null && remaining.Chosen(b.Frame)?.Id == b.Id &&
            remaining.PreviousVersion(b.Series,b.Frame)?.Id == variant.Id &&
            remaining.Sequence(b.Series).Select(s => s.Frame).SequenceEqual(bOrder), "removing A reverted B's local order or choice");
        var book = new CreativeStudio();
        var linked = book.NewWork("甲");
        book.Keep(linked.Id,StudioKind.Picture,"甲图",
            new(StudioArea.Image,a.Frame,a.Id,a.PictureHash!,a.Title,Picture:a.PictureHash));
        Check(book.Locations(linked.Id,remaining,[]).All(row => row.ImageId == null),
            "a missing picture card exposed the surviving series through its old frame");

        // No surviving request row or recorded choice: a matching frame alone
        // cannot tell which version belonged to a trip or to an export.
        var unlinked = new ImageWorkspace();
        var frame = Guid.NewGuid().ToString("N");
        var x = Add(unlinked,"同名画面","4",frame,a.Series);
        var y = Add(unlinked,"同名画面","5",frame,b.Series);
        Check(unlinked.TargetSeries(frame) == null && unlinked.Chosen(frame) == null &&
            !unlinked.CanExportFrame(a.Series,x) && !unlinked.CanExportFrame(b.Series,y) &&
            unlinked.Choice.Count == 0 && unlinked.PreviousChoice.Count == 0,
            "an ambiguous old frame was assigned to a series without evidence");
        unlinked.Adopt(y);
        Check(unlinked.CanExportFrame(b.Series,y) && !unlinked.CanExportFrame(a.Series,x) &&
            unlinked.TargetSeries(frame) == null, "adoption changed an unrelated trip or series");
        RemovingSharedFrame(store);
    }

    private static void RemovingSharedFrame(ImageSessionStore store)
    {
        foreach (var ordered in new[] { true, false })
        {
            var work = new ImageWorkspace();
            var source = Add(work,"同名画面","a");
            var sibling = Add(work,"同名画面","b",source.Frame,Guid.NewGuid().ToString("N"));
            sibling.Draft = "另一个画组的底稿";
            if (ordered) work.Reorder(source.Series,[source.Frame]);
            var book = new CreativeStudio();
            var linked = book.NewWork("甲的作品");
            book.Keep(linked.Id,StudioKind.Picture,"甲图",
                new(StudioArea.Image,source.Frame,source.Id,source.PictureHash!,source.Title,Picture:source.PictureHash));
            Check(work.TargetSeries(source.Frame) == source.Series, "the original request must still identify its own series");
            var before = System.Text.Json.JsonSerializer.Serialize(work);
            Check(!work.DeleteAndSave(source, () => false) &&
                System.Text.Json.JsonSerializer.Serialize(work) == before, "a failed deletion changed either board");
            Check(work.DeleteAndSave(source, () => { store.Save(work); return true; }), "could not delete a shared frame");
            var reopened = store.Load();
            Check(reopened.TargetSeries(source.Frame) == null &&
                book.Locations(linked.Id,reopened,[]).All(row => row.ImageId == null),
                "a removed picture request was reassigned to an untouched series sharing only its frame");
            Check(reopened.Active.Id == sibling.Id && reopened.Active.Draft == sibling.Draft &&
                reopened.Chosen(sibling.Frame)?.Id == sibling.Id, "the untouched board lost its own version");
        }
        var normal = new ImageWorkspace();
        var original = Add(normal,"原稿","c");
        var next = Add(normal,"同组续画","d",original.Frame,original.Series);
        Check(normal.DeleteAndSave(original, () => { store.Save(normal); return true; }) &&
            store.Load().TargetSeries(original.Frame) == next.Series, "ordinary revisions lost their original frame");
    }

    private static ImageSession Add(ImageWorkspace work, string prompt, string marker, string? frame = null, string? series = null)
    {
        var id = Guid.NewGuid().ToString("N");
        var item = new ImageSession { Id = id, Prompt = prompt, Draft = prompt, State = ImageState.Completed,
            FrameId = frame ?? id, SeriesId = series ?? frame ?? id, Result = new ImageResult(1, 1, new string(marker[0], 64)) };
        work.Sessions.Insert(0, item);
        if (string.IsNullOrEmpty(work.ActiveId)) work.ActiveId = id;
        return item;
    }
}
