using System.Text.Json.Nodes;
using QwenLocalChat.Core;

internal static class ChatProgressTests
{
    private static void Check(bool pass, string why)
    {
        if (!pass) throw new InvalidOperationException(why);
    }

    public static void RoundTrip()
    {
        var path=Path.Combine(Path.GetTempPath(), $"chat-progress-{Guid.NewGuid():N}.json");
        try
        {
            const string before="""
                {"version":1,"activeId":"A","sessions":[
                {"id":"A","title":"同名","systemInstruction":"保留简短回答","taskProgress":{
                    "goal":"只讨论对话","done":"前三个阶段","confirmed":"选段引用",
                    "paused":"虚拟机","next":"核对报价","mode":"once"}},
                {"id":"B","title":"同名","draftInput":"独立草稿"}]}
                """;
            File.WriteAllText(path,before);
            var store=new ConversationSessionStore(path);
            var ws=new ConversationSessionWorkspace();
            Check(store.LoadInto(ws).Restored,"load earlier chat");
            store.Save(ws);
            var records=JsonNode.Parse(File.ReadAllText(path))!["sessions"]!.AsArray();
            var a=records.Single(s=>s!["id"]!.ToString()=="A")!;
            var b=records.Single(s=>s!["id"]!.ToString()=="B")!;
            Check(a["taskProgress"]?["next"]?.ToString()=="核对报价","下一步没有随本会话保存");
            Check(a["taskProgress"]?["mode"]?.ToString()=="once" && b["taskProgress"] is null
                && b["draftInput"]!.ToString()=="独立草稿","unrelated chat or one-off mode");
            Check(WorkspaceHistoryPolicy.HasConversationContent(ws.Active) && ws.Active.History.Count==0
                && ws.Active.SystemInstruction=="保留简短回答","progress-only sessions must be retrievable");
        }
        finally { File.Delete(path); }
    }

    public static void Continue()
    {
        var story=ConversationSession.Create();
        const string initial="《潮线以下》定稿设定：守闸人的本名叶迢，左耳失聪。她只用一枚白瓷纽扣开闸。警报是三短一长，闸门一开城里所有钟会倒走一分钟。";
        story.Transcript=[new("你",initial){TurnId="a"},new("AI","收到。"){TurnId="a"}];
        var original=story.TaskProgress=new ChatProgress(Confirmed:initial,Next:"写开闸").Seal(story);
        story.Transcript.Add(new("你","改一下，守闸人现在用青铜顶针开闸，白瓷纽扣这个方案废弃。其他设定全部保留。"){TurnId="b"});
        var current=ChatProgress.ResumeContext(story,"继续") ?? original;
        Check(current.Confirmed.Contains("青铜顶针") && !current.ResumeRequest("继续").Contains("白瓷纽扣"),
              "a later explicit change should not be undone by the saved checkpoint");
        story.Transcript.Add(new("你","改一下，守闸人现在改用银哨开闸，其他设定全部保留。"){TurnId="c"});
        story.Transcript.Add(new("AI","改用皮绳开闸，其余不变。"));
        story.Transcript.Add(new("你","改一下，巡夜人现在改用金钥匙开闸，其他设定全部保留。"));
        story.Transcript.Add(new("你","如果改用铁锤开闸呢？"));
        story.Transcript.Add(new("你","仅这次改用竹筒开闸，其余不变。"));
        for (int i=0;i<55;i++) story.Transcript.Add(new("你","另写港口街景。"));
        var latest=ChatProgress.ResumeContext(story,"接着写开闸这场戏。") ?? original;
        Check(latest.Confirmed=="《潮线以下》定稿设定：守闸人的本名叶迢，左耳失聪。她只用银哨开闸。警报是三短一长，闸门一开城里所有钟会倒走一分钟。",
              "an unrelated user, assistant, hypothetical or one-off must not undo the latest change: "+latest.Confirmed);
        Check(story.TaskProgress==original && !original.NeedsReview(story),"a request must not replace a manual choice or force review");
        story.TaskProgress=original with {Mode="pause"};
        Check(ChatProgress.ResumeContext(story,"继续") is not {InUse:true},"paused checkpoint resumed");
        var chat=ConversationSession.Create();
        chat.SystemInstruction="回答简短";
        chat.TaskProgress=new ChatProgress("只讨论对话","第一至第三阶段","选段原则","虚拟机和鼠标专项","核对后文更正");
        for (int i=0;i<41;i++)
        {
            chat.History.Add(new("user",i==0 ? "不该幸存的旧话":"问题 "+i));
            chat.History.Add(new("assistant","回答 "+i));
        }
        var keep=chat.TaskProgress;
        var resumed=keep.ResumeRequest("继续");
        Check(resumed.Contains("核对后文更正") && resumed.Contains("只讨论对话") && resumed.EndsWith("继续"),
            "the model must see the task adjacent to a short continuation");
        Check(keep.ResumeRequest("到哪了").Contains("只汇报") && keep.ResumeRequest("今天下雨吗？")=="今天下雨吗？"
            && (keep with {Mode="once"}).ResumeRequest("继续")=="继续","a status question must not execute the next step");
        var fitted=ConversationContext.BuildAsync(chat.History,"继续",new LiteralPromptTokens(t=>t.Count*10),
            systemInstruction:keep.Apply(chat.SystemInstruction)).GetAwaiter().GetResult();
        var first=fitted.Messages[0];
        Check(first.Role=="system" && fitted.Messages.Count==82 && fitted.Messages[^1].Content=="继续"
            && fitted.Messages.All(t=>!t.Content.Contains("不该幸存的旧话")),"control did not cross 40 rounds");
        Check(new[]{"回答简短","只讨论对话","第一至第三阶段","选段原则","虚拟机和鼠标专项","核对后文更正"}
            .All(first.Content.Contains),"progress dropped beyond the window");
        Check(chat.SystemInstruction=="回答简短" && chat.History.All(m=>!m.Content.Contains("只讨论对话")),
            "cannot mutate system instructions or turn history");
        foreach(var mode in new[]{"pause","once"})
            Check((keep with {Mode=mode}).Apply("保留")=="保留","skip or pause ignored");
        Check(keep.AfterSuccess().Mode=="use"
            && (keep with {Mode="pause"}).AfterSuccess().Mode=="pause"
            && (keep with {Mode="once"}).AfterSuccess().Mode=="use","one-shot consumed as permanent");
    }

