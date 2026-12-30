using QwenLocalChat.Core;
using System.Text.Json;

internal static class StudioWorkCardTests
{
    private static void Check(bool ok,string message) { if (!ok) throw new InvalidOperationException(message); }

    private static void RecentShotOwner(string root)
    {
        var path = Path.Combine(root,"video-sessions.json");
        var hash = new string('a',64);
        File.WriteAllText(path,JsonSerializer.Serialize(new { activeId="A", sessions=new[]
        {
            new { id="A",title="渡船",draftPrompt="甲手稿",firstFramePath="A/首图.png",
                versions=new[] { new VideoClipVersion("a","A/渡船.mp4",DateTimeOffset.UnixEpoch,hash) } },
            new { id="B",title="渡船",draftPrompt="乙独立稿",firstFramePath="B/首图.png",
                versions=new[] { new VideoClipVersion("a","B/渡船.mp4",DateTimeOffset.UnixEpoch.AddDays(1),hash) } }
        }}));
        var videos = new VideoSessionWorkspace();
        Check(new VideoSessionStore(path).LoadInto(videos).Restored,"same version ID across sessions must load");
        var a = videos.Find("A")!;
        var b = videos.Find("B")!;
        var book = new CreativeStudio();
        var work = book.NewWork("渡船");
        var source = new CreativePiece(StudioArea.Chat,"chat","part/one","v","渡船","同一段");
        book.Send(source,StudioArea.Video,a.Id,work.Id);
        book.Send(source,StudioArea.Video,b.Id,work.Id);
        var rows = book.Locations(work.Id,null,[a,b]);
        var recent = CreativeStudio.LatestShot(rows,videos.Sessions);
        Check(recent?.Piece.Session=="B" && JsonSerializer.Deserialize<CreativeShotAnchor>(recent.Piece.Locator!) is
            { SessionId:"B", VersionId:"a", SourceOutputPath:"B/渡船.mp4" },"recent shot opened the first namesake");
        Check(CreativeStudio.LatestShot(rows,[a])?.Piece.Session=="A" &&
            CreativeStudio.LatestShot(rows.Where(r=>r.Piece.Session!="B").ToArray(),[b])==null,
            "an unlinked or removed session supplied another owner's recent shot");
        var saved = rows.Single(r=>r.Piece.Session=="B" && !r.Draft);
        var stale = saved with { Piece=saved.Piece with { Version=new string('c',64) } };
        Check(CreativeStudio.LatestShot([stale,.. rows],videos.Sessions)==saved,
            "a historical copy hid the current version of the same shot");
        Check(videos.Active.Id=="A" && a.DraftPrompt=="甲手稿" && a.FirstFramePath=="A/首图.png" &&
            b.DraftPrompt=="乙独立稿" && b.FirstFramePath=="B/首图.png","indexing changed a draft or selection");
    }

