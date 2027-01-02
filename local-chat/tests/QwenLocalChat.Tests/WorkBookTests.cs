using QwenLocalChat.Core;
using System.Text;

internal static class WorkBookTests
{
    private static void Check(bool ok,string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private static void Reject(Action action,string message)
    {
        try { action(); } catch (InvalidOperationException) { return; }
        throw new InvalidOperationException(message);
    }

    public static void Story() => WithFolder(folder=>
    {
        var studio=new CreativeStudio();
        var other=studio.NewWork("渡船");
        var foreign=studio.WriteNote(other.Id,StudioKind.Person,"船长","另一本书");
        var work=studio.NewWork("渡船");
        work.Chapters.AddRange(new ChapterImport("船.txt","第一章 清早\n只见一人。\n第二章 雨\n披斗篷。披斗篷。\n第三章 结局\n甲结局").Split());
        var first=work.Chapters[0];
        var middle=work.Chapters[1];
        var last=work.Chapters[2];
        var ending=work.NewVersion(last.Id,"第三章 结局\n乙结局手改");
        work.Configure(first.Id,true,null,[]);
        work.Configure(middle.Id,true,first.Id,[]);
        work.Configure(last.Id,true,middle.Id,[]);
        work.Configure(ending.Id,true,middle.Id,[]);
        Check(work.Chapters.Single(x=>x.Id==last.Id) is { Final:false } saved && saved.Text.EndsWith("甲结局")
            && work.Chapters.Single(c=>c.Id==ending.Id).Final,"One final per chapter, earlier original retained");
        Reject(()=>work.Configure(first.Id,false,ending.Id,[]),"Future chapter linked backwards");
        Reject(()=>work.Configure(ending.Id,true,last.Id,[]),"Same-chapter alternative was linked");
        Reject(()=>work.Configure(middle.Id,true,first.Id,[new(foreign.Id,1)]),"Another work supplied the card");
        var selection=work.Excerpt(middle.Id,10,3);
        Check(selection.Text=="披斗篷" && studio.ChapterSource(selection)?.Start==10 &&
            studio.ChapterSource(selection with {Text="改错了"})==null,"The second occurrence must be recoverable");
        var outfit=studio.Keep(work.Id,StudioKind.Outfit,"雨衣",selection);
        Reject(()=>work.Configure(ending.Id,true,middle.Id,[new(outfit.Id,1)]),"Chapter 2 outfit used in 3");
        Reject(()=>work.Configure(first.Id,true,null,[new(outfit.Id,1)]),"Future costume reached opening");
        var person=studio.WriteNote(work.Id,StudioKind.Person,"船长","旧名");
        var revised=studio.Revise(work.Id,person,"船长",new("手改甲",Voice:"低声",Trial:"不要带试验"));
        work.Configure(middle.Id,true,first.Id,[new(outfit.Id,1),new(person.Id,2)]);
        studio.Revise(work.Id,revised,"船长",new("手改乙"));
        var store=new CreativeStudioStore(folder);
        store.Save(studio);
        var loaded=store.Load();
        work=loaded.Works.Single(w=>w.Id==work.Id);
        Check(work.Chapters.Single(c=>c.Id==ending.Id).AsEditor().Text=="第三章 结局\n乙结局手改",
            "Saved trial must reopen in the existing manuscript editor");
        Check(work.CardUses(person.Id).Single()==(middle.Id,2),"Show the old pinned revision after reopen");
        var chat=ConversationSession.Create();
        chat.History.AddRange([new("user","写结局"),new("assistant","未来剧透")]);
        chat.DraftInput="未发送";
        var opening=work.Prepare(first.Id).ForLocalChat(chat,"倒写第一章",1024);
        var request=opening.FitBookAsync(new LiteralPromptTokens(_=>100),new(),default).GetAwaiter().GetResult();
        var text=string.Join("\n",request.Messages.Select(m=>m.Content));
        Check(text.Contains("只见一人") && !text.Contains("结局") && !text.Contains("剧透") && !text.Contains("披斗篷")
            && !text.Contains("未发送") && request.Messages.Count==2,"Future text reached the model");
        Check(opening.RequestHistory.Count==2 && opening.Api==null && !opening.UseMemos && !opening.RestoreInputOnCancel
            && chat.DraftInput=="未发送","Branch history and draft are independent from chapter context");
        Reject(()=>opening.FitBookAsync(new LiteralPromptTokens(_=>99000),new(),default).GetAwaiter().GetResult(),"Context overflow");
        var proof=AnswerEvidence.Capture(request.Messages,opening.EvidenceSources,null,"explicit",chat.History);
        Check(proof.Items.Single().Id==work.Id+"/"+first.Id && proof.PriorTurns==null,"Evidence must point at the selected draft");
        Check(CreativeInput.ForChat(chat,"什么是光合作用？")==null,"Changed the ordinary short question");
        var second=work.Prepare(middle.Id);
        Check(second.Instruction.Contains("只见一人") && second.Instruction.Contains("手改甲")
            && second.Instruction.Contains("低声") && !second.Instruction.Contains("旧名")
            && !second.Instruction.Contains("手改乙") && !second.Instruction.Contains("不要带试验"),"Pinned card and editor precedence");
        var final=work.Prepare(ending.Id);
        Check(final.Sources.Count==2 && final.Instruction.Contains("乙结局手改") && !final.Instruction.Contains("甲结局")
            && !final.Instruction.Contains("手改乙") && !final.Instruction.Contains("只见一人"),"Explicit predecessor and version only");
        chat.ApiScopeId="A";
        Reject(()=>second.ForLocalChat(chat,"续写",1024),"Local-only chapter sent to A");
        chat.ApiScopeId="B";
        Reject(()=>second.ForLocalChat(chat,"续写",1024),"Switched route received chapter");
        work.Configure(middle.Id,false,first.Id,[]);
        Reject(()=>work.Prepare(ending.Id),"Demoted predecessor silently reused or substituted");
        var stale=store.Load();
        store.Save(loaded);
        Reject(()=>store.Save(stale),"Overwrote a newer revision");
        Check(store.Load().Works.Single(x=>x.Id==other.Id).Items.Single().Latest.Source.Text=="另一本书","Namesake changed");
        Console.WriteLine("Pinned v2 vs v3, explicit predecessor, reverse writing, invalid scopes, stale writes and local-only model input verified");
    });

    public static void Selection()
    {
        var studio=new CreativeStudio();
        var work=studio.NewWork("选段");
        work.Chapters.AddRange(new ChapterImport("卷.txt","第三章\r\n披风\r\n🔶披风\r\n结束").Split());
        var chapter=work.Chapters.Single();
        var piece=work.DisplayExcerpt(chapter.Id,9,2);
        Check(piece.Text=="披风" && studio.ChapterSource(piece)?.Start==11,
            "WinUI normalized CRLF offsets must locate the second occurrence after the emoji");
        Reject(()=>work.DisplayExcerpt(chapter.Id,8,2),"Split a surrogate pair");
        Check(work.DisplayExcerpt(chapter.Id,4,2).Text=="披风","First occurrence is still usable");
        Check(work.DisplayExcerpt(chapter.Id,4,7).Text=="披风\r\n🔶披风","Mixed selection must keep raw line breaks");
        Reject(()=>work.DisplayExcerpt(chapter.Id,11,9),"Stale selection outside body");
        var card=studio.Keep(work.Id,StudioKind.Setting,"颜色",piece);
        Check(work.CanUse(chapter,card) && !work.CanUse(chapter,card with { Source=piece with { Text="错位" } }),
            "Altered source must not be treated as the saved occurrence");
    }

    public static void Branch()
    {
        var sessions=new ConversationSessionWorkspace();
        var chat=sessions.EnsureBootstrap();
        chat.History=[new("user","选结局"){TurnId="a"},new("assistant","上船"){TurnId="a"},
                      new("user","另一个呢"){TurnId="b"},new("assistant","留下"){TurnId="b"}];
        chat.Transcript=[new("你","选结局"){TurnId="a"},new("AI","上船"){TurnId="a"},
                         new("你","另一个呢"){TurnId="b"},new("AI","留下"){TurnId="b"}];
        chat.DraftInput="草稿不动";
        var original=ChatReference.From(chat,3,"留下","raw");
        var draft=ChatManuscript.Empty.Append(original);
        chat.Manuscript=draft.Revise(0,"留下",[new ChatTextChange(0,"留下","留下等船")]);
        var before=ConversationEdit.CaptureRollback(chat);
        Check(ConversationEdit.TryPrepareRegenerate(chat.History,chat.Transcript,"选结局",0,"让她走",out var prepared,out _,turnId:"a")
            && prepared!=null && prepared.History.Count==0,"Rewrite from the first turn");
        chat.History=[];
        chat.Transcript=[];
        ConversationEdit.RestoreRollback(chat,before);
        Check(chat.History[^1].Content=="留下" && original.Resolve([chat])?.Text=="留下","Failed edit rollback");
        sessions.KeepPreviousBranch(chat,before,"修改前");
        chat.History=[new("user","让她走"),new("assistant","出发")];
        var prior=sessions.Sessions.Single(c=>c.Id!=chat.Id);
        Check(prior.History[^1].Content=="留下" && prior.Transcript[^1].Text=="留下" &&
            prior.MemosSessionId!=chat.MemosSessionId && prior.Manuscript==null &&
            chat.Manuscript.Text=="留下等船" && chat.Manuscript.Undo().Text=="留下" && chat.DraftInput=="草稿不动",
            "Alternate branch must not take the current draft or MemOS identity");
    }

    private const string First="\r\n  第一章 出港  \r\n\r\n  跳上船。\n\n";
    private const string Second="## 第 2 章  风\n\n~~~\n# 不是标题\n第三章  伪标题\n~~~\n\r\n";
    private const string Last="第十章 结局\r留下。  ";

    private static void WithFolder(Action<string> test)
    {
        var folder=Path.Combine(Path.GetTempPath(),"LocalAI-Chapters-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(folder);
        try { test(folder); }
        finally
        {
            // Only the synthetic files created under this test's unique directory.
            foreach (var path in Directory.GetFiles(folder)) File.Delete(path);
            var data=Path.Combine(folder,"data");
            if (Directory.Exists(data))
            {
                foreach (var path in Directory.GetFiles(data)) File.Delete(path);
                Directory.Delete(data);
            }
            Directory.Delete(folder);
        }
    }

    public static void Import() => WithFolder(folder=>
    {
        var original=First+Second+Last;
        var path=Path.Combine(folder,"原稿.md");
        File.WriteAllText(path,original,new UTF8Encoding(true));
        var input=File.ReadAllBytes(path);
        var proposal=ChapterImport.Read(path);
        var studio=new CreativeStudio();
        var work=studio.NewWork("渡船");
        var parts=proposal.Split();
        Check(work.Chapters.Count==0 && parts.Count==3,"Preview must not commit, split code or lose headings.");
        Check(parts.Select(x=>x.Number).SequenceEqual([1,2,10]),"Chinese and Markdown chapter numbers");
        Check(parts.Select(x=>x.Text).SequenceEqual([First,Second,Last]),"Mixed line endings and indentation");
        Check(proposal.Split(false).Single().Text==original,"Import as a single unedited draft");
        work.Chapters.AddRange(parts);
        var ids=parts.Select(x=>x.Id).ToArray();
        Check(work.Assemble(ids)==original,"The original line endings and blank lines must survive assembly.");
        var order=new[]{ids[2],ids[1],ids[0]};
        Reject(()=>work.Arrange([ids[0],ids[0],ids[2]],ids),"Duplicated identities accepted");
        Reject(()=>work.Arrange(order,["foreign"]),"Foreign selection accepted");
        work.Arrange(order,[ids[0],ids[2]]);
        var store=new CreativeStudioStore(folder);
        store.Save(studio);
        var again=store.Load().Works.Single();
        var assembled=again.Assemble(again.Chapters.Where(c=>c.Include).Select(c=>c.Id));
        Check(assembled==Last+First,"Reorder and exclude by stable id across reopen");
        var export=Path.Combine(folder,"导出.md");
        ChapterImport.ExportAsync(export,assembled).GetAwaiter().GetResult();
        Check(File.ReadAllText(export)==Last+First,"The exported file must have only the chosen bodies.");
        Reject(()=>ChapterImport.ExportAsync(path,"覆盖").GetAwaiter().GetResult(),"Source overwritten");
        var reserved = Path.Combine(folder,"预留.md");
        var opened = DateTime.UtcNow.AddSeconds(-1);
        File.WriteAllBytes(reserved, []);
        try { ChapterImport.ExportAsync(reserved,"误改",DateTime.UtcNow.AddMinutes(1)).GetAwaiter().GetResult(); throw new Exception("old empty file overwritten"); }
        catch (IOException) { }
        Check(File.ReadAllBytes(reserved).Length==0,"old empty file changed");
        ChapterImport.ExportAsync(reserved,assembled,opened).GetAwaiter().GetResult();
        Check(File.ReadAllText(reserved)==assembled,"picker slot not filled");
        try { ChapterImport.ExportAsync(reserved,"误改",opened).GetAwaiter().GetResult(); throw new Exception("saved file overwritten"); }
        catch (IOException) { }
        Check(File.ReadAllText(reserved)==assembled,"collision changed existing output");
        Check(input.SequenceEqual(File.ReadAllBytes(path)),"Input bytes changed");
        var longText="前言\r\n第一章\n"+new string('长',130000)+"\n\n第二章 最后\n尾字";
        var txt=Path.Combine(folder,"稿.txt");
        File.WriteAllText(txt,longText,Encoding.Unicode);
        var large=ChapterImport.Read(txt).Split();
        Check(large.Count==3 && string.Concat(large.Select(x=>x.Text))==longText,"Long UTF-16 manuscript truncated");
        File.WriteAllBytes(txt,[0xff,0x32]);
        try { ChapterImport.Read(txt); throw new Exception("Bad encoding accepted"); }
        catch (InvalidDataException) { }
        Console.WriteLine("3 chapters, 1/2/10, mixed CRLF+LF+CR, subset 10/1, UTF-16 > 120k and collision verified");
    });
}
