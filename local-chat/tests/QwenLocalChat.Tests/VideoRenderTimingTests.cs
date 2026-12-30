using System.Text.Json;
using QwenLocalChat.Captions;
using QwenLocalChat.Core;

internal static class VideoRenderTimingTests
{
    // The opt-in probe checks the pictures as well as the saved shot clock.
    public static async Task<VideoRenderTiming> ConvertJoinedMovie(string runtime, string folder)
    {
        var studio = new VideoStudio(runtime);
        var sources = new VideoInput[3];
        for (int i = 0; i < sources.Length; i++)
        {
            var path = Path.Combine(folder,$"{i}.mp4");
            sources[i] = new(path,await VideoVersionFiles.DigestAsync(path));
        }
        var info = await studio.ProbeAsync(sources,default);
        sources = sources.Select((s,i) => s with { Seconds=info[i].DurationSeconds }).ToArray();
        var scenes = sources.Select((s,i) => new VideoScene("","",s.Seconds!.Value,$"shot-{i}",s.Sha256)).ToArray();
        var join = new VideoFilmPlan("join","",scenes,new(),0);
        var pathToJoin = Path.Combine(folder,"joined.mp4");
        var first = await studio.RenderAsync(sources,join,pathToJoin,[],[],false,default);
        var saved = join with { Rendered=join.RenderTiming(first,null) };
        var prior = JsonSerializer.Deserialize<VideoFilmPlan>(JsonSerializer.Serialize(saved))!;
        var hash = await VideoVersionFiles.DigestAsync(pathToJoin);
        var pass = new VideoFilmPlan("pass","",[new("","",first.DurationSeconds,"join",hash)],new(FrameRate:60),0);
        VideoCue[] captions = [new("CUT",2,3)];
        var second = await studio.RenderAsync([new(pathToJoin,hash,first.DurationSeconds)],pass,
            Path.Combine(folder,"converted.mp4"),captions,[],false,default,priorMovie:prior);
        return prior.RenderTiming(second,captions,onMovie:true);
    }

    public static void ShotSelection()
    {
        CheckCuePositions();
        CheckFractionalRates();
        CheckRoundedMovieEnd();
        CheckMixedRateConversion();
        CheckEstimatedCuts();
        var owner = VideoSession.Create("24 fps");
        var source = new VideoFilmPlan("join", "", [
            new("first", "first", 1.125, "a"), new("second", "second", 29d/24, "b")
        ], new(FrameRate:30), 0);
        // Index 33 is still the first scene. The next scene starts with frame 34.
        var receipt = new VideoMetadata(640,360,70d/30,false,30,70,[34,70]);
        var film = source with { Rendered = source.RenderTiming(receipt, null) };
        var copy = new VideoClipVersion("movie", "movie.mp4", Edit:new("b", new(),640,360,70d/30,false,film));
        if (!CreativeShotAnchor.TryCreate(owner,copy,2,null,out var anchor,out _) ||
            anchor?.PositionSeconds != 34d/30 || anchor.ShotClipId != "b" || anchor.VersionId != "movie" ||
            film.ShotAt(1.1) != 1 || film.ShotAt(34d/30) != 2 || film.Scenes[0].Seconds != 1.125 ||
            source.Cuts.Single() != 34d/30 || (source with { Finish = new() }).Cuts.Single() != 1.125)
            throw new Exception("Shot selection did not reach the first displayed frame of the second clip.");
        if (VideoClipProcessor.FrameTime(35d/30).Ticks != 11666667 ||
            VideoClipProcessor.FrameTime(1.125).Ticks != 11250000)
            throw new Exception("Rounding to a media tick crossed the decoder's half-tick tolerance.");
        var oldAnchor = anchor with { PositionSeconds=1.125 };
        var secondLine = new VideoCue("Second shot",1.125,2);
        if (oldAnchor.PlaybackPosition(copy) != 34d/30 || oldAnchor.PositionSeconds != 1.125 ||
            CreativeShotAnchor.ItemKey("movie",film,2) != $"movie/2/{1.125:R}" ||
            film.ShotClock().Shows(0,secondLine) || !film.ShotClock().Shows(1,secondLine) ||
            (film with { Rendered=new(30,[33,70]) }).Cuts.Single() != 34d/30)
            throw new Exception("The corrected seek changed an old transfer or exposed a caption on the previous shot.");
        var mixed = new VideoFilmPlan("mixed", "", [
            new("1","1",1,"one"),new("2","2",31d/30,"two"),new("3","3",1,"three")
        ],new(),0);
        var mixedOutput = mixed with { Rendered = mixed.RenderTiming(new(640,360,73d/24,false,24,73,[24,49,73]),null) };
        if (!mixedOutput.Cuts.SequenceEqual(new[]{1d,49d/24}) || mixedOutput.ShotAt(2) != 2 ||
            mixedOutput.ShotAt(49d/24) != 3 ||
            !mixedOutput.RenderTiming(new(640,360,73d/24,true,24,73,[73]),null,true)
                .Boundaries.SequenceEqual(new[]{24,49,73}))
            throw new Exception("A different source rate or a flat audio pass lost the real cuts.");
        foreach (var bad in new[]{"""{"fps":0,"boundaries":[24,49,73]}""",
                     """{"fps":24,"boundaries":[24,24,73]}""",
                     """{"fps":24,"boundaries":[24,40,73]}""",
                     """{"fps":24,"boundaries":[24,null,73]}""",
                     """{"fps":null,"boundaries":null}"""})
        {
            var document = JsonSerializer.SerializeToNode(mixed,JsonSerializerOptions.Web)!.AsObject();
            document["rendered"] = System.Text.Json.Nodes.JsonNode.Parse(bad);
            var old = document.Deserialize<VideoFilmPlan>(JsonSerializerOptions.Web)!;
            if (!old.Cuts.SequenceEqual(mixed.Cuts)) throw new Exception("Damaged optional timing leaked into old cuts.");
        }
    }

