namespace QwenLocalChat.Core;

public sealed record ImageBox(double Left, double Top, double Right, double Bottom);
/// <summary>A deliberate, ordered selection for a metadata-free picture export.</summary>
public sealed record ImageBoardExportItem(string FrameId, string VersionId);
public enum ImageDestination { Revise, Next, Borrow, Branch }

public sealed partial class ImageWorkspace
{
    public List<string> FrameOrder { get; set; } = [];
    public Dictionary<string, string> Choice { get; init; } = [];
    public Dictionary<string, string> PreviousChoice { get; init; } = [];
    public string? InspirationId { get; set; }

    // A frame-only link normally identifies one series. In conflicting legacy data
    // the original request's own id is the only safe extra evidence for a trip.
    private string? UniqueSeries(string frame)
    {
        var first = Sessions.FirstOrDefault(s => s.Frame == frame);
        return first != null && !Shared(first.Series,frame) ? first.Series : null;
    }

    public string? TargetSeries(string frame) =>
        Sessions.FirstOrDefault(s => s.Id == frame && s.Frame == frame)?.Series ?? UnambiguousLink(frame);

    internal string? UnambiguousLink(string frame)
    {
        if (UniqueSeries(frame) is not { } series) return null;
        // The evidence may belong to the deleted series. A local choice or
        // reorder must never reassign a former request to the surviving board.
        var suffix = "/" + frame;
        bool ScopedFrame(string? key) => key?.EndsWith(suffix,StringComparison.Ordinal) == true;
        return Choice.Keys.Any(ScopedFrame) || PreviousChoice.Keys.Any(ScopedFrame) ||
            FrameOrder.Any(ScopedFrame) ? null : series;
    }

    private bool Shared(string series,string frame) => Sessions.Any(s => s.Frame == frame && s.Series != series);
    // Never rewrite legacy keys on load. Disambiguate only for an explicit
    // choice/order, and keep using the scoped key if a sibling is later removed.
    private static string Scoped(string series,string frame) => series + "/" + frame;

    public bool DeleteAndSave(ImageSession task, Func<bool> save)
    {
        var index = Sessions.IndexOf(task);
        if (index < 0 || Sessions.Count < 2 || ActiveId != task.Id) return false;
        var order = FrameOrder;
        // The recoverable shelf keeps the row itself. Only a permanent removal
        // needs a numeric boundary, committed in the same history transaction.
        var retired = Shelved.Any(e => e.Session == task) ? [] :
            BatchPeers(task).Select(row => (Row: row, Prior: row.BatchRetiredThrough)).ToArray();
        Sessions.RemoveAt(index);
        var saved = false;
        try
        {
            foreach (var (row, prior) in retired)
            {
                var through = task.UnsentContinuationId != null || task.BatchSize != row.BatchSize || task.BatchRetiredThrough < 0
                    ? row.BatchSize : Math.Max(task.BatchIndex, task.BatchRetiredThrough);
                if (through >= row.BatchIndex) row.BatchRetiredThrough = Math.Max(prior, through);
            }
            // Remember even an untouched collision in the existing per-board
            // order. A removed frame is ignored when displaying a sequence.
            if (Shared(task.Series, task.Frame) && !Versions(task.Series, task.Frame).Any())
            {
                var key = Scoped(task.Series, task.Frame);
                if (!order.Contains(key)) FrameOrder = [.. order, key];
            }
            ActiveId = Sessions.OrderByDescending(item => item.UpdatedAt).First().Id;
            return saved = save();
        }
        finally
        {
            if (!saved)
            {
                foreach (var (row, prior) in retired) row.BatchRetiredThrough = prior;
                FrameOrder = order;
                Sessions.Insert(index,task);
                ActiveId = task.Id;
            }
        }
    }

    private string ChoiceKey(string series,string frame)
    {
        var scoped = Scoped(series,frame);
        return Choice.ContainsKey(scoped) || Shared(series,frame) ? scoped : frame;
    }

    public IEnumerable<ImageSession> Versions(string series,string frame) =>
        Sessions.Where(s => s.Series == series && s.Frame == frame).Reverse();

    public IEnumerable<ImageSession> Versions(string frame) =>
        UniqueSeries(frame) is { } series ? Versions(series,frame) : [];

    private static ImageSession DefaultVersion(ImageSession[] versions) =>
        versions.FirstOrDefault(s => s.State == ImageState.Completed) ?? versions[0];