    private static void PictureVersions(string root)
    {
        var files = new ImageSessionStore(root);
        var store = new CreativeStudioStore(root);
        var images = new ImageWorkspace();
        var red = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAAD0lEQVR4AQEEAPv/AP8AAAMBAQCNHeWCAAAAAElFTkSuQmCC");
        var blue = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAAD0lEQVR4AQEEAPv/AAAA/wEDAQB8wnTbAAAAAElFTkSuQmCC");
        var a = files.Import(images,red,1,1,"渡船",ImageOrigin.Disk);
        var b = files.Import(images,blue,1,1,"渡船",ImageOrigin.Disk);
        a.Draft = "甲手改 Aa";
        b.Draft = "乙独立";
        var hash = files.KeepAsset(red);
        var other = files.KeepAsset(blue);
        var upper = hash.ToUpperInvariant();
        var source = new CreativePiece(StudioArea.Image,a.Frame,a.Id,hash,a.Title,Picture:hash);
        var old = source with { Version=upper };
        var second = new CreativePiece(StudioArea.Image,b.Frame,b.Id,other,b.Title,Picture:other);
        var book = new CreativeStudio();
        var work = book.NewWork("渡船");
        var sibling = book.NewWork("渡船");
        book.Keep(work.Id,StudioKind.Picture,"甲 Aa",source);
        var card = book.Keep(work.Id,StudioKind.Picture,"乙 Bb",second);
        book.Keep(sibling.Id,StudioKind.Picture,"另一作品",second);
        var request = new CreativePiece(StudioArea.Chat,"A","part/one","v","渡船","手改段落");
        var trip = book.Send(request,StudioArea.Image,a.Frame,work.Id);
        var result = book.Return(trip.Id,source);
        book.Adopt(result.Id,request);
        var outgoing = book.Send(old,StudioArea.Chat,"B",work.Id);
        var reply = book.Return(outgoing.Id,request with { Session="B",Text="另一段" });
        book.Adopt(reply.Id,old);
        var rows = book.Locations(work.Id,images,[]);
        Check(book.BoardPictures(work.Id,rows,images).SequenceEqual([a,b]),"lowercase picture order");

        // PicturePiece hashes the bytes in lowercase. A loaded image may spell the same SHA in uppercase.
        a.Local = a.Local! with { Sha256=upper };
        var attached = new ImageMaterial(card.Id,"乙 Bb",MaterialKind.Layout,other);
        a.Plan = a.DraftPlan = a.Plan with { Materials=[attached] };
        images.Select(a.Id);
        files.Save(images);
        images.Select(b.Id);
        store.Save(book,()=>files.Save(images));
        images = files.Load();
        book = store.Load();
        var saved = images.Sessions.Single(s=>s.Id==a.Id);
        Check(images.ActiveId==b.Id && images.Active.Draft=="乙独立" && images.Active.DraftPlan.Materials.Length==0 &&
            saved.Draft=="甲手改 Aa" && saved.Local?.Sha256==upper && saved.DraftPlan.Materials.Single()==attached &&
            book.Chosen(trip)?.Output==source && book.Chosen(outgoing)?.Id==reply.Id && book.Returns.Count==2,
            "opening a namesake changed an original, draft or selected return");
        Check(book.BoardPictures(work.Id,rows,images).Select(s=>s.Id).SequenceEqual([a.Id,b.Id]) &&
            book.BoardPictureName(work.Id,a.Frame,a.Id,upper)=="甲 Aa" &&
            book.BoardPictureName(sibling.Id,a.Frame,a.Id,upper)==null &&
            book.BoardPictures(sibling.Id,book.Locations(sibling.Id,images,[]),images).Single().Id==b.Id,
            "a spelling-only change hid a saved picture or borrowed a namesake");
        var located = book.Locations(work.Id,images,[]).Single(r=>r.ImageId==a.Id).Piece;
        book.Undo(reply.Id,source);
        Check(book.Chosen(outgoing)==null && book.Returns.Count==2 && book.Chosen(trip)?.Id==result.Id,
            "undo on the original image changed a different selection or lost the preview");
        var draft = source with { Item="draft/"+a.Id,Picture=null };
        var named = source with { Session="Frame",Item="Image" };
        var art = source with { Area=StudioArea.Translation,Item="translated/Job" };
        var text = art with { Item="translation",Text="Aa" };
        Check(located.Matches(source) && book.Return(trip.Id,old).Id==result.Id &&
            art.Matches(art with { Version=upper }) && !text.Matches(text with { Version=upper }) &&
            !located.Matches(second with { Item=a.Id,Session=a.Frame }) &&
            !named.Matches(named with { Session="frame" }) && !named.Matches(named with { Item="image" }) &&
            !draft.Matches(draft with { Version=upper }) && !request.Matches(request with { Session="a" }),
            "image return identity, non-image version or changed digest");

        var video = VideoSession.Create("渡船");
        var opening = VideoOpeningFrame.FromReturn(files.AssetPath(hash),old);
        var board = book.Send(source,StudioArea.Video,video.Id,work.Id,boardSources:[old,second]);
        store.Save(book);
        book = store.Load();
        Check(book.Trips.Single(t=>t.Id==board.Id).BoardSources!.SequenceEqual([old,second]) &&
            book.Chosen(outgoing)==null && book.Chosen(trip)?.Id==result.Id && book.Returns.Count==2,
            "saving a board rewrote original evidence or lost a selection");
        var clip = video.RecordOutput(new(video.Id,"one",new(),VideoMediaInputs.TextOnly),"one","one.mp4","a");
        var film = new VideoFilmPlan("v","script",[
            new("登船","登船",3,clip.Id,"a",OpeningFrame:opening),
            new("乙 Bb","乙 Bb",3,clip.Id,"a",OpeningFrame:opening with { Sha256=other })],new(),24);
        video.RecordEdit(clip,"film.mp4",new string('b',64),new(clip.Id,new(),160,96,6,false,film));
        var shots = book.Locations(work.Id,images,[video],card)
            .Where(r=>r.Section==WorkSection.Shots && r.Piece.Locator!=null).ToArray();
        Check(shots.Select(r=>r.Proof).SequenceEqual([WorkProof.Linked,WorkProof.Mention]),
            "a matching opening frame lost its proof or a different digest became proof");
        Check(ImageSessionStore.Matches(files.Output(a.Id),hash) && ImageSessionStore.Matches(files.Output(a.Id),upper),
            "same bytes rejected in one spelling");
        try { VideoOpeningFrame.FromReturn(files.AssetPath(hash),old with { Version=other }); throw new Exception("stale frame"); }
        catch (InvalidDataException) { }

        // Reopen a selected return whose only damaged field points to the other real asset.
        var swapped = result with { Output=source with { Picture=other } };
        book.Returns[book.Returns.FindIndex(r=>r.Id==result.Id)] = swapped;
        var neighbor = book.Send(request with { Session="B",Text=b.Draft },StudioArea.Image,b.Frame,sibling.Id);
        var independent = book.Return(neighbor.Id,second);
        book.Adopt(independent.Id,neighbor.Source);
        store.Save(book);
        book = store.Load();
        images.Select(a.Id);
        var fresh = book.Return(trip.Id,source);
        Check(fresh.Id!=swapped.Id && fresh.Output==source && book.Chosen(trip)==swapped &&
            book.Return(trip.Id,old).Id==fresh.Id,"a repeated return reused the other picture or changed the selection");
        book.Adopt(fresh.Id,request);
        store.Save(book,()=>files.Save(images));
        book = store.Load();
        images = files.Load();
        Check(book.Chosen(trip)==fresh && book.Return(trip.Id,source).Id==fresh.Id &&
            book.Returns.Count(r=>r.TripId==trip.Id)==2 && book.Returns.Contains(swapped) &&
            File.ReadAllBytes(files.AssetPath(fresh.Output.Picture!)).SequenceEqual(red) &&
            File.ReadAllBytes(files.AssetPath(swapped.Output.Picture!)).SequenceEqual(blue) &&
            images.ActiveId==a.Id && images.Active.Draft=="甲手改 Aa" && images.Active.DraftPlan.Materials.Single()==attached &&
            images.Sessions.Single(s=>s.Id==b.Id).Draft=="乙独立" && book.Chosen(neighbor)==independent,
            "reopening lost the corrected picture, original evidence, attachment or independent draft");
        book.Undo(fresh.Id,request);
        try { book.Adopt(reply.Id,old with { Picture=other }); throw new Exception("wrong source asset accepted"); }
        catch (InvalidOperationException) { }
        Check(book.Chosen(trip)==swapped && book.Chosen(outgoing)==null && book.Chosen(neighbor)==independent,
            "undo or rejected adoption changed another choice");

        foreach (var piece in new[] { source, art, art with { Item="art" }, art with { Item="manual/one" } })
        {
            var wrong = piece with { Picture=other };
            Check(!piece.Matches(wrong) && !wrong.Matches(piece) && !wrong.Matches(piece with { Version=upper }),
                "same version with a conflicting picture matched: "+piece.Item);
        }
        var legacy = source with { Version="r1" };
        Check(located.Picture==null && source.Matches(located) && located.Matches(old) && !located.Matches(swapped.Output) &&
            legacy.Matches(legacy with { Caption="旧稿" }) && !legacy.Matches(legacy with { Version="R1" }) &&
            text.Matches(text with { Picture=other }) && draft.Matches(draft with { Picture=other }),
            "a directory row, legacy ID or text with its own picture lost its original matching rule");

        book.Adopt(fresh.Id,request);
        File.WriteAllBytes(files.Output(a.Id),blue);
        Check(!ImageSessionStore.Matches(files.Output(a.Id),upper) && ImageSessionStore.Matches(files.AssetPath(hash),upper) &&
            book.Chosen(trip)==fresh,"a changed original passed verification or disturbed the saved copy");

        // The selected return lost its picture field. Bringing back the verified original
        // must keep that selection for undo without reusing an empty review card.
        File.WriteAllBytes(files.Output(a.Id),red);
        var missing = fresh with { Output=source with { Picture=null } };
        book.Returns[book.Returns.IndexOf(fresh)] = missing;
        store.Save(book);
        book = store.Load();
        var complete = book.Return(trip.Id,source);
        Check(complete.Id!=missing.Id && complete.Output==source && book.Chosen(trip)==missing &&
            book.Return(trip.Id,old).Id==complete.Id && book.Returns.Count(r=>r.TripId==trip.Id)==3,
            "a return without a picture hid the verified image or changed the previous choice");
        book.Adopt(complete.Id,request);
        images.Select(b.Id);
        store.Save(book,()=>files.Save(images));
        book = store.Load();
        Check(book.Chosen(trip)==complete && book.Return(trip.Id,source).Id==complete.Id &&
            File.ReadAllBytes(files.AssetPath(complete.Output.Picture!)).SequenceEqual(red),
            "the chosen image did not survive reopening");
        book.Undo(complete.Id,request);
        store.Save(book);
        book = store.Load();
        images = files.Load();
        Check(book.Chosen(trip)==missing && book.Returns.Contains(complete) && book.Chosen(neighbor)==independent &&
            images.ActiveId==b.Id && images.Active.Draft=="乙独立" && File.ReadAllBytes(files.Output(b.Id)).SequenceEqual(blue) &&
            images.Sessions.Single(s=>s.Id==a.Id) is { Draft:"甲手改 Aa" } original && original.DraftPlan.Materials.Single()==attached,
            "undo lost the old choice or changed a namesake, handwritten draft or attachment");
        var shortId = book.Return(trip.Id,legacy with { Picture=null });
        Check(book.Return(trip.Id,legacy).Id==shortId.Id && located.Matches(source) && source.Matches(located),
            "an old short version or an index row stopped matching");
    }