    private static void CheckMixedRateConversion()
    {
        foreach (int middleFrames in new[] { 50, 51 })
        {
            var join = new VideoFilmPlan("join", "", [
                new("1","甲",1,"one"),new("2","乙",middleFrames/50d,"two"),new("3","丙",1,"three")
            ],new(),0);
            var original = join with { Rendered=join.RenderTiming(new(640,360,3,false,24,72,[24,48,72]),null) };
            var converted = original.AddPass("sixty","join",new(FrameRate:60),out bool rebuild) with
            {
                Rendered=original.RenderTiming(new(640,360,3,false,60,180,[180]),null,onMovie:true)
            };
            var reopened = JsonSerializer.Deserialize<VideoFilmPlan>(JsonSerializer.Serialize(converted))!;
            var cues = reopened.Cues("第一句。\n第二句。\n最后一句。");
            if (rebuild || !reopened.ShotClock().Seconds.SequenceEqual(new double[]{0,1,2,3}) ||
                reopened.ShotClock().Fps != 60 || reopened.CuesForMovie(cues,3)[^1].End != 3 ||
                cues[^1].End != join.Duration || original.ShotClock().Fps != 24)
                throw new Exception("A later rate change lost the first pass's rounding at the cut or movie end.");
            // Rebuilding a changed caption must not promote a later 60fps pass
            // to the original join. In the 51-frame case that would create 181 frames.
            var captioned = reopened.AddPass("caption","sixty",new(Captions:"甲"),out bool appended);
            var replaced = captioned.AddPass("edited","caption",new(Captions:"乙"),out bool rebuilt);
            if (appended || !rebuilt || replaced.Finish != join.Finish ||
                replaced.Subsequent is not [{ FrameRate:60 },{ Captions:"乙" }] ||
                captioned.Subsequent is not [{ FrameRate:60 },{ Captions:"甲" }] ||
                !replaced.ShotClock().Seconds.SequenceEqual(new double[]{0,1,2,3}))
                throw new Exception("Changing a subtitle moved interpolation ahead of the first join.");
            var damaged = reopened with { Rendered=reopened.Rendered! with { Boundaries=[60,100,180] } };
            if (damaged.ShotClock().Fps != 0)
                throw new Exception("An unrelated cut passed multi-rate validation.");
        }
    }