    public static void StatusAndResume()
    {
        const string next="给家委会写一封邀请函，告诉大家地点。只给信件正文。";
        var saved=new ChatProgress("准备学校义卖","收齐人数","西楼","安排车辆",next);
        var status=saved.ResumeRequest("接下来到哪了");
        Check(status.Contains("邀请函") && status.Contains("西楼") && !status.Contains("只给信件正文"),
            "A progress question inherited the invitation's delivery format: "+status);
        Check(saved.ResumeRequest("继续").Contains(next) && saved.Next==next,
            "Asking for status changed the saved or resumed assignment");
        const string quoted="核对“仅返回正文，不要解释”的原话";
        var other=saved with { Goal="复查合同，不要附加说明。", Next=quoted+"，只给王老师三份，单价 12.50 元；只输出 JSON，不要解释。" };
        var update=other.ResumeRequest("进度如何？");
        Check(update.Contains(quoted) && update.Contains("只给王老师三份") && update.Contains("12.50 元")
            && !update.Contains("只输出 JSON") && !update.Contains("不要附加说明") && !update.Contains("JSON，不要解释"),
            "Quoted content, recipients and numbers must survive while standalone formatting is excluded: "+update);
        Check(other.ResumeRequest("现在继续").Contains(other.Next) && other.Apply("").Contains(other.Goal),
            "A normal continuation must retain all formatting requirements");
        var shortCheck=other.ResumeRequest("现在进度怎么样了？");
        Check(shortCheck.Contains("核对") && !shortCheck.Contains("只输出 JSON")
            && !other.Apply("不加称呼", "现在进度怎么样了？").Contains("只输出 JSON"),
            "A common short progress question failed to get the status-only view");
        const string mixed="告诉我进度后，继续写完";
        Check(other.ResumeRequest(mixed)==mixed && other.Apply("", mixed).Contains(other.Next)
            && other.Apply("", "进度表继续按原来的格式写").Contains(other.Next),
            "A request that includes actual work must not be reduced to a status check");
        const string realWork="只给信件正文加粗，核对标题后存档";
        Check((saved with {Next=realWork}).ResumeRequest("到哪了").Contains(realWork),
            "An editing instruction that mentions body text is still part of the job");
        Check((saved with {Mode="pause"}).ResumeRequest("进度如何")=="进度如何"
            && saved.ResumeRequest("把进度表改成两栏")=="把进度表改成两栏",
            "Only a status request with an active checkpoint may be rewritten");
    }

