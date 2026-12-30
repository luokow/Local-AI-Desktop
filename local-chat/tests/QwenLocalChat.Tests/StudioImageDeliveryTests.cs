using QwenLocalChat.Core;

internal static class StudioImageDeliveryTests
{
    private static void Check(bool ok,string message)
    {
        if (!ok) throw new Exception(message);
    }

    public static void Run()
    {
        if (Environment.GetEnvironmentVariable("LOCAL_AI_STORY06") is { Length: >0 } root)
        {
            var book = new CreativeStudioStore(root).Load();
            var work = new ImageSessionStore(root).Load();
            var trip = book.Trips.Single(t => t.Source.Area == StudioArea.Chat && t.Destination == StudioArea.Image);
            Check(work.Select(trip.TargetSession),"missing original selected passage");
            var draft = work.Active;
            Check(draft.ChatSource?.Excerpt == "海边站台，马尾女孩和短发女孩坐在长椅上读信。","wrong selected text");
            var before = draft.Draft;
            var review = StudioImageDraft.Review(trip,draft) ?? throw new Exception("missing old draft review");
            Check(review.Exact && draft.Draft == before,"preview may not mutate draft");
            work.ApplyStudioReview(review,review.Proposed);
            Verify(draft);
            var fresh = StudioImageDraft.Create(trip.Source,trip.Picks,trip.Instruction);
            Check(fresh.Text == draft.Draft && fresh.Materials.SequenceEqual(draft.DraftPlan.Materials),"old/new divergence");
            work.RevertStudioReview(draft.Id);
            Check(draft.Draft == before,"undo");
            Console.WriteLine("story06 original, replacement, deselection and undo verified");
        }
        {
            VerifyWrittenText();
            VerifyTextOnly();
            VerifyLegacyInputs();
        }
    }

    private static void VerifyLegacyInputs()
    {
        var studio=new CreativeStudio();
        var title=studio.NewWork("末班渡船");
        var passage=new ChatReference("book",title.Name,1,"reply","assistant","她们上船读信。",new string('f',64),"raw");
        var source=CreativePiece.FromPassage(passage);
        var face=new CreativePiece(StudioArea.Image,"library","p","v","照",Picture:new string('a',64));
        var one=studio.Keep(title.Id,StudioKind.Person,"短发",face);
        var two=studio.Keep(title.Id,StudioKind.Person,"马尾",face with { Picture=new string('b',64) });
        var red=studio.Keep(title.Id,StudioKind.Outfit,"红夹克",face,one.Id);
        var teal=studio.Keep(title.Id,StudioKind.Outfit,"青色长风衣和棕色短靴",two.Source,two.Id);
        var draft=new ImageWorkspace().NewDraft();
        draft.ChatSource=passage;
        var trip=studio.Send(source,StudioArea.Image,draft.Frame,title.Id,[one.Id,two.Id,red.Id,teal.Id],
            instruction:"从肩后俯拍，两人都能看清信。");
        var input=StudioImageDraft.Create(source,trip.Picks,trip.Instruction);
        draft.Draft=input.Text;
        draft.DraftPlan=new() { Materials=input.Materials };
        Verify(draft);
        var old=trip with { StructuredImage=false };
        var note=studio.WriteNote(title.Id,StudioKind.Outfit,"黄雨衣","长袖",one.Id);
        var conflict=old with { Picks=[..old.Picks,note] };
        draft.Draft="她们上船读信。\n人物 · 短发\n人物 · 马尾\n造型 · 短发 / 红夹克\n造型 · 马尾 / 青色长风衣和棕色短靴\n造型 · 短发 / 黄雨衣  长袖\n"+trip.Instruction;
        var check=StudioImageDraft.Review(conflict,draft)!;
        Check(!check.Exact && check.Proposed==draft.Draft && check.AfterPlan==draft.DraftPlan,
            "ambiguous historical outfits must not silently resolve to the first item");
        draft.Draft="手改\n人物 · 短发\n我要另写造型。";
        var edited=StudioImageDraft.Review(old with { Picks=[one,note] },draft)!;
        Check(!edited.Exact && edited.AfterPlan==draft.DraftPlan && edited.Proposed==draft.Draft,
            "removed text-only instruction was silently restored");
        draft.Draft="她们上船读信。\n人物 · 短发\n造型 · 短发 / 黄雨衣  长袖\n"+trip.Instruction;
        draft.DraftPlan=new() { Materials=[input.Materials[0]] };
        var clean=StudioImageDraft.Review(old with { Picks=[one,note] },draft)!;
        Check(clean.Exact && clean.AfterPlan.Materials[1].TextOnly && clean.Proposed==input.Text,
            "confirmed old text material was lost");
    }

