using QwenLocalChat.Core;

internal static class LongDraftReviewTests
{
    private static void Check(bool pass,string why)
    {
        if (!pass) throw new InvalidOperationException(why);
    }

    public static void ContextFollowsTheEdit()
    {
        var original="船长写着：舷窗是蓝的。"+string.Concat(Enumerable.Repeat("门廊旁一盏灯。",25))+"船尾的旗帜是蓝的。";
        var edits=ChatDraftDiff.Between(original,original.Replace('蓝','红'));
        Check(edits.Count==2 && edits[0].Context(original).Contains("舷窗是蓝的")
            && edits[1].Context(original).Contains("船尾的旗帜是蓝的"),
            "Two identical substitutions need the text near each occurrence.");
        const string shortText="上一行。\r\n风铃是蓝的。\r\n下一行。";
        Check(ChatDraftDiff.Between(shortText,shortText.Replace('蓝','红')).Single().Context(shortText)=="风铃是蓝的。",
            "Preserve the full short line without borrowing adjacent lines.");
        Check(new ChatTextChange(0,"","补注").Context("\n旧文")=="","Insertion at the start of a blank line.");
    }

    public static void RelatedContextKeepsCharacters()
    {
        foreach (var glyph in new[]{"📖","e\u0301","👨‍🔧"})
        {
            var nearby = glyph + new string('字',35) + "蓝色";
            var text = "试验" + nearby;
            var change = new ChatRelatedChange(text.IndexOf('蓝'),"蓝","红","","linked");
            var plan = new ChatRevisionPlan(text,text,"","","",[change]);
            Check(plan.Context(change).EndsWith(nearby,StringComparison.Ordinal),
                "A context preview cannot start inside a text element.");
        }
    }

    public static void Sparse()
    {
        var body=string.Concat(Enumerable.Repeat("收到通知后请沿原路返回，注意核对手里的房卡。",80));
        ReviewPair("周五 ","09:30","16:30",body,"312","405"," 室。");
        // Each clock and room number is one token. A single extra character
        // crosses the original matrix limit (1224² vs 1225²).
        foreach (var length in new[]{1222,1223})
            ReviewPair("周五 ","09:30","16:30",new string('甲',length),"312","405"," 室。");

        var repeated=string.Concat(Enumerable.Repeat("潮水退去，沿岸的岩石又露了出来。\r\n",100));
        ReviewPair("序。","","补注：",repeated,"旧注","","完。");
        ReviewPair("序。","旧注：","",repeated,"","补注","完。");
        ReviewPair("行首","\r\n","\n",repeated,"👩‍🔧","👩‍🔬","收尾。");
        ReviewPair("署名","e\u0301","e\u0300",repeated,"4.50","0.70"," 元。");

        // A run of equal characters can make a replacement look like an insertion
        // plus a deletion. Check each choice, even when applying all edits looks fine.
        var ruled=new string('—',48)+body;
        ReviewPair("","—","《",ruled,"。","》","");
        ReviewPair("","　","【",new string('　',16)+body,"。","】","");
        ReviewPair("","甲","乙",new string('甲',1600),"丙","丁","");
        // Between preserves the common suffix first. In a doubled full stop,
        // the final one is shared and the preceding one is the edit.
        ReviewPair("","","《",ruled[..^1],"。","","。");
        ReviewPair("","《","",ruled[..^1],"","。","。");
        ReviewPair("","","《",ruled,"！","","");
        ReviewPair("","《","",ruled,"","！","");
        var echo=string.Concat(Enumerable.Repeat("海风",24))+"。"+body;
        ReviewPair("","旧海风","新",echo,"丙","丁","");
        ReviewPair("","旧","新海风",echo,"丙","丁","");
        const string line="今天小李到图书馆归还了上周借的两本小说。";
        const string extra="随后他去了食堂。";
        var start="旧"+line+line+body+"丙";
        var end="新"+line+line+extra+body+"丁";
        var inserted=ChatDraftDiff.Between(start,end);
        Check(inserted.Count==3 && ChatDraftDiff.Apply(start,[inserted[1]])=="旧"+line+line+extra+body+"丙",
            "A separate sentence after a repeated line remains an independent choice.");

        var original="甲在09:30"+body+"东岸"+body+"晴。";
        var edited="乙在16:30"+body+"西北岸"+body+"阴。";
        var changes=ChatDraftDiff.Between(original,edited);
        Check(changes.Count==4 && ChatDraftDiff.Apply(original,changes)==edited,
            "Keep nearby edits separate inside a gap and continue across repeated sections");
        Check(ChatDraftDiff.Apply(original,[changes[1],changes[3]])=="甲在16:30"+body+"东岸"+body+"阴。",
            "Use original offsets after skipping an edit of different length");
    }

    public static void Fallback()
    {
        var body=new string('中',1800);
        var original="前言。甲"+body+new string('旧',1800)+"结语。";
        var edited="前言。乙"+body+new string('新',1800)+"结语。";
        var changes=ChatDraftDiff.Between(original,edited);
        Check(changes.Count==1 && changes[0]==new ChatTextChange(3,original[3..^3],edited[3..^3])
            && ChatDraftDiff.Apply(original,changes)==edited,"Discard partial results on a dense rewrite");

        var separator=new string('隔',32);
        foreach (var count in new[]{100,101})
        {
            var before=string.Join(separator,Enumerable.Repeat("甲",count));
            var after=string.Join(separator,Enumerable.Repeat("乙",count));
            var edits=ChatDraftDiff.Between(before,after);
            Check(edits.Count==(count==100 ? 100 : 1) && ChatDraftDiff.Apply(before,edits)==after,
                $"Enforce the change limit across the entire review ({count} changes)");
        }
    }

    private static void ReviewPair(string prefix,string oldFirst,string newFirst,string middle,
        string oldLast,string newLast,string suffix)
    {
        var original=prefix+oldFirst+middle+oldLast+suffix;
        var revised=prefix+newFirst+middle+newLast+suffix;
        var firstOnly=prefix+newFirst+middle+oldLast+suffix;
        var lastOnly=prefix+oldFirst+middle+newLast+suffix;
        var changes=ChatDraftDiff.Between(original,revised);
        Check(changes.Count==2,$"Expected two independent edits in {original.Length} characters, got {changes.Count}");
        Check(changes[0]==new ChatTextChange(prefix.Length,oldFirst,newFirst)
            && changes[1]==new ChatTextChange(prefix.Length+oldFirst.Length+middle.Length,oldLast,newLast),
            "Keep complete values and original offsets");
        Check(ChatDraftDiff.Apply(original,[])==original && ChatDraftDiff.Apply(original,changes)==revised,
            "Preview none or both");
        Check(ChatDraftDiff.Apply(original,[changes[0]])==firstOnly
            && ChatDraftDiff.Apply(original,[changes[1]])==lastOnly,"Preview either edit independently");

        var session=ConversationSession.Create();
        session.Transcript.Add(new("AI",original){TurnId="draft"});
        var book=ChatManuscript.Empty.Append(ChatReference.From(session,0,original,"raw"));
        var selected=book.Revise(0,original,[changes[1]]);
        Check(selected.Text==lastOnly && selected.Undo().Text==original,"Accept just the second edit and undo");
        var both=book.Revise(0,original,changes);
        var once=both.Undo();
        Check(both.Text==revised && once.Text==lastOnly && once.Undo().Text==original,
            "Each accepted edit must have its own undo");
        Check(both.Parts[0].Source.Excerpt==original && session.Transcript[0].Text==original,
            "Keep the original reply and excerpt");
    }
}