    private static void SelectionDoesNotBecomeProgress()
    {
        const string next="让阿榆带着手表走进山谷";
        const string request="把南厅改成北厅，其余不变。下一步："+next+"。";
        foreach (var kind in new[] { "current", "receipt-only", "ordinary" })
        {
            var workspace=new ConversationSessionWorkspace();
            var session=workspace.EnsureBootstrap();
            session.ApiScopeId="A";
            var marked=kind=="current";
            session.History=[
                new("user",request) { TurnId="one",ApiScopeId="A",ChapterSelection=marked },
                new("assistant","好。") { TurnId="one",ApiScopeId="A",ChapterSelection=marked,
                    Evidence=kind=="receipt-only" ? new("explicit",[new("book","a/third","只发这段。")]) : null }];
            session.Transcript=[new("你",request){TurnId="one"},new("AI","好。"){TurnId="one"}];
            var local=workspace.CreateContinuation(session.Id,"另开本机分支",_=>{},()=>{});
            var ordinary=kind=="ordinary";
            var view=ChatProgress.ResumeContext(local,"继续");
            Check(local.ApiScopeId==null && (ordinary ? view?.Next==next :
                ChapterHistory.Recent(local.History).Count==0 && view==null && ChatProgress.Suggest(local).IsEmpty),
                "Unexpected automatic progress after branching from "+kind+": "+view?.Next);
            var saved=new ChatProgress(Confirmed:"周五在南厅开会，带清单。",Next:"去渡口");
            local.TaskProgress=saved;
            var confirmed=ordinary ? "周五在北厅开会，带清单。" : saved.Confirmed;
            Check(ChatProgress.ResumeContext(local,"继续") is { Next:"去渡口" } applied
                && applied.Confirmed==confirmed && local.TaskProgress==saved
                && (ordinary || saved.Updates(local).IsEmpty),
                "Wrong correction or saved progress after "+kind);
            local.Transcript.Add(new("你","下一步：渡船靠岸。"){TurnId="two"});
            Check(ChatProgress.Suggest(local).Next=="渡船靠岸","Normal follow-up lost after "+kind);
        }
    }

