using System.Text.Json;

namespace QwenLocalChat.Core;

public enum WorkSection { Writing, People, Places, Pictures, Shots, Dialogue, Terms, Other }
public enum WorkProof { Linked, Mention }
public sealed record WorkLocation(WorkSection Section, CreativePiece Piece, WorkProof Proof=WorkProof.Linked,
    CreativePick? Entry=null, CreativeTrip? Trip=null, CreativeReturn? Returned=null, int? Revision=null,
    string? ImageId=null, bool Draft=false, bool Preview=false, CreativeCaptionExport? Export=null);

public sealed partial class CreativeStudio
{
    public static WorkSection SectionOf(StudioKind kind) => kind switch
    {
        StudioKind.Person or StudioKind.Outfit or StudioKind.PersonView => WorkSection.People,
        StudioKind.Place or StudioKind.Prop or StudioKind.Setting => WorkSection.Places,
        StudioKind.Picture or StudioKind.Style => WorkSection.Pictures,
        StudioKind.Passage => WorkSection.Writing,
        StudioKind.Shot or StudioKind.Clip => WorkSection.Shots,
        StudioKind.Line => WorkSection.Dialogue,
        StudioKind.Address or StudioKind.Term => WorkSection.Terms,
        _ => WorkSection.Other
    };

    private static WorkSection SectionOf(CreativePiece piece) => piece.Area switch
    {
        StudioArea.Chat => WorkSection.Writing,
        StudioArea.Image => WorkSection.Pictures,
        StudioArea.Video when piece.Item.Contains("/caption/",StringComparison.Ordinal) => WorkSection.Dialogue,
        StudioArea.Video => WorkSection.Shots,
        _ => WorkSection.Dialogue
    };

    // Keep both IDs exact. Only the hexadecimal spelling may differ between an old image and its saved asset.
    private static (string Frame,string Image,string? Digest) PictureKey(string frame,string image,string? digest) =>
        (frame,image,digest is { Length:64 } && digest.All(char.IsAsciiHexDigit) ? digest.ToLowerInvariant() : digest);

    // A work's display name must never replace the caption or identity in a shot source.
    public string? BoardPictureName(string? workId, string frame, string imageId, string? digest)
    {
        if (workId == null || frame == "library" || digest is not { Length:64 } ||
            Works.FirstOrDefault(w=>w.Id==workId) is not { } work) return null;
        // Prefer a picture card over a prop or character saved from the same image.
        // The newest matching name wins even when the card has moved on to a new frame.
        return work.Items.SelectMany(item=>item.Versions.AsEnumerable().Reverse())
            .Where(p=>p.Source.Area==StudioArea.Image && p.Source.Session==frame && p.Source.Item==imageId &&
                p.Source.Picture!=null && p.Source.MatchesPictureVersion(digest) && !string.IsNullOrWhiteSpace(p.Name))
            .OrderByDescending(p=>p.Kind==StudioKind.Picture).FirstOrDefault()?.Name;
    }

    // The browser includes neighboring frames for context. A work storyboard may use
    // only versions explicitly kept or transferred in this work, in original filing order.
    public ImageSession[] BoardPictures(string workId, IReadOnlyList<WorkLocation> rows, ImageWorkspace images)
    {
        var work = Works.Single(w=>w.Id==workId);
        var linked = Trips.Where(t=>t.WorkId==workId).Reverse().ToArray();
        var tripIds = linked.Select(t=>t.Id).ToHashSet();
        var visible = rows.Where(r=>r.ImageId!=null && !r.Draft && r.Proof==WorkProof.Linked)
            .Select(r=>PictureKey(r.Piece.Session,r.Piece.Item,r.Piece.Version)).ToHashSet();
        var candidates = images.Sessions.Where(s=>s.State==ImageState.Completed && s.PictureHash is { Length:64 } &&
            visible.Contains(PictureKey(s.Frame,s.Id,s.PictureHash))).ToDictionary(s=>s.Id);
        var sources = work.Items.AsEnumerable().Reverse().SelectMany(i=>i.Versions).Select(v=>v.Source)
            .Concat(linked.SelectMany(t=>t.BoardSources ?? [t.Source]))
            .Concat(Returns.AsEnumerable().Reverse().Where(r=>tripIds.Contains(r.TripId)).Select(r=>r.Output));
        return sources.Where(p=>p.Area==StudioArea.Image && p.Session!="library" && p.Picture!=null &&
                candidates.TryGetValue(p.Item,out var s) && s.Frame==p.Session && p.MatchesPictureVersion(s.PictureHash))
            .DistinctBy(p=>p.Item).Select(p=>candidates[p.Item]).ToArray();
    }

