using System.Text.Json;
using QwenLocalChat.Captions;

namespace QwenLocalChat.Core;

/// <summary>One manually confirmed subtitle export.  Withdrawing only removes the
/// association; the rendered media and SRT remain intact for later inspection.</summary>
public sealed record CreativeCaptionExport(string Id, string? WorkId, CreativePiece? Origin,
    CreativePiece Output, CreativePiece? Version, string SrtPath, string SrtSha256,
    DateTimeOffset Time, bool Withdrawn = false);

public sealed partial class CreativeStudio
{
    public List<CreativeCaptionExport> CaptionExports { get; init; } = [];

    public CreativeCaptionExport RememberCaptionExport(string? workId, CreativePiece? origin,
        CreativePiece output, CreativePiece? version, string srtPath, string srtSha256,
        DateTimeOffset time, string? id = null)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(srtPath);
        if (output.Cue is null || output.Area != StudioArea.Translation ||
            srtSha256 is not { Length: 64 } || !srtSha256.All(char.IsAsciiHexDigit) ||
            version is { Area: not StudioArea.Video }) throw new InvalidOperationException();
        var key = id ?? Guid.NewGuid().ToString("N");
        if (!Guid.TryParseExact(key, "N", out _) || CaptionExports.Any(item => item.Id == key))
            throw new InvalidOperationException();
        var export = new CreativeCaptionExport(key, workId, origin, output, version, srtPath, srtSha256.ToLowerInvariant(), time);
        CaptionExports.Insert(0, export);
        return export;
    }

    // A comparison export need not be the wording currently adopted in the work.
    public bool? CaptionInUse(CreativeCaptionExport export)
    {
        if (export.Origin==null) return null;
        var source=Trips.FirstOrDefault(t=>t.WorkId==export.WorkId && t.Source.Matches(export.Origin) &&
            t.Destination==StudioArea.Translation && t.TargetSession==export.Output.Session);
        return source==null ? null : Chosen(source)?.Output.Matches(export.Output)==true;
    }

    // Return preview defaults only. The normal transfer dialog is still the sole writer.
    public CreativeTrip? NextCaption(CreativeCaptionExport export,VideoSession owner,EditableCaptionTrack track)
    {
        if (export.Withdrawn || export.Version is not { Locator:{ } locator } here || here.Session!=owner.Id ||
            JsonSerializer.Deserialize<CreativeShotAnchor>(locator) is not { SubtitleCue:{ } cue } at ||
            owner.Versions.FirstOrDefault(v=>v.Id==at.VersionId) is not { Edit.Film:{ } film } version ||
            at.SessionId!=owner.Id || at.SourceOutputPath!=version.OutputPath || here.Version!=version.OutputSha256 ||
            at.SourceOutputSha256!=here.Version || film.Id!=track.Film.Id || !File.Exists(version.OutputPath) ||
            track.Sources.Any(s=>!File.Exists(s.Path))) return null;
        var prior = Trips.FirstOrDefault(t=>t.Destination==StudioArea.Translation && t.WorkId==export.WorkId &&
            t.TargetSession==export.Output.Session && t.Source.Matches(export.Origin));
        if (prior==null) return null;
        var index=Array.IndexOf(track.Cues,cue);
        if (index<0 || index+1>=track.Cues.Length) return null;
        var next=track.Cues[index+1];
        var clock=film.ShotClock();
        for (int i=0;i<film.Scenes.Length;i++)
        {
            if (clock.Shows(i,next) &&
                CreativeShotAnchor.TryCreate(owner,version,i+1,next,out var target,out _) && target!=null)
            {
                var piece=new CreativePiece(StudioArea.Video,owner.Id,CreativeShotAnchor.ItemKey(version.Id,film,i+1),
                    here.Version,here.Caption,next.Text,Locator:JsonSerializer.Serialize(target),
                    Cue:new(next.Start,next.End,next.Text),VersionLabel:$"#{i+1} · {version.Id[..Math.Min(7,version.Id.Length)]}");
                return prior with { Source=piece, Instruction="",
                    Picks=prior.Picks.Where(p=>p.Kind is StudioKind.Term or StudioKind.Address).ToArray() };
            }
        }
        return null;
    }

    public CreativeCaptionExport SetCaptionExportWithdrawn(string id, bool withdrawn)
    {
        var index = CaptionExports.FindIndex(item => item.Id == id);
        if (index < 0) throw new InvalidOperationException();
        return CaptionExports[index] = CaptionExports[index] with { Withdrawn = withdrawn };
    }
}
