using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public sealed record ChatDraftPart(
    [property:JsonPropertyName("id")] string Id,
    [property:JsonPropertyName("text")] string Text,
    [property:JsonPropertyName("source")] ChatReference Source)
{
    // Only a selection in the rendered message supplies block-local offsets.
    [JsonPropertyName("range"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public StudioRange? Range { get; init; }
}

public sealed record ChatDraftUndo(
    [property:JsonPropertyName("kind")] string Kind,
    [property:JsonPropertyName("part")] string Part,
    [property:JsonPropertyName("index")] int Index,
    [property:JsonPropertyName("hash")] string? Hash=null,
    [property:JsonPropertyName("change")] ChatTextChange? Change=null,
    [property:JsonPropertyName("removed")] ChatDraftPart? Removed=null);

/// <summary>Independent copies. Only an explicit request sends the text. Never serialize it as chat
/// history or include the source metadata in the exported Markdown.</summary>
public sealed record ChatManuscript(
    [property:JsonPropertyName("parts")] IReadOnlyList<ChatDraftPart> Parts,
    [property:JsonPropertyName("undo")] IReadOnlyList<ChatDraftUndo> UndoLog)
{
    public static ChatManuscript Empty { get; }=new([],[]);
    [JsonIgnore] public string Text=>string.Join("\r\n\r\n",Parts.Select(p=>p.Text));
    [JsonIgnore] public bool HasWork=>Parts.Count>0 || UndoLog.Count>0;

    // Repeated paragraphs are part of the writing, even when they came from
    // the very same selection. Ordinary chat references deduplicate instead.
    public ChatReference? AsPassage()
    {
        if (Parts.Count == 0) return null;
        var ordered = Parts.Select(p => p.Source.WithExcerpt(p.Text) with { Purpose = "raw" }).ToArray();
        return ordered.Length == 1 ? ordered[0] : ordered[0] with { Additional = ordered[1..] };
    }

    private static bool Valid(ChatDraftPart? p)
        => p is {Id.Length:>0,Text:not null,Source:{Count:1}} && p.Source.ValidSnapshot();

    public static ChatManuscript? Restore(ChatManuscript? input)
    {
        if (input?.Parts is null || !input.Parts.All(Valid)
            || input.Parts.Select(p=>p.Id).Distinct().Count()!=input.Parts.Count) return null;
        var log=input.UndoLog??[];
        if (log.Any(v=>v is null || string.IsNullOrEmpty(v.Part) || v.Index<0 ||
            v.Kind switch
            {
                "remove"=>!Valid(v.Removed),"edit"=>v.Change is not { Start:>=0,Before:not null,After:not null },
                "move" or "append"=>false,_=>true
            })) log=[];
        return input.Parts.Count==0 && log.Count==0 ? null : input with { UndoLog=log.TakeLast(80).ToArray() };
    }

    private ChatManuscript Record(List<ChatDraftPart> parts,ChatDraftUndo undo)
        => new(parts,[..UndoLog.TakeLast(79),undo]);

    public ChatManuscript Append(ChatReference picked, StudioRange? range = null)
    {
        if (picked.Count!=1 || !picked.ValidSnapshot()) throw new InvalidOperationException("请先选择一段原文。");
        var part=new ChatDraftPart(Guid.NewGuid().ToString("N"),picked.Excerpt,picked with { Purpose="raw",MatchedQuery=null })
            { Range=range };
        return Record([..Parts,part],new("append",part.Id,Parts.Count,ChatRevision.Hash(part.Text)));
    }

    public ChatManuscript Move(int index,int direction)
        => direction is -1 or 1 ? MoveTo(index,index+direction) : this;

    public ChatManuscript MoveTo(int index,int target)
    {
        if (index==target || index<0 || index>=Parts.Count || target<0 || target>=Parts.Count) return this;
        var parts=Parts.ToList();
        var moved=parts[index];
        parts.RemoveAt(index);
        parts.Insert(target,moved);
        return Record(parts,new("move",moved.Id,index));
    }

    /// <summary>Apply the visual list order without touching the source snapshots.</summary>
    public ChatManuscript Reorder(IEnumerable<string> ids)
    {
        var requested = (ids ?? []).ToArray();
        if (requested.Length != Parts.Count || requested.Distinct(StringComparer.Ordinal).Count() != Parts.Count
            || requested.Except(Parts.Select(part => part.Id), StringComparer.Ordinal).Any())
            throw new InvalidOperationException("稿件排序不完整。请重新打开后再试。");
        // A single drop rotates one contiguous range. Preserve the moved part's
        // original position in one undo entry in either direction.
        var first=0;
        while (first<Parts.Count && requested[first]==Parts[first].Id) first++;
        if (first==Parts.Count) return this;
        var last=Parts.Count-1;
        while (requested[last]==Parts[last].Id) last--;
        var moved=requested[first]==Parts[last].Id ? MoveTo(last,first) : MoveTo(first,last);
        if (moved.Parts.Select(p=>p.Id).SequenceEqual(requested)) return moved;
        var result = this;
        for (var target = 0; target < requested.Length; target++)
        {
            var at = result.Parts.ToList().FindIndex(part => part.Id == requested[target]);
            while (at > target) { result = result.Move(at, -1); at--; }
            while (at < target) { result = result.Move(at, 1); at++; }
        }
        return result;
    }

    public ChatManuscript Remove(int index)
    {
        if (index<0 || index>=Parts.Count) throw new ArgumentOutOfRangeException(nameof(index));
        var parts=Parts.ToList();
        var old=parts[index];
        parts.RemoveAt(index);
        return Record(parts,new("remove",old.Id,index,Removed:old));
    }

    public ChatManuscript Revise(int index,string before,IReadOnlyList<ChatTextChange> changes)
    {
        if (index<0 || index>=Parts.Count || Parts[index].Text!=before)
            throw new InvalidOperationException("原段落已有变化，请重新选择。");
        var next=ChatDraftDiff.Apply(before,changes);
        if (string.IsNullOrWhiteSpace(next)) throw new InvalidOperationException("要删掉整段，请用移除。");
        var result=this;
        // Apply from the end so offsets into the original stay valid. Each
        // accepted difference can be reversed separately, including on reopen.
        foreach (var h in changes.OrderByDescending(c=>c.Start))
        {
            var items=result.Parts.ToList();
            var part=items[index];
            var text=ChatDraftDiff.Apply(part.Text,[h]);
            items[index]=part with { Text=text };
            result=result.Record(items,new("edit",part.Id,index,ChatRevision.Hash(text),new(h.Start,h.After,h.Before)));
        }
        return result;
    }

    public ChatManuscript Undo()
    {
        if (UndoLog.Count==0) return this;
        var op=UndoLog[^1];
        var items=Parts.ToList();
        var index=items.FindIndex(p=>p.Id==op.Part);
        if (op.Kind=="remove" && index<0 && op.Index<=items.Count && op.Removed?.Id==op.Part)
            items.Insert(op.Index,op.Removed);
        else if (index<0 || op.Index>=items.Count || (op.Hash!=null && ChatRevision.Hash(items[index].Text)!=op.Hash))
            throw new InvalidOperationException("段落已变化，没有覆盖当前内容。");
        else if (op.Kind=="append") items.RemoveAt(index);
        else if (op.Kind=="move")
        {
            var part=items[index];
            items.RemoveAt(index);
            items.Insert(op.Index,part);
        }
        else if (op.Kind=="edit" && op.Change is not null)
            items[index]=items[index] with {Text=ChatDraftDiff.Apply(items[index].Text,[op.Change])};
        else throw new InvalidOperationException("没有找到对应的改动。");
        return new(items,UndoLog.Take(UndoLog.Count-1).ToArray());
    }

    // View the selected sections as separate replies for the same linkage
    // checks. The actual transcript, IDs and revision stacks are never modified.
    public IReadOnlyList<ChatThreadEdit> Related(ConversationSession session,int index,string proposed)
    {
        var scratch=ConversationSession.Create();
        foreach (var part in Parts)
        {
            var original=part.Source;
            var ask=original.Resolve([session]) is null || original.TurnId is null ? ""
                : session.History.FirstOrDefault(h=>h.Role=="user" && h.TurnId==original.TurnId)?.Sources?.Prompt
                ?? session.Transcript.FirstOrDefault(t=>t.TurnId==original.TurnId && TranscriptPresentationPolicy.CanEdit(t.Label))?.Text ?? "";
            scratch.Transcript.Add(new("你",ask){TurnId=part.Id});
            scratch.Transcript.Add(new("AI",part.Text){TurnId=part.Id});
            scratch.History.Add(new("user",ask){TurnId=part.Id});
            scratch.History.Add(new("assistant",part.Text){TurnId=part.Id});
        }
        var anchor=Parts[index];
        if (proposed==anchor.Text || string.IsNullOrWhiteSpace(proposed)) return [];
        var samePart=ChatRevisionPlan.Analyze(anchor.Text,proposed,scratch.Transcript[2*index].Text,
            earlier:ChatRevisionPlan.EarlierQuestions(scratch,anchor.Id));
        return [..samePart.Changes.Where(c=>c.CanApply)
            .Select(c=>new ChatThreadEdit(anchor.Id,index*2+1,proposed,c)),
            ..ChatRevisionPlan.ForEdit(scratch,anchor.Id,anchor.Text,proposed)];
    }

    public ChatManuscript ApplyRelated(IEnumerable<ChatThreadEdit> selected)
    {
        var current=this;
        foreach (var group in selected.GroupBy(e=>e.TurnId))
        {
            var index=Parts.ToList().FindIndex(p=>p.Id==group.Key);
            var edits=group.Select(x=>new ChatTextChange(x.Change.Start,x.Change.Before,x.Change.After!)).ToArray();
            current=current.Revise(index,group.First().Original,edits);
        }
        return current;
    }
}
