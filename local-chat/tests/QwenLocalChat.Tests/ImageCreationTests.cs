using System.Text.Json;
using QwenLocalChat.Core;

internal static class ImageCreationTests
{
    private static void Check(bool ok, string reason)
    {
        if (!ok) throw new Exception(reason);
    }

    public static void Run()
    {
        ImageMaterialSelectionTests.Run();
        ImageHomeTests.Run();
        ImageMaskTests.Run();
        ImageBoardTests.Run();
        var root = Directory.CreateTempSubdirectory("image-creation-").FullName;
        try
        {
            SavedMarker(new ImageSessionStore(Path.Combine(root,"marker")));
            SavedFacing(new ImageSessionStore(Path.Combine(root,"facing")));
            var data = Directory.CreateDirectory(Path.Combine(root, "data")).FullName;
            var store = new ImageSessionStore(root);
            var id = Guid.NewGuid().ToString("N");
            var a = new string('a', 64);
            File.WriteAllText(Path.Combine(data, "image-sessions.json"), JsonSerializer.Serialize(new {
                activeId = id, sessions = new[] { new { id, draftPlan = new { materials = new[] {
                    new { id, name = "短发", kind = "Person", sha256 = a } } } } }
            }));
            foreach (var passage in new[] { false,true })
            {
                var test = new ImageWorkspace();
                var oldBlank = test.NewDraft();
                if (passage)
                    test.FromChat(new(Guid.NewGuid().ToString("N"),"旅途",1,"t1","writer","车站下起了雨。",a,"raw"), "站台");
                var source = test.Begin("灰蓝色站台");
                test.Finish(source.Id,ImageState.Completed,new(1,1,a));
                var variant = test.Begin("粉红色站台");
                test.Finish(variant.Id,ImageState.Completed,new(2,1,a));
                Check(test.Chosen(source.Frame) == source && test.Versions(source.Frame).SequenceEqual(new[]{source,variant})
                    && test.PreviousChoice.Count == 0, "editing a passage adopted the new image without asking");
                if (passage) Check(test.NewDraft() == oldBlank, "another session's blank was consumed");
            }
            var w = store.Load();
            Check(WorkspaceHistoryPolicy.HasImageWork(w.Active), "history hides a reference-only draft");
            var blank = w.NewDraft();
            Check(blank.Id != id, "new blank reused an image-only draft");
            Check(w.NewDraft() == blank, "plain blank cannot be reused");
            store.Save(w);
            Check(store.Load().Sessions.Count == 2, "lost previous draft");
            w.Select(id);
            var first = w.Begin("站台");
            var other = w.NewDraft();
            other.Draft = "不要盖掉";
            w.Finish(first.Id, ImageState.Completed, new(74, 13, new string('f', 64)));
            store.Save(w);
            w = store.Load();
            Check(w.Active.Draft == "不要盖掉" && w.ActiveId == other.Id, "background result stole the draft");
            var saved = JsonSerializer.SerializeToElement(w.Sessions.Single(x => x.Id == id), JsonSerializerOptions.Web);
            Check(saved.TryGetProperty("plan", out var plan) && plan.GetProperty("materials")[0].GetProperty("sha256").GetString() == a,
                "completed image forgot its actual reference");
            Check(saved.TryGetProperty("frameId", out var frame) && frame.GetString() == id,
                "submitted image has no stable frame for versions");
            var output = store.Output(id);
            var b = new string('b', 64);
            var look = new ImageMaterial(Guid.NewGuid().ToString("N"), "靴子", MaterialKind.Outfit, b, id);
            var over = w.NewDraft();
            over.DraftPlan = new() { Materials = Enumerable.Range(0,5).Select(i => new ImageMaterial(
                Guid.NewGuid().ToString("N"), "物件" + i, MaterialKind.Object, new string((char)('0' + i),64))).ToArray() };
            try { w.Begin("物件"); throw new Exception("attempted an over-limit submission"); }
            catch (InvalidDataException ex) { Check(ex.Message.Contains("物件4") && over.State == ImageState.Draft,
                "over-limit draft must survive and identify missing reference"); }
            var input = new ImageInput([a,b], id, new([[new(0,0),new(1,0),new(0,1)]]));
            var proof = new ImageReceipt([a,b],a,b,b,a,50000,152,43125,0);
            void Verify(ImageReceipt? sent, bool ok)
            {
                var check = new ImageGenerationReply(output, new(), input, a);
                check.Read(JsonSerializer.Serialize(new { type = "done", output, seed = 10, elapsed = 1, width = 1024,
                    height = 1024, cfg = 1, adapter = "turbo4", steps = 4, conditioning = sent }));
                try { Check(ok == (check.Complete(0).Conditioning != null), "accepted invalid evidence"); }
                catch (InvalidDataException) when (!ok) { }
            }
            Verify(proof,true);
            Verify(null,false);
            Verify(proof with { References = [b,a] },false);
            Verify(proof with { OutsideChanged = 1 },false);
            Verify(proof with { RequestSha256 = b },false);
            Verify(proof with { MaskSha256 = null },false);
            var platform = w.Sessions.Single(x => x.Id == id);
            var person = platform.Plan.Materials[0];
            var person2 = person with { Id = Guid.NewGuid().ToString("N"), Name = "马尾", Sha256 = b };
            var coat = look with { Id = Guid.NewGuid().ToString("N"), Sha256 = a, Name = "红夹克" };
            look = look with { PersonId = person2.Id };
            var rain = look with { Id = Guid.NewGuid().ToString("N"), Name = "雨衣" };
            var swap = ImagePlan.AddTo([person,coat,person2,look],[rain]);
            Check(swap.SequenceEqual(new[]{person,coat,person2,rain}),"replacing one look discarded someone else's clothes");
            platform.Continuity = [person, coat, person2, look];
            var quay = w.CreateFrom(platform, ImageDestination.Next);
            Check(quay.DraftPlan.Prepare("换位").Input!.References.SequenceEqual(new[] { a,b })
                  && quay.DraftPlan.Canvas == null && quay.DraftPlan.Materials[3].PersonId == person2.Id,
                  "only two independent references should be needed for four bindings");
            w.Begin("码头");
            w.Finish(quay.Id,ImageState.Completed,new(17,1.5,b));
            quay.Draft = "这里还有没提交的构思";
            var edit = w.CreateFrom(quay, ImageDestination.Revise);
            edit.DraftPlan = edit.DraftPlan with { Area = input.Area, FocusId = look.Id };
            var repair = edit.DraftPlan.Prepare("修鞋");
            var json = JsonSerializer.Serialize(edit.DraftPlan with { FocusId = null, CanvasOnly = true });
            var isolated = JsonSerializer.Deserialize<ImagePlan>(json)!;
            var local = isolated.SelectMaterials(swap,false).Prepare("只换衣服");
            Check(local.Input!.References.SequenceEqual(new[] { b }) && local.Input.Area != null
                && !local.Prompt.Contains(person.Name) && !local.Prompt.Contains(person2.Name)
                && isolated.Carry.SequenceEqual(platform.Continuity!), "canvas-only edit injected bystanders");
            try { (isolated with { Area = null }).Prepare("无选区"); throw new Exception("stale local mode"); }
            catch (InvalidDataException) { }
            var swapOnly = edit.DraftPlan.SelectMaterials(swap,false);
            Check(swapOnly.FocusId == rain.Id && swapOnly.Prepare("改雨衣").Prompt.Contains("雨衣")
                && !swapOnly.Prepare("改雨衣").Prompt.Contains(person.Name),"outfit replacement widened the repair");
            var dropped = edit.DraftPlan.SelectMaterials([person,coat,person2],false);
            try { dropped.Prepare("没有替代造型"); throw new Exception("missing focus silently sent everyone"); }
            catch (InvalidDataException) { }
            var byPerson = (edit.DraftPlan with { FocusId = person2.Id }).SelectMaterials(swap,false).Prepare("改造型");
            Check(byPerson.Prompt.Contains("雨衣") && !byPerson.Prompt.Contains(person.Name),"person focus lost");
            Check((dropped with { FocusId = null }).Prepare("明确参考全部").Prompt.Contains(person.Name), "explicit all");
            Check(repair.Input!.SourceId == quay.Id && repair.Input.Area != null && repair.Input.References.Length == 1,
                "duplicate bytes must share a slot with the canvas");
            w.Begin("修鞋");
            w.Finish(edit.Id,ImageState.Completed,new(22,1.3,a));
            Check(w.Chosen(quay.Frame) == quay && w.Sequence(quay.Series).Length == 2, "revision became a new frame");
            w.Adopt(edit);
            var deck = w.CreateFrom(edit, ImageDestination.Next);
            Check(deck.DraftPlan.Canvas == null && deck.DraftPlan.Area == null && deck.DraftPlan.Materials.Length == 4,
                "inherited repair mask or lost actors");
            var extra = w.CreateFrom(platform, ImageDestination.Next, insertAfter:true);
            Check(w.Sequence(platform.Series).Select(s => s.Id).SequenceEqual(new[] {id,extra.Id,edit.Id,deck.Id}), "insertion");
            w.Reorder(platform.Series, [id,quay.Frame,extra.Id,deck.Id]);
            var borrowed = w.CreateFrom(edit, ImageDestination.Borrow, [person]);
            Check(borrowed.Series != platform.Series && borrowed.DraftPlan.Materials.Length == 1 && borrowed.ChatSource == null
                && !w.NewDraft().DraftPlan.HasContent, "independent draft imported unselected content");
            store.Save(w);
            w = store.Load();
            Check(w.Sequence(platform.Series).Select(s => s.Id).SequenceEqual(new[] {id,edit.Id,extra.Id,deck.Id})
                && w.Sessions.Single(s => s.Id == quay.Id).Draft == "这里还有没提交的构思"
                && w.PreviousChoice[quay.Frame] == quay.Id, "reopen lost order, choice, or older draft");
            var red = look with { Name = "高跟鞋", Sha256 = a, Id = Guid.NewGuid().ToString("N") };
            var trial = deck.DraftPlan.SelectMaterials([person2,red],false);
            Check(trial.Carry.Contains(look) && !trial.Carry.Contains(red), "trial replaced regular outfit");
            Check(trial.SelectMaterials([person2,red],true).Carry.Contains(red), "future outfit lost");
            var style = red with { Kind = MaterialKind.Style, PersonId = null, Name = "水彩" };
            var room = look with { Kind = MaterialKind.Scene, PersonId = null, Name = "书店" };
            var mix = new ImagePlan { Materials = [style,room] }.Prepare("换成冬天");
            Check(mix.Input!.References.SequenceEqual(new[] { a,b }) && !mix.Prompt.Contains("马尾"),
                "mixing style and scene inherited an unrelated person");
            // A successful ordinary result must never certify a request with unverified conditioning.
            var reply = new ImageGenerationReply(output, new());
            reply.Read(JsonSerializer.Serialize(new { type = "done", output, seed = 10, elapsed = 1, width = 1024,
                height = 1024, cfg = 1, adapter = "turbo4", steps = 4, conditioning = new { references = new[] { a } } }));
            try { reply.Complete(0); throw new Exception("accepted unsolicited reference receipt"); }
            catch (InvalidDataException) { }
            Check(store.IsOriginalPath(Path.ChangeExtension(output, ".raw.png")), "export could replace model output");
            Check(store.IsOriginalPath(Path.ChangeExtension(output, ".mask.png")), "export could replace edit mask");
            var savedPath = Path.Combine(data,"image-sessions.json");
            var broken = JsonSerializer.Serialize(new { activeId = id, sessions = new[] { new { id,
                draftPlan = new { materials = new object?[]{null} } } } });
            File.WriteAllText(savedPath,broken);
            try { store.Load(); throw new Exception("loaded corrupt nested material"); }
            catch (InvalidDataException) { }
            Check(File.ReadAllText(savedPath)==broken,"replaced damaged history before recovery");
        }
        finally { Directory.Delete(root, true); }
    }