    public ImageSession? Chosen(string frame) => UniqueSeries(frame) is { } series ? Chosen(series,frame) : null;

    public ImageSession? Chosen(string series,string frame)
    {
        var versions = Versions(series,frame).ToArray();
        if (versions.Length == 0) return null;
        var id = Choice.GetValueOrDefault(Scoped(series,frame)) ?? Choice.GetValueOrDefault(frame);
        var selected = versions.FirstOrDefault(s => s.Id == id && s.State == ImageState.Completed);
        if (selected != null) return selected;
        // A foreign or uncertain selection must never silently export a substitute.
        if (Shared(series,frame)) return null;
        return DefaultVersion(versions);
    }

    public ImageSession? PreviousVersion(string series,string frame)
    {
        var scoped = Scoped(series,frame);
        var key = Choice.ContainsKey(scoped) ? scoped : frame;
        if (Chosen(series,frame) == null) return null;
        var id = PreviousChoice.GetValueOrDefault(key);
        return Versions(series,frame).FirstOrDefault(s => s.Id == id && s.State == ImageState.Completed);
    }

    public ImageSession[] Sequence(string series)
    {
        var frames = Sessions.Where(s => s.Series == series).Select(s => s.Frame).Distinct().ToArray();
        var keys = FrameOrder.ToHashSet();
        var index = frames.ToDictionary(f => keys.Contains(Scoped(series,f)) ? Scoped(series,f) : f);
        // Keep an unresolved frame visible so its own versions can be opened and adopted.
        return FrameOrder.Where(k => k != null && index.ContainsKey(k)).Select(k => index[k]).Concat(frames).Distinct()
            .Select(f => Chosen(series,f) ?? DefaultVersion(Versions(series,f).ToArray())).ToArray();
    }

    private void StoreOrder(string series,IEnumerable<string> order)
    {
        var prior = FrameOrder.ToHashSet();
        var keys = order.Select(f => Shared(series,f) || prior.Contains(Scoped(series,f)) ? Scoped(series,f) : f).ToArray();
        FrameOrder = [.. FrameOrder.Where(k => !keys.Contains(k)), .. keys];
    }

    public void Reorder(string series, string[] order)
    {
        var frames = Sequence(series).Select(s => s.Frame).ToHashSet();
        if (order.Length != frames.Count || !frames.SetEquals(order)) throw new InvalidDataException("画组已改变，请重新排序。");
        StoreOrder(series,order);
    }

    public void Adopt(ImageSession version)
    {
        if (!Sessions.Contains(version) || version.State != ImageState.Completed) throw new InvalidOperationException();
        var key = ChoiceKey(version.Series,version.Frame);
        var current = Chosen(version.Series,version.Frame);
        if (current == version && Choice.GetValueOrDefault(version.Frame) == version.Id) return;
        if (current != null && current != version) PreviousChoice[key] = current.Id;
        Choice[key] = version.Id;
    }

    // Opening a version saves the order, but only an explicit adoption or undo
    // changes the chosen version. Commit the open ID in that same history write.
    public bool SaveSequence(string series, string[] order, ImageSession? open, bool adopt, Func<bool> save)
    {
        if (open != null && (open.Series != series || !Sessions.Contains(open)) ||
            adopt && open?.State != ImageState.Completed)
            return false;
        var priorOrder = FrameOrder;
        var active = ActiveId;
        var key = adopt ? ChoiceKey(series,open!.Frame) : null;
        var choice = adopt ? Choice.GetValueOrDefault(key!) : null;
        var undo = adopt ? PreviousChoice.GetValueOrDefault(key!) : null;
        Reorder(series, order);
        var saved = false;
        try
        {
            if (adopt) Adopt(open!);
            if (open != null) ActiveId = open.Id;
            saved = save();
            return saved;
        }
        finally
        {
            if (!saved)
            {
                FrameOrder = priorOrder;
                ActiveId = active;
                if (adopt)
                {
                    void Restore(Dictionary<string, string> map, string? id)
                    {
                        if (id == null) map.Remove(key!);
                        else map[key!] = id;
                    }
                    Restore(Choice, choice);
                    Restore(PreviousChoice, undo);
                }
            }
        }
    }

    /// <summary>Restores the immediately preceding chosen completed version for one frame.
    /// Drafts and unchosen alternatives are intentionally never deleted.</summary>
    public bool UndoAdopt(string frame) => UniqueSeries(frame) is { } series && UndoAdopt(series,frame);