    private static void CheckEstimatedCuts()
    {
        var movie = new VideoFilmPlan("mix","",[
            new("a","a",1,"a"),new("b","b",1.02,"b"),new("c","c",1,"c")],new(),0);
        VideoCue[] captions = [new("CUT",2,3)];
        foreach (var receipt in new VideoRenderTiming?[] { null, new(24,[24,24,72]), new(24,[24,48,72]) })
        {
            var prior = movie with { Rendered=receipt };
            var expected = receipt?.Boundaries[1] != 48;
            foreach (int rate in new[] { 48, 60 })
            {
                var timing = prior.RenderTiming(new(320,180,3,false,rate,rate*3,[rate*3]),captions,onMovie:true);
                var next = prior.AddPass("mix-"+rate,prior.Id,new(FrameRate:rate),out _) with { Rendered=timing };
                prior = JsonSerializer.Deserialize<VideoFilmPlan>(JsonSerializer.Serialize(next))!;
                if (prior.Rendered?.EstimatedCuts != expected || prior.Rendered.Captions?.Single() != captions[0] ||
                    !expected && prior.Rendered.Boundaries[1] != 2*rate)
                    throw new Exception("Resaving a movie changed the provenance of its cuts or lost the caption.");
            }
        }
    }

    private static void CheckFractionalRates()
    {
        Check(24000,1001,36,15,legacy:true);
        Check(24000,1001,36,15);
        Check(30000,1001,25,18);
        Check(251,10,25,16);

        static void Check(int numerator, int denominator, int cut, int afterPointSix, bool legacy = false)
        {
            // The worker divides by a Fraction before converting the stamp to double.
            double Stamp(int frame) => frame * denominator / (double)numerator;
            double at = Stamp(cut), duration = Stamp(2*cut);
            const string text = "甲甲甲。\n乙乙乙。";
            var plan = new VideoFilmPlan("join","",[
                new("甲","甲",at,"a"),new("乙","乙",at,"b")
            ],new(Captions:text),0);
            var fields = JsonSerializer.SerializeToNode(new {
                width=640, height=360, durationSeconds=duration, hasAudio=false, fps=(double)numerator/denominator,
                frames=2*cut, boundaries=new[]{cut,2*cut}
            })!.AsObject();
            if (!legacy) fields["fpsDenominator"] = denominator;
            var receipt = fields.Deserialize<VideoMetadata>(JsonSerializerOptions.Web)!;
            var cues = plan.Cues(text);
            var saved = plan with { Rendered=plan.RenderTiming(receipt,cues) };
            var json = JsonSerializer.Serialize(saved,JsonSerializerOptions.Web);
            var reopened = JsonSerializer.Deserialize<VideoFilmPlan>(json,JsonSerializerOptions.Web)!;
            var clock = reopened.ShotClock();
            var movie = new VideoClipVersion("movie","movie.mp4",Edit:new("b",new(),640,360,duration,false,reopened));
            if (clock.Seconds[1] != at || clock.Seconds[2] != duration ||
                !reopened.DisplayedCaptions().SequenceEqual(cues) || cues[^1].End != duration ||
                clock.Shows(1,cues[0]) || clock.Shows(0,cues[1]) ||
                !CreativeShotAnchor.TryCreate(VideoSession.Create("切点"),movie,2,cues[1],out var anchor,out _) ||
                anchor?.PositionSeconds != at || anchor.ShotClipId != "b" ||
                anchor.PlaybackPosition(movie) != at || CreativeShotAnchor.ItemKey("movie",reopened,2) != $"movie/2/{at:R}")
                throw new Exception($"Fractional output changed the first visible frame or last end: {numerator}/{denominator}.");
            if (clock.FirstVisible(0,cues[0] with { Start=.6 }) != Stamp(afterPointSix) ||
                clock.FirstVisible(1,cues[1] with { Start=Math.BitDecrement(at) }) != at ||
                clock.FirstVisible(1,cues[1] with { Start=Math.BitIncrement(at) }) != Stamp(cut+1) ||
                clock.Shows(1,cues[1] with { Start=Math.BitIncrement(Stamp(2*cut-1)) }))
                throw new Exception("The cue was rounded onto a frame outside its real display interval.");
        }
    }

    private static void CheckRoundedMovieEnd()
    {
        const string text = "甲甲。乙乙。丙丙丙。";
        foreach (int frames in new[]{24,25})
        {
            var plan = new VideoFilmPlan("short","",[
                new("甲","甲",1,"a"),new("乙","乙",frames/24d,"b")
            ],new(Captions:text,FrameRate:30),0);
            int count = frames == 25 ? 61 : 60;
            var cues = plan.Cues(text);
            var timing = plan.RenderTiming(new(640,360,count/30d,false,30,count,[30,count]),cues);
            var saved = plan with { Rendered=timing };
            var shown = saved.DisplayedCaptions();
            if (shown[^1].End != count/30d || shown[^1].Start != cues[^1].Start ||
                !shown[..^1].SequenceEqual(cues[..^1]) || Math.Abs(cues[^1].End-plan.Duration)>1e-9 ||
                !saved.Cues(text).SequenceEqual(cues) ||
                !saved.CuesForMovie(cues,count/30d).SequenceEqual(shown))
                throw new Exception("A terminal caption exceeded the actual last frame or changed the authored script.");
        }
    }