    private static void SavedFacing(ImageSessionStore store)
    {
        // The author may have named the prop in the manuscript already. The
        // direction editor uses Describe to decide whether there is anything to keep.
        var facing = new ImageDirection("","","封口朝向读信人","","",[]);
        var map = facing with { Camera = "肩后俯拍", Facing = "地名朝向拿地图的人" };
        var work = new ImageWorkspace();
        var letter = work.NewDraft();
        letter.Draft = "只改第二幕，保留信封。";
        letter.DraftPlan = new() { Direction = facing };
        var other = work.NewDraft();
        other.Draft = "展开地图。";
        other.DraftPlan = new() { Direction = map };
        store.Save(work);
        work = store.Load();
        var preview = work.Active.DraftPlan.Prepare(work.Active.Draft);
        Check(work.Select(letter.Id), "missing letter draft");
        var run = work.Begin(work.Active.Draft);
        var sent = run.Plan.Prepare(run.Prompt);
        Check(facing.Describe([]).Length > 0 && sent.Prompt.Split(facing.Facing).Length == 2 &&
            sent.Prompt.EndsWith(letter.Draft) && sent.Input == null && run.SubmittedDescription == sent.Prompt &&
            preview.Prompt.Contains(map.Camera) && preview.Prompt.Split(map.Facing).Length == 2 &&
            preview.Prompt.EndsWith(other.Draft) && !preview.Prompt.Contains(facing.Facing),
            $"lost independent facing: editor=[{facing.Describe([])}], letter=[{sent.Prompt}], map=[{preview.Prompt}]");
        Check((facing with { Prop = "信封", Facing = "读信人" }).Describe([]) == "道具：信封，朝向读信人" &&
            (facing with { Facing = "" }).Describe([]) == "", "changed a paired or cleared direction");
    }

