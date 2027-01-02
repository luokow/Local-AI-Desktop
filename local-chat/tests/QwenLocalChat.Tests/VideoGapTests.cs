using QwenLocalChat.Core;

internal static class VideoGapTests
{
    private static void Check(bool condition, string message) { if (!condition) throw new Exception(message); }
    // Verify editability after the original library, PNG and independent narration files disappear.
    public static void PortableVersions()
    {
        var root = Directory.CreateTempSubdirectory("localai-film-copy-");
        try
        {
            var library = Directory.CreateDirectory(Path.Combine(root.FullName, "original")).FullName;
            var data = Directory.CreateDirectory(Path.Combine(library, "data")).FullName;
            static string Digest(string path) => Convert.ToHexStringLower(
                System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(path)));
            string Asset(string name)
            {
                var path = Path.Combine(library, name);
                File.WriteAllText(path, "isolated-" + name);
                return path;
            }
            var logo = Asset("sign.png");
            var correct = Digest(logo);
            var sound = Asset("source.wav");
            var original = Asset("take.mp4");
            var marked = Asset("sign.mp4");
            var voice = Asset("voice.mp4");
            var work = new VideoSessionWorkspace();
            var row = work.EnsureBootstrap();
            var take = row.RecordOutput(new(row.Id, "ship", new(), VideoMediaInputs.TextOnly),
                "picture", original, Digest(original));
            var sign = new VideoSignEdit(null, logo, correct, 0, 2, true, [
                new(0, new(.2,.3,.2,.1)), new(1,new(.35,.3,.2,.1), new(.4,.2,.1,.5))])
                { SourceVersionId = take.Id };
            var overlay = row.RecordEdit(take, marked, Digest(marked),
                new(take.Id, new() { Sign = sign }, 320, 180, 2, true))!;
            var finish = new VideoFinish(Narration: "出发。", VoiceEngine: VideoFinish.RecordedH3);
            var film = new VideoFilmPlan("film", "", [new("", "", 2, take.Id, take.OutputSha256)],
                finish, 0, H3Recordings: [new("出发。", sound, Digest(sound))]);
            Check(row.SelectVersion(take.Id), "select independent take");
            var spoken = row.RecordEdit(take, voice, Digest(voice), new(take.Id, new(), 320, 180, 2, true, film))
                ?? throw new Exception("could not create the voiced version");
            new VideoSessionStore(Path.Combine(data, "video-sessions.json")).Save(work);
            var folder = Directory.CreateDirectory(Path.Combine(root.FullName, "assets")).FullName;
            var moved = Path.Combine(folder, "renamed.png");
            File.Move(logo, moved);
            var missing = PortableArchive.ForLibrary(library);
            var absent = missing.Assets.Single(a => a.Name == "sign.png");
            Check(absent.State == AssetState.Missing && absent.Sha256 == correct,
                "Missing overlay must keep its verified digest to relink by content");
            File.WriteAllText(logo, "wrong-same-name");
            var changed = PortableArchive.ForLibrary(library);
            Check(changed.Assets.Single(a => a.Name == "sign.png").State == AssetState.Changed,
                "An unrelated PNG replaced the intended mark");
            var ready = changed.Reconnect(folder);
            Check(ready.Assets.Single(a => a.Name == "sign.png").State == AssetState.Reconnected, "renamed PNG");
            var bundle = Path.Combine(root.FullName, "packed.laibackup");
            ready.Write(bundle);
            Directory.Move(library, Path.Combine(root.FullName, "moved-original"));
            File.Move(moved, moved + ".away");
            var restored = PortableArchive.Read(bundle).Restore(root.FullName);
            var reopened = new VideoSessionWorkspace();
            Check(new VideoSessionStore(Path.Combine(restored, "data", "video-sessions.json")).LoadInto(reopened).Restored,
                "could not reopen migrated film");
            var current = reopened.Active;
            var edit = current.Versions.Single(v => v.Id == overlay.Id);
            var label = edit.Edit!.Changes.Sign!;
            Check(label.Valid(2) && label.SourceVersionId == take.Id && label.Keys[1].Occlusion != null
                && label.LogoPath!.StartsWith(restored) && Digest(label.LogoPath) == correct, "cannot edit moved logo");
            var mix = VideoVoiceMix.Prepare(current, edit, current.Versions.Single(v => v.Id == spoken.Id), 2, true);
            var line = mix.H3Recordings!.Single();
            Check(line.Path.StartsWith(restored) && Digest(line.Path) == line.Sha256
                && mix.Scenes[0].ClipId == overlay.Id, "lost choice of voice or picture");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void Run()
    {
        Check(VideoSignBox.FromPixels("32，18，128，36", 320, 180) == new VideoSignBox(.1, .1, .4, .2), "pixel-rect");
        Check(VideoSignBox.FromPixels("319 179 1 1", 320, 180) is { Valid: true }, "last-pixel");
        foreach (var bad in new[] { "0 0 0 1", "31 -1 44 1", "319 0 2 1", "0 0 17 181", "1 2 3", "1 2 3 4 5",
            "1 1.5 3 4", "1 0 2147483647 1", "9999999999999999 1 1 1", "" })
            Check(VideoSignBox.FromPixels(bad, 320, 180) == null, "rejected-invalid-pixels " + bad);
        Check(VideoSignBox.FromPixels("1 2 3 4", 0, 180) == null, "missing geometry");

        var box = new VideoSignBox(.1,.2,.3,.2);
        var occlusion = new VideoSignBox(.2,.2,.1,.1);
        var sign = new VideoSignEdit("码头",null,null,.1,1.9,true,
            [new(.1,box),new(1.8,box with { X=.5 },occlusion)]);
        Check(sign.Valid(2),"manual sign valid");
        Check(!(sign with { Keys=[new(.1,box),new(.1,box)] }).Valid(2),"duplicate key rejected");
        Check(!(sign with { Keys=[new(.1,box with { Width=1 })] }).Valid(2),"out of frame rejected");
        Check(!(sign with { LogoPath=@"C:\\fixture.png", Text=null }).Valid(2),"unverified logo rejected");
        var options = new VideoClipChanges { Sign = sign };
        var restored = System.Text.Json.JsonSerializer.Deserialize<VideoClipChanges>(System.Text.Json.JsonSerializer.Serialize(options));
        Check(restored?.Sign?.Keys is { Length: 2 },"keyframes persist");
        var workspace = new VideoSessionWorkspace();
        var owner = workspace.EnsureBootstrap();
        var job = new VideoQueuedJob(owner.Id,"fixture",new(),VideoMediaInputs.TextOnly);
        var a = owner.RecordOutput(job,"a","picture.mp4",new string('a',64));
        var signChange = new VideoClipChanges { Sign = sign with { SourceVersionId = a.Id } };
        var signed = owner.RecordEdit(a,"signed.mp4",new string('e',64),new(a.Id,signChange,64,64,2,true))!;
        var root = Directory.CreateTempSubdirectory("video-sign-reopen-");
        try
        {
            var store = new VideoSessionStore(Path.Combine(root.FullName,"sessions.json"));
            store.Save(workspace);
            var reopened = new VideoSessionWorkspace();
            Check(store.LoadInto(reopened).Restored,"reopen stored session");
            var current = reopened.Active.SelectedVersion!;
            var savedSign = current.Edit?.Changes.Sign;
            Check(current.Id == signed.Id && savedSign?.SourceVersionId == a.Id && savedSign.Keys.Length == 2 &&
                  reopened.Active.Versions.Any(v => v.Id == savedSign.SourceVersionId),"reopen retains sign keys and original source");
            var revised = savedSign! with { Keys=[savedSign.Keys[0],savedSign.Keys[1] with { Box=box }] };
            Check(revised.Valid(2) && current.Edit!.Changes.Sign!.Keys[1].Box != revised.Keys[1].Box,
                  "revising a reopened key keeps the saved version unchanged");
        }
        finally { root.Delete(recursive:true); }
        var b = owner.RecordOutput(job,"b","voice-source.mp4",new string('b',64));
        var text = "往前走。";
        var finish = new VideoFinish(Narration:text, VoiceEngine:VideoFinish.RecordedH3);
        var film = new VideoFilmPlan("film","",[new("","",2,b.Id,new string('b',64))],finish,0,
            H3Recordings:[new(text,"voice.wav",new string('c',64))]);
        var voiced = owner.RecordEdit(b,"voiced.mp4",new string('d',64),new(b.Id,new(),64,64,2,true,film))!;
        var plan = VideoVoiceMix.Prepare(owner,a,voiced,2,true);
        Check(plan.Scenes[0].ClipId == a.Id && plan.Finish is { SourceGain:1, KeepLevel:true, StrictSourceLevel:true } &&
            plan.H3Recordings?[0].Path == "voice.wav", "picture source and independent voice stay distinct");
        foreach (var bad in new Action[] {
            () => VideoVoiceMix.Prepare(owner,a,voiced,3,true),
            () => VideoVoiceMix.Prepare(owner,a,voiced,2,false),
            () => VideoVoiceMix.Prepare(owner,voiced,a,2,true) })
        {
            try { bad(); throw new Exception("invalid mix accepted"); }
            catch (InvalidDataException) { }
        }
    }
}