    private static void CheckCuePositions()
    {
        var owner = VideoSession.Create("逐句定位");
        var job = new VideoQueuedJob(owner.Id,"原片",new(),VideoMediaInputs.TextOnly);
        var a = owner.RecordOutput(job,"a","a.mp4",new string('a',64));
        var b = owner.RecordOutput(job,"b","b.mp4",new string('b',64));
        var book = new CreativeStudio();
        var work = book.NewWork("已有字幕");
        book.Keep(work.Id,StudioKind.Clip,"片源",new(StudioArea.Video,owner.Id,"source",b.OutputSha256!,"原片"));
        void Check(string key, string text, int rate, int shot, double start, double firstFrame)
        {
            var plan = new VideoFilmPlan(key,"",[
                new("甲","甲",1,a.Id,a.OutputSha256),new("乙","乙",1,b.Id,b.OutputSha256)
            ],new(Captions:text),rate);
            var movie = owner.RecordEdit(b,key+".mp4",CreativePiece.Digest(key),new(b.Id,new(),640,360,2,false,plan),false)!;
            var cue = plan.Cues(text)[1];
            if (cue.Start != start || !CreativeShotAnchor.TryCreate(owner,movie,shot,cue,out var anchor,out _) ||
                anchor is null || anchor.PositionSeconds != firstFrame || anchor.SubtitleCue != cue)
                throw new Exception("A cue was anchored to the preceding frame: "+key);
            var piece = book.Locations(work.Id,null,[owner]).Single(r => r.Section == WorkSection.Dialogue &&
                r.Piece.Item.StartsWith($"{movie.Id}/{shot}/{shot-1}/caption/") && r.Piece.Cue?.Text == cue.Text).Piece;
            var indexed = JsonSerializer.Deserialize<CreativeShotAnchor>(piece.Locator!);
            var old = anchor with { PositionSeconds=Math.Max(shot-1,start) };
            var reopened = JsonSerializer.Deserialize<CreativeShotAnchor>(JsonSerializer.Serialize(old))!;
            if (indexed != anchor || piece.Cue?.Start != start || reopened.SubtitleCue != cue ||
                reopened.PositionSeconds != old.PositionSeconds || reopened.PlaybackPosition(movie) != firstFrame ||
                VideoClipProcessor.FrameTime(reopened.PlaybackPosition(movie)).TotalSeconds != firstFrame)
                throw new Exception("Index, saved source, seek and snapshot disagree: "+key);
        }
        // 3 + 3 + 4 characters over two seconds. The second line first appears on frame 15.
        Check("fraction","甲甲。乙乙。丙丙丙。",24,1,.6,.625);
        Check("across","甲甲。乙乙。丙丙丙。",24,2,.6,1);
        Check("half","甲甲。乙乙。丙丙丙丙丙。",24,1,.5,.5);
        Check("exact","甲甲甲甲。乙乙乙乙。丙丙丙丙丙。",24,1,.625,.625);
        Check("other","甲甲。乙乙。丙丙丙丙丙丙丙丙丙。",30,1,.375,.4);
    }