    public static void Run()
    {
        var source = new CreativePiece(StudioArea.Chat,"book","part/one","v","码头","自幼在码头长大。");
        var person = JsonSerializer.Deserialize<CreativePick>(JsonSerializer.Serialize(new {
            Id=Guid.NewGuid().ToString("N"), Revision=1, Name="晴", Kind=StudioKind.Person, Source=source,
            Card=new { Appearance="齐耳短发", Voice="低声慢语", Trial="羽毛面具" }
        }))!;
        var scene = new CreativePiece(StudioArea.Chat,"book","part/two","v2","上船","她登上渡船。");
        var draft = StudioImageDraft.Create(scene,[person],"");
        var ready = new ImagePlan { Materials=draft.Materials }.Prepare(draft.Text);
        Check(ready.Prompt.Contains("齐耳短发") && !ready.Prompt.Contains("羽毛面具") &&
            !ready.Prompt.Contains("低声慢语") && draft.Text==scene.Text,"only selected visual identity travels with the picture");
        var dialogue = StudioImageDraft.Carry(scene,[person],"",kind=>"人物");
        Check(dialogue.Contains("低声慢语") && !dialogue.Contains("羽毛面具"),"trial sent or voice dropped");
        var root = Directory.CreateTempSubdirectory("work-card-");
        try
        {
            RecentShotOwner(root.FullName);
            PictureVersions(Path.Combine(root.FullName,"picture-versions"));
            var store = new CreativeStudioStore(root.FullName);
            var studio = new CreativeStudio();
            var ferry = studio.NewWork("渡船");
            var other = studio.NewWork("渡船");
            var lead = studio.Keep(ferry.Id,StudioKind.Person,"晴",source);
            var old = studio.Revise(ferry.Id,lead,"晴",person.Card!);
            var twin = studio.Keep(ferry.Id,StudioKind.Person,"晴",source with { Item="part/other" });
            var view = studio.Keep(ferry.Id,StudioKind.PersonView,"侧身",source,lead.Id);
            studio.Keep(ferry.Id,StudioKind.Term,"晴的称谓",source with { Text="晴小姐" });
            studio.Keep(other.Id,StudioKind.Term,"晴",source with { Text="另一作品" });
            var note = studio.WriteNote(ferry.Id,StudioKind.Term,"离岸","  离岸时刻  ");
            Check(note.Source.IsWorkNote && studio.FindNote(note.Source)?.Id==note.Id &&
                studio.FindNote(note.Source with { Text="改写" })==null,"only the exact work note is a source");
            var handed = studio.Send(note.Source,StudioArea.Chat,"chat2",ferry.Id);
            Check(handed.Source.Text=="  离岸时刻  ","authored note changed");
            var images = new ImageWorkspace();
            var picture = images.NewDraft();
            picture.Draft = "走向船头";
            picture.DraftPlan = new() { Materials=StudioImageDraft.Create(scene,[old,view],"").Materials };
            var trip = studio.Send(scene,StudioArea.Image,picture.Id,ferry.Id,[old.Id,view.Id]);
            var author = studio.Revise(ferry.Id,old,"阿晴",person.Card! with { Voice="快语" });
            studio.RestorePick(ferry.Id,author.Id,author.Revision,old.Revision);
            Check(trip.Picks[0].Card?.Voice == "低声慢语" && ferry.Items.Single(i=>i.Id==lead.Id).Latest.Revision == 4,
                "append-only restoration and transfer version");
            var index = studio.Locations(ferry.Id,images,[],old);
            Check(index.Any(r=>r.Entry?.Id==view.Id && r.Proof==WorkProof.Linked) &&
                index.Any(r=>r.ImageId==picture.Id && r.Proof==WorkProof.Linked && r.Draft) &&
                index.Any(r=>r.Section==WorkSection.Terms && r.Proof==WorkProof.Mention) &&
                index.All(r=>r.Piece.Text!="另一作品" && (r.Entry?.Id!=twin.Id || r.Proof==WorkProof.Mention)),
                "same-work identity, soft matches and same-name isolation");
            var all = picture.DraftPlan;
            var local = all with { Canvas=new(Guid.NewGuid().ToString("N"),new string('a',64)),
                Area=new([[new(1,1),new(10,1),new(10,10)]]) };
            foreach (var test in new[] { local with { FocusId=view.Id }, local with { CanvasOnly=true },
                local with { FocusId=Guid.NewGuid().ToString("N") } })
            {
                picture.DraftPlan=test;
                Check(!studio.Locations(ferry.Id,images,[],old).Any(r=>r.ImageId==picture.Id && r.Proof==WorkProof.Linked),
                    "a carried but unused material was reported as input to a local edit");
            }
            picture.DraftPlan=local with { FocusId=old.Id };
            Check(studio.Locations(ferry.Id,images,[],old).Any(r=>r.ImageId==picture.Id && r.Proof==WorkProof.Linked),
                "selected local reference missing");
            picture.DraftPlan = new();
            Check(!studio.Locations(ferry.Id,images,[],old).Any(r=>r.ImageId==picture.Id && r.Proof==WorkProof.Linked),
                "historical selection mistaken for current use");
            var files = new ImageSessionStore(root.FullName);
            var one = files.Import(images,[1],512,512,"港口",ImageOrigin.Disk);
            var two = files.Import(images,[2],512,512,"港口",ImageOrigin.Disk);
            var third = files.Import(images,[3],512,512,"港口",ImageOrigin.Disk);
            var variant = files.Import(images,[1],512,512,"港口",ImageOrigin.Selected,one);
            var collision = files.Import(images,[1],512,512,"港口",ImageOrigin.Disk);
            collision.SeriesId = collision.Id;
            collision.FrameId = one.Frame;
            var sameTarget = files.Import(images,[2],512,512,"走向船头",ImageOrigin.Disk);
            sameTarget.SeriesId = collision.Series;
            sameTarget.FrameId = picture.Frame;
            CreativePiece Image(ImageSession s) => new(StudioArea.Image,s.Frame,s.Id,s.PictureHash!,s.Title,Picture:s.PictureHash);
            var thirdWork = studio.NewWork("渡船");
            studio.Keep(thirdWork.Id,StudioKind.Picture,"港口",Image(collision));
            studio.Keep(other.Id,StudioKind.Picture,"港口",Image(third));
            studio.Keep(other.Id,StudioKind.Picture,"港口",Image(variant));
            var a = studio.Keep(ferry.Id,StudioKind.Picture,"信上的灯塔",Image(one));
            studio.Keep(ferry.Id,StudioKind.Picture,"码头",Image(two),itemId:a.Id);
            studio.Keep(ferry.Id,StudioKind.Picture,"赶上末班渡船",Image(two),itemId:a.Id);
            studio.Keep(ferry.Id,StudioKind.Prop,"重复保存",Image(two));
            studio.Keep(ferry.Id,StudioKind.Picture,"错图",Image(third) with { Picture=two.PictureHash });
            studio.Keep(ferry.Id,StudioKind.Picture,"错画格",Image(variant) with { Session=two.Frame });
            ImageSession[] Board(CreativeStudio book) => book.BoardPictures(ferry.Id,book.Locations(ferry.Id,images,[]),images);
            var originalRows = studio.Locations(ferry.Id,images,[]);
            var otherRows = studio.Locations(thirdWork.Id,images,[]);
            Check(images.TargetSeries(picture.Frame) == picture.Series &&
                originalRows.All(r => r.ImageId != collision.Id && r.ImageId != sameTarget.Id) &&
                originalRows.Count(r => r.ImageId == one.Id) == 1 &&
                otherRows.All(r => r.ImageId != one.Id && r.ImageId != variant.Id && r.ImageId != picture.Id) &&
                studio.BoardPictures(thirdWork.Id,otherRows,images).SequenceEqual([collision]),
                "a shared frame or target linked a neighboring series to this work");
            Check(Board(studio).SequenceEqual([one,two]),"unrelated version, stale digest, duplicate card or namesake on board");
            string? Name(CreativeStudio book,ImageSession s) => book.BoardPictureName(ferry.Id,s.Frame,s.Id,s.PictureHash);
            Check(Name(studio,one)=="信上的灯塔" && Name(studio,two)=="赶上末班渡船" && one.Title=="港口",
                "show the matching image revision's current work name without editing the source");
            Check(Name(studio,third)==null && Name(studio,variant)==null &&
                studio.BoardPictureName(other.Id,one.Frame,one.Id,one.PictureHash)==null &&
                studio.BoardPictureName(null,one.Frame,one.Id,one.PictureHash)==null &&
                studio.BoardPictureName(other.Id,variant.Frame,variant.Id,variant.PictureHash)=="港口",
                "cross-work names, identical pictures, changed frame or stale picture hash");
            var originalFile = two.Local!;
            two.Local = originalFile with { Sha256=one.PictureHash! };
            Check(Board(studio).SequenceEqual([one]) && Name(studio,two)==null,"changed file identity accepted for the storyboard");
            two.Local = originalFile;
            var video = VideoSession.Create("码头");
            var first = video.RecordOutput(new(video.Id,"one",new(),VideoMediaInputs.TextOnly),"one","one.mp4","a");
            var second = video.RecordOutput(new(video.Id,"two",new(),VideoMediaInputs.TextOnly),"two","two.mp4","b");
            var film = new VideoFilmPlan("v","script",[new("登船","登船",3,first.Id,"a"),new("晴读信","晴读信",4,second.Id,"b")],
                new(Captions:"登船。\n晴读信。"),24);
            var joined = video.RecordEdit(second,"film.mp4",new string('b',64),new(second.Id,new(),160,96,7,false,film))!;
            studio.Send(scene,StudioArea.Video,video.Id,ferry.Id);
            store.Save(studio);
            var restored = store.Load();
            Check(Board(restored).SequenceEqual([one,two]) && Name(restored,one)=="信上的灯塔" &&
                Name(restored,two)=="赶上末班渡船","saved independent image order or names lost on reopening");
            var hits = restored.Locations(ferry.Id,images,[video],old);
            var shot = hits.Single(h=>h.Section==WorkSection.Shots && h.Piece.Locator != null);
            var cue = hits.Single(h=>h.Section==WorkSection.Dialogue && h.Piece.Locator != null);
            var locator = JsonSerializer.Deserialize<CreativeShotAnchor>(shot.Piece.Locator!)!;
            Check(shot.Proof==WorkProof.Mention && locator.ShotNumber==2 && locator.VersionId==joined.Id &&
                locator.ShotClipId==second.Id && cue.Piece.Cue is { Start:3,End:7 } &&
                restored.Trips.Single(t=>t.Id==trip.Id).Picks[0].Revision==2,"actual shot, timing and version after reload");
        }
        finally { root.Delete(true); }
    }
}