    // Version IDs are local to a video session. Keep the owner while picking
    // the newest version and return the very row that matched it.
    public static WorkLocation? LatestShot(IReadOnlyList<WorkLocation> rows, IEnumerable<VideoSession> videos)
    {
        var versions = videos.SelectMany(s=>s.Versions.Select(v=>(Owner:s.Id,Version:v)));
        foreach (var (owner,version) in versions.OrderByDescending(pair=>pair.Version.CreatedAt))
        {
            var shot = rows.FirstOrDefault(r=>r.Section==WorkSection.Shots && r.Piece.Area==StudioArea.Video &&
                r.Piece.Session==owner && r.Piece.Item.StartsWith(version.Id+"/",StringComparison.Ordinal) &&
                (string.IsNullOrEmpty(version.OutputSha256) ||
                 string.Equals(r.Piece.Version,version.OutputSha256,StringComparison.OrdinalIgnoreCase)));
            if (shot!=null) return shot;
        }
        return null;
    }

    // Only follow explicitly linked sessions. Names are hints inside one work, never
    // identifiers and never grounds for changing a manuscript, image or subtitle.
    public IReadOnlyList<WorkLocation> Locations(string workId, ImageWorkspace? images,
        IEnumerable<VideoSession> videos, CreativePick? inspect=null)
    {
        var work = Works.Single(w=>w.Id==workId);
        var links = Trips.Where(t=>t.WorkId==workId).ToArray();
        var returns = Returns.Where(r=>links.Any(t=>t.Id==r.TripId)).ToArray();
        var names = inspect == null ? [] : work.Items.Single(i=>i.Id==inspect.Id).Versions
            .Select(v=>v.Name).Where(n=>!string.IsNullOrWhiteSpace(n)).Distinct().ToArray();
        var rows = new List<WorkLocation>();
        var linkedSeries = new HashSet<string>();
        var films = new HashSet<string>();
        var usedPictures = new HashSet<(string Frame,string Image,string? Digest)>();
        bool Mentions(string? words) => words != null && names.Any(n => words.Contains(n,StringComparison.OrdinalIgnoreCase));
        void Add(WorkLocation row,bool linked,string? extra=null)
        {
            if (inspect == null || linked) rows.Add(row);
            else if (Mentions(row.Piece.Text) || Mentions(row.Piece.Context) || Mentions(extra))
                rows.Add(row with { Proof=WorkProof.Mention });
        }
        void Remember(CreativePiece p)
        {
            if (p.Area==StudioArea.Image && p.Session!="library" && images != null)
            {
                var id = p.Item.StartsWith("draft/",StringComparison.Ordinal) ? p.Item[6..] : p.Item;
                var image = images.Sessions.FirstOrDefault(s => s.Id == id);
                if (image == null && images.UnambiguousLink(p.Session) is { } series) linkedSeries.Add(series);
                else if (image != null && image.Frame == p.Session) linkedSeries.Add(image.Series);
            }
            if (p.Area==StudioArea.Video) films.Add(p.Session);
        }
        foreach (var entry in work.Items)
        {
            foreach (var v in entry.Versions) Remember(v.Source);
            if (entry.Id == inspect?.Id) continue;
            foreach (var pick in entry.Versions.AsEnumerable().Reverse())
            {
                Add(new(SectionOf(pick.Kind),pick.Source,Entry:pick),inspect != null && pick.PersonId==inspect.Id,
                    pick.Name + "\n" + pick.Card?.ForText() + "\n" + pick.Card?.State + "\n" + pick.Card?.Trial);
                if (inspect == null) break;
            }
        }
        foreach (var t in links)
        {
            Remember(t.Source);
            if (t.Destination==StudioArea.Image && images?.TargetSeries(t.TargetSession) is { } targetSeries)
                linkedSeries.Add(targetSeries);
            if (t.Destination==StudioArea.Video) films.Add(t.TargetSession);
            if (t.BoardSources != null) foreach (var p in t.BoardSources) Remember(p);
            var used = t.Picks.FirstOrDefault(p=>p.Id==inspect?.Id);
            Add(new(SectionOf(t.Source),t.Source,Trip:t,Revision:used?.Revision),used != null,t.Instruction);
            if (t.Destination==StudioArea.Translation &&
                Translations.FirstOrDefault(d=>d.Id==t.TargetSession) is { } translation)
            {
                var original = translation.Original;
                var text = string.IsNullOrWhiteSpace(translation.Text) ? original.Text : translation.Text;
                var draft = new CreativePiece(StudioArea.Translation,translation.Id,"translation",
                    CreativePiece.Digest(JsonSerializer.Serialize(new { translation.Original,translation.Language,translation.Text })),
                    translation.Language,text,original.Picture,Cue:original.Cue is { } cue ? cue with { Text=text } : null,Context:original.Text);
                Add(new(WorkSection.Dialogue,draft,Trip:t,Revision:used?.Revision,Draft:true),used != null);
            }
        }
        foreach (var r in returns)
        {
            Remember(r.Output);
            var t = links.Single(t=>t.Id==r.TripId);
            var used = t.Picks.FirstOrDefault(p=>p.Id==inspect?.Id);
            Add(new(SectionOf(r.Output),r.Output,Trip:t,Returned:r,Revision:used?.Revision),
                used != null && t.Destination != StudioArea.Image);
        }
        foreach (var export in CaptionExports.Where(e=>e.WorkId==workId))
        {
            var trip = links.FirstOrDefault(t=>t.Destination==StudioArea.Translation && t.TargetSession==export.Output.Session);
            var used = trip?.Picks.FirstOrDefault(p=>p.Id==inspect?.Id);
            Add(new(WorkSection.Dialogue,export.Output,Trip:trip,Revision:used?.Revision,Export:export),
                !export.Withdrawn && used != null,export.Origin?.Text);
        }
        if (images != null)
        {
            var series = images.Sessions.Where(i=>linkedSeries.Contains(i.Series)).Select(i=>i.Series).ToHashSet();
            var ordered = series.SelectMany(s=>images.Sequence(s)).SelectMany((frame,index)=>
                images.Versions(frame.Series,frame.Frame).Select((item,n)=>(Image:item,Frame:index+1,Version:n+1))
                    .OrderByDescending(r=>r.Image.Id == frame.Id));
            foreach (var row in ordered)
            {
                var image=row.Image;
                var complete = image.State==ImageState.Completed;
                var text = complete ? image.Prompt : image.Draft;
                var plan = complete ? image.Plan : image.DraftPlan;
                ImageMaterial? material = null;
                if (inspect != null)
                {
                    // The cast may be held for the next picture while this edit uses only
                    // the canvas or a single reference. An invalid focus is not proof of use.
                    try { material = plan.SelectedInputs().FirstOrDefault(m=>m.Id==inspect.Id); }
                    catch (InvalidDataException) { }
                }
                var p = new CreativePiece(StudioArea.Image,image.Frame,complete?image.Id:"draft/"+image.Id,
                    complete ? image.PictureHash! : CreativePiece.Digest(text),image.Title,text,
                    VersionLabel:$"#{row.Frame} · v{row.Version}");
                if (material != null && complete) usedPictures.Add(PictureKey(image.Frame,image.Id,p.Version));
                Add(new(WorkSection.Pictures,p,ImageId:image.Id,Draft:!complete),material!=null);
            }
        }
        foreach (var video in videos.Where(s=>films.Contains(s.Id)))
        {
            if (!string.IsNullOrWhiteSpace(video.DraftPrompt))
            {
                var draft = new CreativePiece(StudioArea.Video,video.Id,"draft",CreativePiece.Digest(video.DraftPrompt),
                    video.Title,video.DraftPrompt);
                Add(new(WorkSection.Shots,draft,Draft:true),false);
            }
            int versionIndex=video.Versions.Count;
            foreach (var version in video.Versions.Reverse())
            {
                var label=$"v{versionIndex--}";
                if (version.OutputSha256 is not { Length:64 } sha) continue;
                if (version.Edit?.Film is not { } film)
                {
                    // Expose standalone clips, but not each hidden constituent of a longer film.
                    if (video.Versions.Any(v=>v.Edit?.Film?.Scenes.Any(s=>s.ClipId==version.Id)==true)) continue;
                    var anchor = new CreativeShotAnchor(video.Id,version.Id,version.Id,0,0,version.OutputPath,sha);
                    var part = new CreativePiece(StudioArea.Video,video.Id,version.Id+"/0/0",sha,video.Title,
                        version.Request?.Prompt ?? "",Locator:JsonSerializer.Serialize(anchor),
                        Cue:version.Edit is { DurationSeconds: > 0 } edit ? new(0,edit.DurationSeconds,"") : null,
                        VersionLabel:label);
                    Add(new(WorkSection.Shots,part),false);
                    continue;
                }
                var cues = film.DisplayedCaptions();
                var clock = film.ShotClock();
                for (int i=0;i<film.Scenes.Length;i++)
                {
                    var scene = film.Scenes[i];
                    var start = clock.Seconds[i];
                    var end = clock.Seconds[i+1];
                    if (CreativeShotAnchor.TryCreate(video,version,i+1,null,out var anchor,out _) && anchor != null)
                    {
                        var direct = scene.OpeningFrame is { } image && usedPictures.Contains(PictureKey(image.FrameId,image.ImageId,image.Sha256));
                        var piece = new CreativePiece(StudioArea.Video,video.Id,CreativeShotAnchor.ItemKey(version.Id,film,i+1),sha,
                            video.Title,scene.Action,Locator:JsonSerializer.Serialize(anchor),
                            Cue:new(start,end,""),VersionLabel:$"#{i+1} · {label}");
                        Add(new(WorkSection.Shots,piece,Preview:film.BoardPreview),direct,scene.Prompt);
                        foreach (var cue in cues)
                        {
                            if (clock.FirstVisible(i,cue) is not double position) continue;
                            var caption = piece with { Item=piece.Item+"/caption/"+CreativePiece.Digest(JsonSerializer.Serialize(cue)),
                                Text=cue.Text,Cue=new(cue.Start,cue.End,cue.Text),
                                Locator=JsonSerializer.Serialize(anchor with { SubtitleCue=cue,PositionSeconds=position }) };
                            Add(new(WorkSection.Dialogue,caption),false);
                        }
                    }
                }
            }
        }
        return rows;
    }
}