    private static void SavedMarker(ImageSessionStore store)
    {
        var work = new ImageWorkspace();
        var title = new string('图',36);
        var a = work.NewDraft();
        a.Draft = title + "甲手改";
        var asset = new ImageMaterial(Guid.NewGuid().ToString("N"),"外套",MaterialKind.Object,new string('a',64));
        a.DraftPlan = new() { Canvas = new(Guid.NewGuid().ToString("N"),new string('b',64)), Materials = [asset] };
        var b = work.NewDraft();
        b.Draft = title + "乙独立";
        ImagePoint[] manual = [new(0,0),new(4d/256,0),new(4d/256,3d/256),new(0,3d/256)];
        b.DraftPlan = new() { Canvas = new(Guid.NewGuid().ToString("N"),new string('c',64)),
            Area = new([manual],Feather:0,Strokes:[new(manual,false)]) };
        Check(a.Id != b.Id && a.Title == b.Title && work.Select(a.Id), "expected same-title drafts");

        var colors = new byte[256*256*4];
        for (int y = 0; y < 3; y++)
            for (int x = 0; x < 4; x++)
                colors[(y*256+x)*4] = colors[((255-y)*256+255-x)*4] = 188;
        var assist = new ImageSelectionAssist(256,256,colors);
        var add = assist.ConnectedStroke(new(0,0),false) ?? throw new Exception("missing top-left marker");
        var erase = assist.ConnectedStroke(new(1,1),true) ?? throw new Exception("missing bottom-right marker");
        Check(assist.ConnectedStroke(new(-.1,0),false) == null, "failed marker produced a stroke");
        work.Active.DraftPlan = work.Active.DraftPlan with { Area = new([add.Polygon],false,[erase.Polygon],0,[add,erase]) };
        store.Save(work);
        Check(work.Select(b.Id), "missing independent draft");
        store.Save(work);
        work = store.Load();
        Check(work.ActiveId == b.Id && work.Active.Draft == b.Draft && work.Active.DraftPlan.Materials.Length == 0,
            "the marker leaked into the other draft");
        static JsonElement Strokes(ImageSession s) => JsonSerializer.SerializeToElement(
            s.DraftPlan.Prepare(s.Draft).Input, JsonSerializerOptions.Web).GetProperty("area").GetProperty("strokes");
        Check(work.Active.DraftPlan.Area!.Polygons.Single().SequenceEqual(manual) &&
            !Strokes(work.Active)[0].TryGetProperty("pixelEdges",out _), "a hand-drawn rectangle became a marker");
        Check(work.Select(a.Id) && work.Active.Draft == a.Draft && work.Active.DraftPlan.Materials.Single() == asset,
            "reopening the marker changed the draft or its attachment");
        var strokes = Strokes(work.Active);
        Check(strokes[0].GetProperty("pixelEdges").GetBoolean() && !strokes[0].GetProperty("subtract").GetBoolean() &&
            strokes[1].GetProperty("pixelEdges").GetBoolean() && strokes[1].GetProperty("subtract").GetBoolean(),
            "the request lost a marker or reversed its operation");
        var saved = work.Active.DraftPlan.Area!;
        Check(saved.LocalPixels(256,256).SequenceEqual(
            Enumerable.Range(0,256*256).Select(i => i%256 < 4 && i/256 < 3)), "wrong marker pixels after reopening");
        Check(new ImageArea(saved.ExcludedPolygons!).LocalPixels(256,256).SequenceEqual(
            Enumerable.Range(0,256*256).Select(i => i%256 >= 252 && i/256 >= 253)), "wrong bottom-right marker pixels");
    }
}
