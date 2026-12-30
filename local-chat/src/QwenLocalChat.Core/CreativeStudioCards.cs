namespace QwenLocalChat.Core;

public sealed record CreativeCard(string Appearance="",string Nature="",string Relations="",
    string Voice="",string Address="",string State="",string Trial="")
{
    // State and Trial are notes for the author. A shot-specific change never becomes a
    // standing direction just because the same person appears in a later scene.
    public string ForText() => string.Join("\n",new[]
    {
        Appearance, Detail("性格",Nature),Detail("关系",Relations),Detail("声音",Voice),Detail("称谓",Address)
    }.Where(s=>!string.IsNullOrWhiteSpace(s)));

    private static string Detail(string label,string? value) =>
        string.IsNullOrWhiteSpace(value) ? "" : label + "  " + value;
}

public sealed partial class CreativeStudio
{
    public CreativePick WriteNote(string workId,StudioKind kind,string name,string text,string? owner=null)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(text);
        var note = new CreativePiece(StudioArea.Chat,"work/"+workId,"note/"+Id(),CreativePiece.Digest(text),name,text);
        return Keep(workId,kind,name,note,owner);
    }

    public CreativePick? FindNote(CreativePiece source) => !source.IsWorkNote ? null :
        Works.FirstOrDefault(w=>"work/"+w.Id==source.Session)?.Items.SelectMany(i=>i.Versions)
            .FirstOrDefault(p=>p.Source==source);

    public CreativePick Revise(string workId,CreativePick expected,string name,CreativeCard card)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(name);
        var item = Works.Single(w=>w.Id==workId).Items.Single(i=>i.Id==expected.Id);
        if (item.Latest.Revision != expected.Revision) throw new InvalidOperationException("Version changed");
        var updated = item.Latest with { Name=name.Trim(),Card=card,Revision=item.Latest.Revision+1 };
        item.Versions.Add(updated);
        return updated;
    }

    public CreativePick RestorePick(string workId,string id,int expectedLatest,int prior)
    {
        var item = Works.Single(w=>w.Id==workId).Items.Single(i=>i.Id==id);
        if (item.Latest.Revision != expectedLatest || prior >= expectedLatest)
            throw new InvalidOperationException("Version changed");
        var updated = item.Versions.Single(p=>p.Revision==prior) with { Revision=expectedLatest+1 };
        item.Versions.Add(updated);
        return updated;
    }
}