    public bool UndoAdopt(string series,string frame)
    {
        var version = PreviousVersion(series,frame);
        if (version == null || version == Chosen(series,frame)) return false;
        Adopt(version);
        return true;
    }

    // A decodable thumbnail alone cannot establish the series or the original's identity.
    public bool CanExportFrame(string series, ImageSession picture) =>
        picture.Series == series && picture.State == ImageState.Completed && picture.PictureHash != null &&
        Chosen(series,picture.Frame) == picture;

    // Storyboarding permits explicitly using the open version for this frame.
    // Other frames must have an unambiguous choice in this series.
    public ImageSession[] StoryboardImages(ImageSession active) =>
        Sequence(active.Series).Where(s => Chosen(active.Series,s.Frame) != null)
            .Select(s => s.Frame == active.Frame && active.State == ImageState.Completed ? active : s)
            .Where(s => s.State == ImageState.Completed).ToArray();

    /// <summary>Returns only explicitly selected completed images, in caller-supplied order.
    /// The caller owns pixel encoding; no prompt, source, or workspace metadata leaves here.</summary>
    public ImageBoardExportItem[] ExportBoard(string series, IReadOnlyList<string> frameOrder)
    {
        var available = Sequence(series).ToDictionary(s => s.Frame, StringComparer.Ordinal);
        if (frameOrder.Count == 0 || frameOrder.Distinct(StringComparer.Ordinal).Count() != frameOrder.Count
            || frameOrder.Any(id => !available.TryGetValue(id,out var picture) || !CanExportFrame(series, picture)))
            throw new InvalidDataException("请选择同一画组中至少一张已完成的图。");
        return frameOrder.Select(frame => available[frame]).Select(s => new ImageBoardExportItem(s.Frame, s.Id)).ToArray();
    }

    public ImageSession CreateFrom(ImageSession source, ImageDestination action, ImageMaterial[]? selected = null,
        bool insertAfter = false, bool linkComposition = false)
    {
        if (action == ImageDestination.Branch) return BranchFrom(source, linkComposition);
        if (!Sessions.Contains(source) || source.State != ImageState.Completed || source.PictureHash == null)
            throw new InvalidOperationException("请从有原图的已完成记录起稿。");
        var id = Guid.NewGuid().ToString("N");
        var revise = action == ImageDestination.Revise;
        var borrow = action == ImageDestination.Borrow;
        var materials = borrow ? selected ?? [] : revise ? source.Plan.Materials : source.NextMaterials;
        var newPlan = new ImagePlan
        {
            Materials = materials, Following = revise ? source.NextMaterials : null,
            Canvas = revise || linkComposition && !borrow ? new(source.Id, source.PictureHash) : null
        };
        var draft = new ImageSession
        {
            Id = id, SeriesId = borrow ? id : source.Series, FrameId = revise ? source.Frame : id,
            DraftPlan = newPlan, ParentId = source.Id, ChatSource = borrow ? null : source.ChatSource,
            DraftSettings = (borrow ? Preferences : source.Settings.IsValid ? source.Settings : source.DraftSettings.IsValid ? source.DraftSettings :
                ImageLocalSource.WorkingSize(source.Settings.Width, source.Settings.Height)) with { Seed = -1 }, LocalSettings = true
        };
        if (!borrow && source.ApiReceipt != null && !source.Settings.IsValid && source.Settings.IsApiValid)
            draft.InactiveParameters = new(source.Settings, true);
        if (action == ImageDestination.Next)
        {
            var order = Sequence(source.Series).Select(s => s.Frame).ToList();
            order.Insert(insertAfter ? order.IndexOf(source.Frame) + 1 : order.Count, id);
            StoreOrder(source.Series,order);
        }
        Sessions.Insert(0, draft);
        ActiveId = draft.Id;
        return draft;
    }

    public ImageSession BranchFrom(ImageSession source, bool linkComposition = false)
    {
        var branch = CreateFrom(source, ImageDestination.Borrow, source.NextMaterials);
        if (linkComposition)
            branch.DraftPlan = branch.DraftPlan with { Canvas = new(source.Id,source.PictureHash!) };
        branch.DraftSettings = (source.Settings.IsValid ? source.Settings : source.DraftSettings.IsValid ? source.DraftSettings :
            ImageLocalSource.WorkingSize(source.Settings.Width, source.Settings.Height)) with { Seed = -1 };
        return branch;
    }
}