    private static void VerifyTextOnly()
    {
        var origin = new CreativePiece(StudioArea.Chat,"A","text","v","A","收音机放在窗边。");
        var studio = new CreativeStudio();
        var work = studio.NewWork("书房");
        var room = studio.Keep(work.Id,StudioKind.Place,"书房",origin with { Text="只有一扇木窗" });
        var radio = studio.Keep(work.Id,StudioKind.Prop,"收音机",origin with { Picture=new string('a',64),Text="铜色旋钮" });
        var draft = StudioImageDraft.Create(origin,[room,radio],"天快黑了。");
        Check(draft.Text == "收音机放在窗边。\n天快黑了。" && draft.Materials.Length == 2,"text scope");
        var plan = new ImagePlan { Materials = draft.Materials };
        var image = plan.Prepare(draft.Text);
        Check(image.Input?.References.Length == 1 && image.Prompt.Split("只有一扇木窗").Length == 2 &&
            image.Prompt.Split("铜色旋钮").Length == 2,"picture notes and text-only input");
        var alone = plan.SelectMaterials([draft.Materials[0]],true).Prepare(draft.Text);
        Check(alone.Input == null && !alone.Prompt.Contains("铜色旋钮") && alone.Prompt.Contains(origin.Text),"deselect photo");
        var photo = plan.SelectMaterials([draft.Materials[1]],true).Prepare(draft.Text);
        Check(photo.Input?.References.Length == 1 && !photo.Prompt.Contains("木窗"),"deselect written notes");
        var empty = plan.SelectMaterials([],true).Prepare(draft.Text);
        Check(empty.Prompt == draft.Text && empty.Input == null,"deselect all");
    }

