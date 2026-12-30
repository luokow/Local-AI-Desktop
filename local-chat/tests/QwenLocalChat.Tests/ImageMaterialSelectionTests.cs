using System.Text.Json;
using QwenLocalChat.Core;

internal static class ImageMaterialSelectionTests
{
    static void Check(bool condition, string message)
    {
        if (!condition) throw new Exception(message);
    }

    public static void Run()
    {
        // Same order as the old Studio transfer: clothes precede their wearers.
        var bob = new ImageMaterial("e56822e4116644a7a6f5c51d0539d610","黑色短发",MaterialKind.Person,new string('a',64));
        var pony = new ImageMaterial("f0ad16d8442d4f1b8d5a3ead1d7649f2","高马尾与圆眼镜",MaterialKind.Person,new string('b',64));
        var red = new ImageMaterial("d241bcf04a504e3fb170c28de3f1ce18","红夹克、深蓝长裤和白色球鞋",MaterialKind.Outfit,bob.Sha256,bob.Id);
        var teal = new ImageMaterial("fcb5095c8e234fa4ac2a636aba5ff9d2","青色长风衣和棕色短靴",MaterialKind.Outfit,pony.Sha256,pony.Id);
        var side = new ImageMaterial(Guid.NewGuid().ToString("N"),"侧身",MaterialKind.PersonView,new string('c',64),bob.Id);
        var plan = new ImagePlan { Materials = [teal,red,pony,bob,side],
            Direction = new("从身后往下看","信纸","自己","一起读","", [new(bob.Id,"左边","纸"),new(pony.Id,"右边","纸")]) };
        const string hand = "人物 · 手写保留\n只画左页的一封信。";
        SharedPictureRules(bob,pony,red,teal,side);
        var canceled = plan.SelectMaterials([teal,red,pony,side],true);
        var request = canceled.Prepare(hand);
        Check(request.Input!.References.SequenceEqual([pony.Sha256]) && !request.Prompt.Contains("红夹克")
            && !request.Prompt.Contains("侧身") && !request.Prompt.Contains("黑色短发")
            && request.Prompt.Contains("棕色短靴") && request.Prompt.EndsWith(hand),
            "removing the person still submitted their bound clothes or extra angle");
        Check(canceled.Carry.SequenceEqual([teal,pony]) && plan.Carry.Length == 5, "cancellation mutated the original or revived a dependent");
        var alone = plan.SelectMaterials([red with { PersonId = null }],true).Prepare(hand);
        Check(alone.Input!.References.SequenceEqual([bob.Sha256]) && alone.Prompt.Contains("红夹克")
            && !alone.Prompt.Contains("黑色短发"), "explicitly unassigned outfit cannot be used on its own");
        var rain = red with { Name = "黄色雨衣", Sha256 = new string('d',64), Id = Guid.NewGuid().ToString("N") };
        var trial = plan.SelectMaterials([teal,pony,bob,rain],false);
        Check(trial.Prepare(hand).Prompt.Contains("黄色雨衣") && !trial.Prepare(hand).Prompt.Contains("红夹克")
            && trial.Carry.SequenceEqual(plan.Materials), "one-shot trial changed future clothing");
        var namesake = pony with { Name = bob.Name };
        var paired = new ImagePlan { Materials = [bob,red,namesake,teal] }.Prepare(hand);
        var changed = new ImagePlan { Materials = [bob,red with { PersonId=pony.Id },namesake,teal with { PersonId=bob.Id }] }.Prepare(hand);
        Check(paired.Prompt != changed.Prompt && paired.Input!.References.SequenceEqual(changed.Input!.References),
            "same-name swap did not change the request");
        try { (plan with { Materials = [bob,red,rain] }).Prepare(hand); throw new Exception("submitted conflicting clothes"); }
        catch (InvalidDataException) { }
        // A Studio note has an explicit description and no asset. The text must
        // survive restart and follow selection, without consuming a picture slot.
        var roomId = Guid.NewGuid().ToString("N");
        var root = Directory.CreateTempSubdirectory("material-note-").FullName;
        try
        {
            var store = new ImageSessionStore(root);
            var w = new ImageWorkspace();
            var draft = w.NewDraft();
            var notes = JsonSerializer.Deserialize<ImageMaterial[]>(JsonSerializer.Serialize(new object[] {
                new { id = bob.Id, name = bob.Name, kind = "Person", sha256 = bob.Sha256, description = "瞳孔琥珀色" },
                new { id = rain.Id, name = rain.Name, kind = "Outfit", sha256 = "", description = "只扣最上面一颗扣子", personId = bob.Id },
                new { id = roomId, name = "书房", kind = "Scene", sha256 = "", description = "壁炉旁有一台收音机" }
            }),JsonSerializerOptions.Web)!;
            draft.DraftPlan = new ImagePlan { Materials = notes };
            draft.Draft = hand;
            store.Save(w);
            try { w = store.Load(); }
            catch (InvalidDataException) { throw new Exception("explicit text-only material could not reopen"); }
            var full = w.Active.DraftPlan.Prepare(hand);
            Check(full.Input!.References.SequenceEqual([bob.Sha256]) && full.Labels.Length == 1
                && full.Prompt.Contains("瞳孔琥珀色") && full.Prompt.Contains("只扣最上面一颗扣子")
                && full.Prompt.Contains("书房") && full.Prompt.Contains("收音机"), "missing note or extra image input");
            w.Active.DraftPlan = w.Active.DraftPlan.SelectMaterials([notes[1],notes[2]],true);
            var started = w.Begin(hand);
            var textOnly = started.Plan.Prepare(started.Prompt);
            Check(textOnly.Input == null && textOnly.Labels.Length == 0 && textOnly.Prompt.Contains("收音机")
                && !textOnly.Prompt.Contains("扣子") && !textOnly.Prompt.Contains("瞳孔")
                && textOnly.Prompt.EndsWith(hand) && started.Prompt == hand, "canceled text material leaked into request");
            w.Finish(started.Id,ImageState.Cancelled);
            store.Save(w);
            Check(store.Load().Active.Draft == hand, "canceling generation replaced the handwritten original");
            // A prior choice is inert until the author explicitly restores it.
            var state = JsonSerializer.SerializeToNode(w,JsonSerializerOptions.Web)!;
            state["sessions"]![0]!["previousMaterials"] = JsonSerializer.SerializeToNode(plan,JsonSerializerOptions.Web);
            var file = Path.Combine(root,"data","image-sessions.json");
            File.WriteAllText(file,state.ToJsonString());
            var reopened = store.Load();
            store.Save(reopened);
            var session = JsonSerializer.Deserialize<JsonElement>(File.ReadAllBytes(file)).GetProperty("sessions")[0];
            Check(session.TryGetProperty("previousMaterials",out var prior) && prior.GetProperty("materials").GetArrayLength()==5 &&
                !reopened.Active.DraftPlan.Prepare(hand).Prompt.Contains("红夹克"),"previous choices lost on reopen or accidentally submitted");
            var edit = new ImageSession { Id = Guid.NewGuid().ToString("N"), DraftPlan = plan, Draft = hand };
            edit.ApplyMaterials(trial);
            Check(edit.PreviousMaterials!.Materials.SequenceEqual(plan.Materials) && edit.Draft == hand &&
                edit.DraftPlan.Carry.Contains(red),"trial did not preserve previous selection");
            // An otherwise blank draft can be the only way back to a temporary,
            // unfiled material after the last selection was removed.
            var temporary = new ImageWorkspace();
            var blank = temporary.NewDraft();
            blank.ApplyMaterials(blank.DraftPlan.SelectMaterials([bob],true));
            store.Save(temporary);
            blank.ApplyMaterials(blank.DraftPlan.SelectMaterials([],true));
            Check(!blank.DraftPlan.HasContent && temporary.Library.Count==0,"not a blank standalone draft");
            store.Save(temporary);
            var next = temporary.NewDraft();
            Check(next!=blank && !WorkspaceHistoryPolicy.HasImageWork(next),"fresh draft polluted by a prior selection");
            store.Save(temporary);
            var reload = store.Load();
            var recover = reload.Sessions.Single(s=>s.Id==blank.Id);
            Check(reload.ActiveId==next.Id && WorkspaceHistoryPolicy.HasImageWork(recover) &&
                recover.PreviousMaterials!.Materials.SequenceEqual([bob]) && recover.DraftPlan.Materials.Length==0,
                "history lost the only copy of a removed temporary material on reopen");
            recover.PreviousMaterials = new() { Following=[bob] };
            Check(WorkspaceHistoryPolicy.HasImageWork(recover),"previous carry-only selection was hidden");
            recover.PreviousMaterials = new() { Following=[] };
            Check(!WorkspaceHistoryPolicy.HasImageWork(recover),"empty previous selection cluttered history");
            recover.Draft = hand;
            Check(WorkspaceHistoryPolicy.HasImageWork(recover),"ordinary text draft hidden");
            var local = new ImagePlan { Materials = [bob,red,pony], FocusId = red.Id,
                Canvas = new(bob.Id,side.Sha256), Area = new([[new(0,0),new(0,1),new(1,1)]]) };
            try
            {
                local.SelectMaterials([bob,red with { PersonId = pony.Id },pony],false).Prepare(hand);
                throw new Exception("local correction followed reassigned outfit to another person");
            }
            catch (InvalidDataException) { }
            var edits = new ImageWorkspace();
            var sleeve = edits.NewDraft();
            sleeve.DraftPlan = local;
            sleeve.ApplyMaterials(local.SelectMaterials([bob,pony],true));
            store.Save(edits);
            var acrossRestart = store.Load().Active;
            var removedCoat = acrossRestart.PreviousMaterials!.Materials.Single(m=>m.Id==red.Id);
            var unresolved = acrossRestart.DraftPlan;
            try
            {
                unresolved.SelectMaterials([bob,pony,removedCoat with { PersonId=pony.Id }],true).Prepare(hand);
                throw new Exception("removed then reassigned coat silently applied to the original sleeve after reopening");
            }
            catch (InvalidDataException) { }
            Check(unresolved.SelectMaterials([bob,pony,removedCoat],true).SelectedInputs().SequenceEqual([red]),
                "restoring the same wearer no longer works");
            acrossRestart.ApplyMaterials(unresolved.SelectMaterials([bob,pony,teal],true));
            try { acrossRestart.DraftPlan.Prepare(hand); throw new Exception("lost focus expanded into a whole-image request"); }
            catch (InvalidDataException) { }
            var changedCoat = acrossRestart.DraftPlan.SelectMaterials([bob,pony,teal,rain],true);
            Check(changedCoat.SelectedInputs().SequenceEqual([rain]) && changedCoat.Prepare(hand).Prompt.Contains("黄色雨衣") &&
                !changedCoat.Prepare(hand).Prompt.Contains("红夹克"),"another edit lost the original wearer or brought back old clothes");
            if (Environment.GetEnvironmentVariable("LOCAL_AI_SLEEVE") is { Length:>0 } saved)
            {
                var doc = JsonSerializer.Deserialize<ImageWorkspace>(File.ReadAllBytes(saved),JsonSerializerOptions.Web)!;
                var original = doc.Sessions.Single(s=>s.DraftPlan.FocusId?.StartsWith("6c212a")==true);
                var coat = original.DraftPlan.Materials.Single(m=>m.Id==original.DraftPlan.FocusId);
                var owner = original.DraftPlan.Materials.Single(m=>m.Id==coat.PersonId);
                var second = original.DraftPlan.Materials.Single(m=>m.Kind==MaterialKind.Person && m!=owner);
                var work = new ImageWorkspace();
                var current = work.NewDraft();
                current.DraftPlan = original.DraftPlan;
                current.ApplyMaterials(current.DraftPlan.SelectMaterials([owner,second],true));
                store.Save(work);
                var opened = store.Load().Active;
                var savedCoat = opened.PreviousMaterials!.Materials.Single(m=>m.Id==coat.Id);
                var change = new[] {owner,second,savedCoat with {PersonId=second.Id}};
                Check(opened.DraftPlan.ReassignsFocus(change),"actual coat lost the original owner");
                try { opened.DraftPlan.SelectMaterials(change,true).Prepare(hand); throw new Exception("moved actual sleeve sent"); }
                catch (InvalidDataException) { }
                Check(opened.DraftPlan.RestoreSelection(opened.PreviousMaterials!).SelectedInputs().Single()==coat,
                    "could not use original coat with original wearer");
                Console.WriteLine($"Reopened local selection {original.Id} / {coat.Id}, owner {owner.Id}, blocked move to {second.Id}");
            }
            var poses = new ImageWorkspace();
            var standing = poses.NewDraft();
            standing.DraftPlan = plan;
            standing.ApplyMaterials(plan.SelectMaterials([pony,teal],true));
            store.Save(poses);
            var editedPose = store.Load().Active;
            Check(editedPose.PreviousMaterials?.Direction?.Positions.SingleOrDefault() == plan.Direction!.Positions[0] &&
                editedPose.DraftPlan.Direction!.Positions.Single().Id==pony.Id,
                "dropping a person lost their handwritten place and gaze before undo");
            var revisedPosition = new ImagePosition(pony.Id,"甲板下方","远处的灯塔");
            var staged = editedPose.DraftPlan with { Direction=editedPose.DraftPlan.Direction! with {
                Camera="从上方同向俯看",Positions=[revisedPosition] } };
            var recovered = staged.RestoreSelection(editedPose.PreviousMaterials!);
            Check(recovered.Direction!.Camera=="从上方同向俯看" &&
                recovered.Direction.Positions.Single(p=>p.Id==pony.Id)==revisedPosition &&
                recovered.Direction.Positions.Single(p=>p.Id==bob.Id)==plan.Direction!.Positions[0] &&
                recovered.Materials.SequenceEqual(plan.Materials),
                "undo of removal overwrote a handwritten camera, gaze or material order");
            var noPosition = staged.RestoreSelection(editedPose.PreviousMaterials! with { Direction=null });
            Check(noPosition.Direction!.Positions.SequenceEqual([revisedPosition]),"invented a position for an unplaced character");
            var unrelated = editedPose.PreviousMaterials! with { Materials=[bob with { Id=roomId },pony] };
            Check(staged.RestoreSelection(unrelated).Direction!.Positions.SequenceEqual([revisedPosition]),
                "restored a position by matching a name");
            try { new ImagePlan { Materials = [bob with { Sha256 = "" }] }.Prepare(hand); throw new Exception("missing picture became text"); }
            catch (InvalidDataException) { }
        }
        finally { Directory.Delete(root,true); }
    }