    public static void Suggestions()
    {
        SelectionDoesNotBecomeProgress();
        const string complete = "《潮线以下》定稿设定：守闸人的本名叶迢，左耳失聪。她只用一枚青铜顶针开闸。警报是三短一长，闸门一开城里所有钟会倒走一分钟。";
        var story = ConversationSession.Create();
        var pinned = new ChatProgress(Confirmed:complete, Next:"写开闸场景").Seal(story);
        story.Transcript.Add(new("你","已确认：改用银哨开闸，其余不变。"){TurnId="change"});
        var proposal = pinned.Updates(story);
        Check(proposal.Confirmed=="《潮线以下》定稿设定：守闸人的本名叶迢，左耳失聪。她只用银哨开闸。警报是三短一长，闸门一开城里所有钟会倒走一分钟。",
            "partial confirmation must preserve four unrelated facts: "+proposal.Confirmed);
        Check(!proposal.Seal(story).Origins!.ContainsKey("confirmed") && pinned.Confirmed==complete,
            "the merge is not a verbatim quote and does not commit itself");
        story.Transcript=[new("你","已确认：把南厅改为北厅，其他安排不变。")];
        var place = new ChatProgress(Confirmed:"周五在南厅开会，带清单。");
        Check(place.Updates(story).Confirmed=="周五在北厅开会，带清单。","explicit replacement preserves the other terms");
        story.Transcript.Add(new("你","已确认：把清单改为原件，其他安排不变。"));
        Check(place.Updates(story).Confirmed=="周五在北厅开会，带原件。","merge consecutive partial changes in order");
        var quoted=new ChatProgress(Confirmed:"周五在南厅开会。保留原话「上次在南厅」。");
        story.Transcript=[new("你","已确认：把南厅改为北厅，其他安排不变。")];
        Check(quoted.Updates(story).Confirmed=="周五在北厅开会。保留原话「上次在南厅」。","an explicit quote is not another editable match");
        story.Transcript=[new("你","把南厅改成北厅，其余不变。"),new("你","已确认：把清单改成原件。其他安排不变。")];
        Check(place.Updates(story).Confirmed=="周五在北厅开会，带原件。","explicit follow-up rolled back a previous natural change");
        story.Transcript=[new("你","已确认：把南厅改成北厅，把清单改成原件，其余不变。")];
        Check(place.Updates(story).Confirmed.Contains("原件"),"do not silently drop the second change in one sentence");
        story.TaskProgress=place;
        foreach (var prompt in new[]{"把南厅改成北厅只是个例子。","把南厅改成北厅是原文吗","把南厅改成北厅，仅本次有效。","把南厅改成北厅这句话怎么翻译？"})
        {
            story.Transcript=[new("你",prompt)];
            Check(ChatProgress.ResumeContext(story,"继续")==place,"mistook an example/one-off for a permanent revision: "+prompt);
        }
        story.TaskProgress=null;
        var chat=ConversationSession.Create();
        chat.Transcript=[
            new("你","当前目标：优化对话。已完成：一至三期。\n已确认：周五 09:30。"){TurnId="b"},
            new("AI","已确认：擅自改到周日。下一步：发布。"){TurnId="b"},
            new("你","暂缓：鼠标专项；下一步：核对改稿。"){TurnId="c"},
            new("你","已确认：周五 16:30。"){TurnId="d"},
            new("你","只是例子，比如“下一步：发邮件”。")];
        var proposed=ChatProgress.Suggest(chat);
        Check(proposed.Goal.Contains("优化对话") && proposed.Done.Contains("一至三期")
            && proposed.Confirmed.Contains("16:30") && !proposed.Confirmed.Contains("09:30")
            && proposed.Next.Contains("核对改稿") && proposed.Paused.Contains("鼠标专项"),"proposal or speaker");
        Check(chat.TaskProgress is null,"suggestions must not install themselves");
        var saved=proposed.Seal(chat);
        Check(saved.Origins?.Count==5 && !saved.NeedsReview(chat),"unchanged progress");
        var corrected=(saved with {Confirmed="周五改到 17:00"}).Seal(chat);
        Check(!corrected.Origins!.ContainsKey("confirmed") && corrected.Origins.ContainsKey("goal"),"manual change cannot claim the old source");
        chat.Transcript[0]=chat.Transcript[0] with { Text="内容已编辑" };
        Check(corrected.NeedsReview(chat),"stale source was not signaled");
        chat.Transcript.Add(new("你","下一步：核对金额。"){TurnId="e"});
        Check(saved.Updates(chat).Next.Contains("核对金额") && saved.Next.Contains("核对改稿"),"new evidence silently replaced the choice");
        var letters=ConversationSession.Create();
        const string statement="周四15:10开场，限12组家庭。保留“请各家自带一件待补的棉布衣物。”";
        letters.Transcript=[new("你","已确认："+statement+"\n暂缓：出行安排。下一步：联系来宾。")];
        var suggested=ChatProgress.Suggest(letters);
        Check(suggested.Confirmed==statement && suggested.Next=="联系来宾" && !suggested.Confirmed.Contains("出行"),
            "retain the explicitly requested quote within its own field");
        letters.Transcript=[new("你","已确认：19:40 到站。别的事情跟进中。下一步：发提醒。")];
        Check(ChatProgress.Suggest(letters).Confirmed=="19:40 到站","do not import unrelated commentary");
        var blank=ConversationSession.Create();
        blank.Transcript=[new("你","今天进展如何？"),new("AI","已完成：随口猜测。"),new("你","已确认了吗？")];
        Check(ChatProgress.Suggest(blank).IsEmpty,"question treated as a fact");
    }
}