    public static void CaptionHistory()
    {
        var root = Directory.CreateTempSubdirectory("movie-timing-");
        try
        {
            var owner = VideoSession.Create("同名电影");
            var other = VideoSession.Create("同名电影");
            var job = new VideoQueuedJob(owner.Id,"原片",new(),VideoMediaInputs.TextOnly);
            var a = owner.RecordOutput(job,"a","a.mp4",new string('a',64));
            var b = owner.RecordOutput(job,"b","b.mp4",new string('b',64));
            const string text = "走。\n停。";
            var film = new VideoFilmPlan("original","",[
                new("走。","走。",5,a.Id,a.OutputSha256),new("停。","停。",5,b.Id,b.OutputSha256)
            ],new(Captions:text,Narration:text,VoiceEngine:VideoFinish.SystemVoice),24,b.Id);
            VideoCue[] spoken = [new("走。",0,1.6),new("停。",5,7.4)];
            var receipt = new VideoMetadata(640,360,10,true,24,240,[120,240]);
            var saved = film with { Rendered = film.RenderTiming(receipt,spoken) };
            var movie = owner.RecordEdit(b,"spoken.mp4",new string('c',64),
                new(b.Id,new(),640,360,10,true,saved))!;
            owner.DraftPrompt = "甲的手写稿";
            other.DraftPrompt = "乙的手写稿";
            var history = new VideoSessionWorkspace();
            history.ReplaceAll([owner,other],owner.Id);
            var store = new VideoSessionStore(Path.Combine(root.FullName,"videos.json"));
            store.Save(history);
            var restored = new VideoSessionWorkspace();
            if (!store.LoadInto(restored).Restored || restored.Active.SelectedVersionId != movie.Id ||
                restored.Active.DraftPrompt != "甲的手写稿" || restored.Find(other.Id)?.DraftPrompt != "乙的手写稿")
                throw new Exception("Reopening swapped the selected movie or the independent draft.");
            var recovered = restored.Active.SelectedVersion!;
            var timeline = recovered.Edit!.Film!;
            var book = new CreativeStudio();
            var work = book.NewWork("字幕");
            book.Keep(work.Id,StudioKind.Clip,"成片",new(StudioArea.Video,owner.Id,"movie",movie.OutputSha256!,"电影"));
            var indexed = book.Locations(work.Id,null,restored.Sessions).Where(r=>r.Section==WorkSection.Dialogue)
                .Select(r=>r.Piece).ToArray();
            if (indexed.Length != 2 || indexed[0].Cue != new CreativeTiming(0,1.6,"走。") ||
                indexed[1].Cue != new CreativeTiming(5,7.4,"停。") || indexed[1].Version != movie.OutputSha256 ||
                !timeline.DisplayedCaptions().SequenceEqual(spoken) || timeline.Cues(text)[1].End != 10 ||
                timeline.ParentId != b.Id || timeline.Finish.Narration != text)
                throw new Exception("Reopening restored the narration budget instead of the visible captions.");
            var at = JsonSerializer.Deserialize<CreativeShotAnchor>(indexed[1].Locator!)!;
            if (at.SubtitleCue != spoken[1] || at.ShotClipId != b.Id || at.VersionId != movie.Id ||
                EditableCaptionTrack.Replace(restored.Active,recovered,spoken[1],"停下。") != null)
                throw new Exception("The index changed shots or a mixed voice layer became replaceable.");
            var renderer = new VideoCaptionRenderer(new(root.FullName,root.FullName));
            var srt = renderer.WriteSrtAsync(at.SubtitleCue!,Path.Combine(root.FullName,"line.srt")).GetAwaiter().GetResult();
            if (!File.ReadAllText(srt).Contains("00:00:05,000 --> 00:00:07,400"))
                throw new Exception("The single-cue export restored the end of the shot.");
            var dubbed = timeline.WithVoice("dubbed",movie.Id,VideoFinish.Neural);
            var retake = timeline.Retake(2,"只改脚步");
            var updated = timeline.AddPass("replaced",movie.Id,new(Captions:"走。\n再见。"),out var rebuild);
            var reauthored = timeline.AddPass("reauthored",movie.Id,new(Captions:text),out _);
            var badEnd = timeline with { Rendered = new(24,[120,240],[spoken[0],spoken[1] with { End=12 }]) };
            var stale = timeline with { Rendered = new(24,[120,240],[spoken[0],spoken[1] with { Text="上次的句子" }]) };
            if (dubbed.SavedCaptionsFor(dubbed.Finish)?.SequenceEqual(spoken) != true ||
                dubbed.Finish.Narration != text || dubbed.ParentId != movie.Id ||
                retake.SavedCaptionsFor(retake.Finish)?.SequenceEqual(spoken) != true ||
                retake.Scenes[1].Replaces != b.Id || retake.Scenes[0].ClipId != a.Id ||
                !rebuild || updated.DisplayedCaptions()[1] != new VideoCue("再见。",5,10) ||
                reauthored.DisplayedCaptions()[1].End != 10 || badEnd.DisplayedCaptions()[1].End != 10 ||
                stale.DisplayedCaptions()[1] != new VideoCue("停。",5,10) ||
                film.DisplayedCaptions()[1].End != 10 || timeline.DisplayedCaptions()[1].End != 7.4)
                throw new Exception("An unchanged track was lost or different text inherited stale timings.");
        }
        finally { root.Delete(true); }
    }
}