    private static void VerifyWrittenText()
    {
        var author = new CreativePiece(StudioArea.Chat,"source","passage","v1","同名","造型 · 红夹克\n她说今天穿红夹克。");
        var book = new CreativeStudio();
        var work = book.NewWork("渡船");
        var other = book.NewWork("渡船");
        var picture = new CreativePiece(StudioArea.Image,"library","m","version","照", Picture:new string('a',64));
        var woman = book.Keep(work.Id,StudioKind.Person,"晴",picture);
        var partner = book.Keep(work.Id,StudioKind.Person,"晴",picture with { Picture=new string('b',64) });
        var red = book.Keep(work.Id,StudioKind.Outfit,"红夹克",picture,woman.Id);
        var blue = book.Keep(work.Id,StudioKind.Outfit,"青长外套",picture,partner.Id);
        var yellow = book.Keep(work.Id,StudioKind.Outfit,"黄雨衣",picture,woman.Id);
        var workspace = new ImageWorkspace();
        var item = workspace.NewDraft();
        var sent = book.Send(author,StudioArea.Image,item.Frame,work.Id,[woman.Id,partner.Id,red.Id,blue.Id],instruction:"互换左右");
        var draft = StudioImageDraft.Create(author,sent.Picks,sent.Instruction);
        Check(draft.Text == author.Text + "\n互换左右" && draft.Materials[3].PersonId == partner.Id,"handwriting and same-name pairing");
        var changed = ImagePlan.AddTo(draft.Materials,[new(yellow.Id,yellow.Name,MaterialKind.Outfit,picture.Picture!,woman.Id)]);
        Check(changed.Contains(draft.Materials[3]) && changed.All(m => m.Id != red.Id),"owner-specific change");
        try { StudioImageDraft.Create(author,[woman,red,yellow],""); throw new Exception("conflicting looks"); }
        catch (InvalidDataException) {}
        var old = sent with { StructuredImage=false };
        item.Draft = author.Text + "\n人物 · 晴\n人物 · 晴\n造型 · 晴 / 红夹克\n造型 · 晴 / 青长外套\n互换左右";
        item.DraftPlan = new() { Materials=changed };
        Check(StudioImageDraft.Review(sent,item) == null && StudioImageDraft.Review(old with { TargetSession=other.Id },item) == null,
            "matching words in another source must not trigger a rewrite");
        var unedited = StudioImageDraft.Review(old,item)!;
        Check(unedited.Exact && unedited.Proposed == draft.Text && unedited.AfterPlan.Materials.SequenceEqual(changed),
            "do not restore removed photo or remove quoted text");
        item.Draft += "\n人物 · 晴\n额外手写";
        var edited = StudioImageDraft.Review(old,item)!;
        Check(!edited.Exact && edited.Proposed == item.Draft,"manual conflict requires explicit editing");
        try { workspace.ApplyStudioReview(unedited,""); throw new Exception("stale preview"); }
        catch (InvalidOperationException) {}
        var saved = item.Draft;
        workspace.ApplyStudioReview(edited,draft.Text + "\n人物 · 晴\n额外手写");
        var temp = Directory.CreateTempSubdirectory("studio-review-");
        try
        {
            var store = new ImageSessionStore(temp.FullName);
            store.Save(workspace);
            workspace = store.Load();
            var clean = workspace.Active.Draft;
            workspace.Active.Draft += "保留";
            Check(!workspace.CanRevertStudioReview(workspace.Active),"overwriting later edit");
            workspace.Active.Draft = clean;
            workspace.RevertStudioReview(item.Id);
            Check(workspace.Active.Draft == saved && workspace.Active.DraftPlan.Materials.SequenceEqual(changed),"persistent undo");
        }
        finally { temp.Delete(true); }
    }

    private static void Verify(ImageSession draft)
    {
        var red = draft.DraftPlan.Materials.Single(m => m.Name.Contains("红夹克"));
        var yellow = red with { Id = Guid.NewGuid().ToString("N"), Name = "黄色雨衣", Sha256 = new string('c',64) };
        var kept = draft.DraftPlan.Materials.Where(m => m.Id != red.Id).ToArray();
        var prompts = new List<string>();
        foreach (var selection in new[] { draft.DraftPlan.Materials, kept, kept.Append(yellow).ToArray() })
        {
            var workspace = new ImageWorkspace();
            var item = workspace.NewDraft();
            item.ChatSource = draft.ChatSource;
            item.DraftPlan = draft.DraftPlan.SelectMaterials(selection,true);
            var run = workspace.Begin(draft.Draft);
            var prepared = run.Plan.Prepare(run.Prompt);
            prompts.Add(prepared.Prompt);
            Console.WriteLine(prepared.Prompt);
            Check(prepared.Input?.References.Length == (selection.Contains(yellow) ? 3 : 2),"reference count");
        }
        Check(prompts[0].Split("红夹克").Length == 2 && !prompts[1].Contains("红夹克") &&
            !prompts[2].Contains("红夹克") && prompts[2].Contains("黄色雨衣") && prompts.All(p =>
            p.Contains("青色长风衣和棕色短靴") && p.Contains("从肩后俯拍，两人都能看清信。") && p.Contains(draft.ChatSource!.Excerpt)),
            "duplicate, removed or superseded clothing in prepared generation request");
    }
}
