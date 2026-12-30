using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public sealed record StudioImageDraft(string Text, ImageMaterial[] Materials)
{
    private static string Join(params string?[] parts) =>
        string.Join("\n",parts.Where(s => !string.IsNullOrWhiteSpace(s)));

    // Keep the exact excerpt, including any clothing that the author actually wrote.
    // Only the chosen materials supply the generated directions, once, at submit time.
    public static StudioImageDraft Create(CreativePiece source, CreativePick[] picks, string instruction)
    {
        if (picks.GroupBy(p => p.Id).Any(g => g.Count() > 1) ||
            picks.Where(p => p.Kind == StudioKind.Outfit && p.PersonId != null)
                .GroupBy(p => p.PersonId).Any(g => g.Count() > 1))
            throw new InvalidDataException("同一人本次只能选择一套造型。 / Select one outfit per person.");
        var materials = picks.Select(p => new ImageMaterial(p.Id,p.Name,p.Kind switch
        {
            StudioKind.Person => MaterialKind.Person, StudioKind.Outfit => MaterialKind.Outfit,
            StudioKind.PersonView => MaterialKind.PersonView,
            StudioKind.Place => MaterialKind.Scene, StudioKind.Style => MaterialKind.Style,
            StudioKind.Picture => MaterialKind.Layout, _ => MaterialKind.Object
        },p.Source.Picture ?? "", picks.Any(owner=>owner.Kind==StudioKind.Person && owner.Id==p.PersonId)
            ? p.PersonId : null, VisualNotes(p))).ToArray();
        return new(Join(source.Text,source.Context,instruction),materials);
    }

    private static string? VisualNotes(CreativePick pick)
    {
        var text = Join(pick.Source.Text,pick.Card?.Appearance);
        return pick.Source.Picture != null && text.Length == 0 ? null : text;
    }

    // Reconstruct from the frozen transfer, never current names.
    public static string Describe(CreativePick[] picks, Func<StudioKind,string> label) =>
        Join(picks.Select(p =>
        {
            var owner = p.Kind is StudioKind.Outfit or StudioKind.PersonView && p.PersonId != null
                ? picks.FirstOrDefault(x => x.Kind == StudioKind.Person && x.Id == p.PersonId) : null;
            var words = Join(p.Source.Text,p.Card?.ForText());
            return label(p.Kind) + " · " + (owner == null ? "" : owner.Name + " / ") + p.Name +
                (words.Length == 0 ? "" : "  " + words);
        }).ToArray());

    public static string Carry(CreativePiece piece, CreativePick[] picks, string instruction, Func<StudioKind,string> label) =>
        Join(piece.Text,piece.Context,Describe(picks,label),instruction);

    public static StudioImageReview? Review(CreativeTrip trip, ImageSession task)
    {
        if (trip.StructuredImage || trip.Destination != StudioArea.Image || trip.TargetSession != task.Frame ||
            trip.Picks.Length == 0 || trip.Picks.Any(p=> (uint)p.Kind >= Chinese.Length) || task.State == ImageState.Running ||
            task.ChatSource != null && trip.Source.Passage?.Excerpt != task.ChatSource.Excerpt) return null;
        foreach (var english in new[]{false,true})
        {
            string Label(StudioKind kind) => (english ? English : Chinese)[(int)kind];
            var block = Describe(trip.Picks,Label);
            var expected = Carry(trip.Source,trip.Picks,trip.Instruction,Label);
            var text = task.Draft;
            var exact = text.ReplaceLineEndings("\n") == expected.ReplaceLineEndings("\n");
            var cleaned = Join(trip.Source.Text,trip.Source.Context,trip.Instruction);
            if (!exact && (text.ReplaceLineEndings("\n") == cleaned.ReplaceLineEndings("\n") ||
                !block.Split('\n').Any(line => line.Contains(" · ",StringComparison.Ordinal) &&
                    text.ReplaceLineEndings("\n").Split('\n').Contains(line.TrimEnd('\r'))))) continue;
            // A partial match is only evidence to display. The editor starts with the ENTIRE
            // current text. No substring is removed from edited or ambiguous text.
            // A hand-written revision can also remove an earlier text-only instruction.
            // Preserve both text and selections for manual review in that case. Old
            // transfers could include two outfits for one person. Never guess a winner.
            if (!exact || trip.Picks.GroupBy(p=>p.Id).Any(g=>g.Count()>1) ||
                trip.Picks.Where(p=>p.Kind==StudioKind.Outfit && p.PersonId!=null)
                    .GroupBy(p=>p.PersonId).Any(g=>g.Count()>1))
                return new(trip.Id,task.Id,text,task.DraftPlan,block,text,task.DraftPlan,false);
            var current = task.DraftPlan.Materials;
            var proposals = Create(trip.Source,trip.Picks,trip.Instruction).Materials;
            var adjusted = current.Select(m =>
            {
                var prior = proposals.SingleOrDefault(p => p.Id == m.Id);
                return prior != null && m.Description == null && prior.Name == m.Name && prior.Sha256 == m.Sha256 &&
                    prior.Kind == m.Kind && prior.PersonId == m.PersonId ? prior : m;
            }).ToList();
            foreach (var p in proposals.Where(p => p.Sha256.Length == 0))
            {
                if (adjusted.Any(m => m.Id == p.Id || p.Kind == MaterialKind.Outfit && p.PersonId != null &&
                    m.Kind == MaterialKind.Outfit && m.PersonId == p.PersonId)) continue;
                adjusted.Add(p);
            }
            return new(trip.Id,task.Id,text,task.DraftPlan,block,cleaned,
                task.DraftPlan with { Materials = adjusted.ToArray() },true);
        }
        return null;
    }

    // Frozen spelling and order in StudioKind at .104, including its English locale.
    private static readonly string[] Chinese = ["人物","造型","设定","地点","道具","图片","段落","片段","镜头","对白","称谓","术语","画风"];
    private static readonly string[] English = ["Character","Outfit","Setting","Location","Prop","Picture","Paragraph","Clip","Shot","Dialogue","Form of address","Term","Style"];
}