    static void SharedPictureRules(ImageMaterial first, ImageMaterial second, ImageMaterial coat,
        ImageMaterial otherCoat, ImageMaterial angle)
    {
        const string text = "只参考手写内容，不取模特长相。\n红夹克是手写原文。";
        coat = coat with { Sha256=first.Sha256.ToUpperInvariant() };
        var plan = new ImagePlan { Materials=[otherCoat,coat,second,first] };
        var errors = new List<string>();
        void Expect(bool condition, string error) { if (!condition) errors.Add(error); }
        void CheckBoth(ImagePlan p, string[] order)
        {
            var prepared=p.Prepare(text);
            var rules=prepared.Prompt.Split("这一次：")[0];
            Expect(prepared.Input!.References.SequenceEqual(order) && prepared.Prompt.EndsWith(text)
                && rules.Contains("图1「") && rules.Contains("图2「") && rules.Contains("人物的脸")
                && rules.Contains(first.Name+"的服装") && rules.Contains(second.Name+"的服装")
                && !rules.Contains("只参考") && !rules.Contains("不取模特长相"),"shared portrait/outfit in "+p.Materials[0].Kind+" order");
        }
        CheckBoth(plan,[second.Sha256,first.Sha256]);
        CheckBoth(plan with { Materials=[..plan.Materials.Reverse()] },[first.Sha256,second.Sha256]);
        var twin=second with { Name=first.Name };
        var borrowed=plan with { Materials=[first,twin,coat with { PersonId=twin.Id }] };
        var shared=borrowed.Prepare("").Prompt.Split('\n');
        Expect(shared[0].StartsWith("图1「黑色短发（人物1）」") && shared[1].StartsWith("图2「黑色短发（人物2）」只参考")
            && shared[2].Contains("黑色短发（人物2）的服装") && shared[2].Contains("保留黑色短发（人物2）原有的身份")
            && !shared[2].Contains("不取模特长相"),"borrowed outfit changed the wrong namesake");
        var plain=plan.SelectMaterials([first],false).Prepare("");
        Expect(plain.Prompt=="图1「黑色短发」只参考人物的脸、发型、肤色与体型，穿着以单独指定的造型或新描述为准。"
            && plain.Input!.References.SequenceEqual([first.Sha256]),"removed or future materials affected a single portrait");
        var yellow=coat with { Name="黄雨衣",Sha256="",Description="系上纽扣" };
        var changed=plan.SelectMaterials([otherCoat,second,first,yellow],true).Prepare("");
        Expect(!changed.Prompt.Contains("红夹克") && changed.Prompt.Contains("黑色短发的造型「黄雨衣」：系上纽扣")
            && changed.Prompt.Contains("图2「黑色短发」只参考") && !changed.Prompt.Contains("不取模特长相")
            && changed.Input!.References.SequenceEqual([second.Sha256,first.Sha256]),"switching to a textual outfit changed the other role");
        var local=plan with { Canvas=new(first.Id,angle.Sha256), Area=new([[new(0,0),new(0,1),new(1,1)]]), FocusId=coat.Id };
        Expect(local.Prepare("").Prompt.EndsWith("图2「红夹克、深蓝长裤和白色球鞋」只参考黑色短发的服装、鞋履和配饰，不取模特长相。"),
            "unselected portrait affected a local outfit-only edit");
        var canvas=(local with { FocusId=null,CanvasOnly=true }).Prepare("");
        Expect(canvas.Input!.References.SequenceEqual([angle.Sha256]) && !canvas.Prompt.Contains("服装"),"canvas-only leaked a hidden role");
        foreach(var kind in new[] { MaterialKind.PersonView,MaterialKind.Scene,MaterialKind.Style,MaterialKind.Object,MaterialKind.Layout })
        {
            var item=angle with { Kind=kind, PersonId=kind==MaterialKind.PersonView ? first.Id : null };
            var same=(local with { FocusId=null,Materials=[item] }).Prepare("");
            Expect(same.Input!.References.SequenceEqual([angle.Sha256]) && same.Labels.Single()=="原画 / 侧身"
                && same.Prompt.Contains("图1「侧身」") && !same.Prompt.Contains("只参考") && !same.Prompt.Contains("不沿用")
                && !same.Prompt.Contains("忽略无关"),"canvas reused for "+kind);
        }
        var samePerson=angle with { Sha256=first.Sha256 };
        var scene=new ImageMaterial(Guid.NewGuid().ToString("N"),"码头",MaterialKind.Scene,first.Sha256);
        var style=new ImageMaterial(Guid.NewGuid().ToString("N"),"水彩",MaterialKind.Style,first.Sha256);
        var combined=new ImagePlan { Materials=[scene,samePerson,first,style] }.Prepare("");
        Expect(combined.Input!.References.SequenceEqual([first.Sha256]) && combined.Prompt.Contains("图1「码头」参考地点与环境")
            && combined.Prompt.Contains("图1「侧身」参考黑色短发的补充角度") && combined.Prompt.Contains("图1「水彩」参考画风")
            && !combined.Prompt.Contains("只参考") && !combined.Prompt.Contains("不沿用"),"four actual roles on one slot");
        var root=Directory.CreateTempSubdirectory("shared-picture-").FullName;
        try
        {
            var store=new ImageSessionStore(root);
            var w=new ImageWorkspace();
            w.NewDraft().DraftPlan=plan;
            var entry=w.Begin(text);
            var actual=plan.Prepare(text).Prompt;
            Expect(entry.Prompt==text && entry.SubmittedDescription==actual,"preview and submission disagree");
            entry.State=ImageState.Cancelled;
            store.Save(w);
            var reopened=store.Load();
            Expect(reopened.Active.SubmittedDescription==actual && reopened.Active.Prompt==text,"changed submitted description on reopen");
            const string historical="图1「造型」只参考服装，不取模特长相。";
            reopened.Active.SubmittedDescription=historical;
            var legacy=reopened.NewDraft();
            legacy.Plan=plan;
            legacy.Prompt=text;
            legacy.State=ImageState.Cancelled;
            store.Save(reopened);
            var saved=store.Load();
            Expect(saved.Sessions.Single(x=>x.Id==entry.Id).SubmittedDescription==historical
                && saved.Active.SubmittedDescription==null,"rewrote a historic or missing description");
        }
        finally { Directory.Delete(root,true); }
        Check(errors.Count==0,"image reference roles: "+string.Join(", ",errors));
    }
}
