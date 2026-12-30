using QwenLocalChat.Core;

internal static class StudioCaptionTests
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new Exception(message);
    }

    public static void Run()
    {
        var root = Directory.CreateTempSubdirectory("studio-caption-");
        try
        {
            var store = new CreativeStudioStore(root.FullName);
            var book = store.Load();
            var origin = new CreativePiece(StudioArea.Video, "ferry", "shot/2", new string('a', 64), "第 2 镜", "读信");
            var output = new CreativePiece(StudioArea.Translation, "draft", "translation", new string('b', 64), "英文字幕", "Read the letter.",
                Cue: new(4, 7, "Read the letter."));
            var version = new CreativePiece(StudioArea.Video, "ferry", "caption/2", new string('c', 64), "字幕版");
            var saved = book.RememberCaptionExport("work-a", origin, output, version, "D:\\captions\\ferry.srt", new string('d', 64),
                new DateTimeOffset(2026, 12, 27, 8, 0, 0, TimeSpan.Zero));
            store.Save(book);
            var reopened = store.Load();
            var loaded = reopened.CaptionExports.Single();
            Check(loaded.Id == saved.Id && loaded.WorkId == "work-a" && loaded.Origin == origin && loaded.Output == output &&
                loaded.Version == version && loaded.SrtPath == "D:\\captions\\ferry.srt" && loaded.SrtSha256 == new string('d', 64) &&
                !loaded.Withdrawn, "caption export did not preserve source, output, version, SRT and work link");
            var work=reopened.NewWork("末班渡船");
            var trip=reopened.Send(origin,StudioArea.Translation,output.Session,work.Id);
            var first=reopened.Return(trip.Id,output);
            var compare=loaded with { WorkId=work.Id };
            Check(reopened.CaptionInUse(compare)==false,"unselected comparison shown as current");
            reopened.Adopt(first.Id,origin);
            Check(reopened.CaptionInUse(compare)==true,"current wording not shown");
            var second=reopened.Return(trip.Id,output with { Version=new string('d',64),Text="Read it." });
            reopened.Adopt(second.Id,origin);
            Check(reopened.CaptionInUse(compare)==false,"earlier export mistaken for current wording");
            reopened.SetCaptionExportWithdrawn(saved.Id, true);
            Check(reopened.CaptionExports.Single().Withdrawn, "withdraw did not preserve export while hiding its association");
            reopened.SetCaptionExportWithdrawn(saved.Id, false);
            Check(!reopened.CaptionExports.Single().Withdrawn, "restore did not restore the exact export association");
            try { reopened.RememberCaptionExport("work-a", origin, output, version, "x.srt", new string('d', 64), DateTimeOffset.UtcNow, saved.Id); throw new Exception("duplicate caption id accepted"); }
            catch (InvalidOperationException) { }
        }
        finally { root.Delete(true); }
    }
}