public sealed record StudioImageReview(string TripId,string TaskId,string Before,ImagePlan BeforePlan,
    string Block,string Proposed,ImagePlan AfterPlan,bool Exact);

public sealed partial class ImageWorkspace
{
    // The undo snapshot and the draft share one atomic image-sessions.json write.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public Dictionary<string,StudioImageReview>? StudioRepairs { get; set; }

    public void ApplyStudioReview(StudioImageReview preview, string accepted)
    {
        var image = Active;
        if (image.Id != preview.TaskId || image.State == ImageState.Running ||
            image.Draft != preview.Before || image.DraftPlan != preview.BeforePlan ||
            StudioRepairs?.ContainsKey(image.Id) == true) throw new InvalidOperationException("Draft changed");
        (StudioRepairs ??= [])[image.Id] = preview with { Proposed = accepted };
        image.Draft = accepted;
        image.DraftPlan = preview.AfterPlan;
    }

    public bool CanRevertStudioReview(ImageSession image) =>
        StudioRepairs?.GetValueOrDefault(image.Id) is { } change && image.State != ImageState.Running &&
        image.Draft == change.Proposed &&
        JsonSerializer.Serialize(image.DraftPlan) == JsonSerializer.Serialize(change.AfterPlan);

    public void RevertStudioReview(string id)
    {
        var image = Active;
        if (image.Id != id || !CanRevertStudioReview(image)) throw new InvalidOperationException("Draft changed");
        var backup = StudioRepairs![id];
        image.Draft = backup.Before;
        image.DraftPlan = backup.BeforePlan;
        StudioRepairs.Remove(id);
    }
}
