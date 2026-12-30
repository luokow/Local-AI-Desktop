using Microsoft.UI.Xaml;
using QwenLocalChat.Core;
using System.Text.Json;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    internal string StudioRuntime => CurrentProfile.Service.ComfyUiRoot;
    internal event Action? StudioRequested;

    private void StudioShot_Click(object sender, RoutedEventArgs e) => StudioRequested?.Invoke();

    internal bool StudioFirstFrame => CurrentProfileOrNull()?.EffectiveMedia.FirstFrame == true;
    internal int StudioPictureLimit => CurrentProfileOrNull()?.EffectiveMedia.MaxReferenceImages ?? 0;
    internal void NewStudioScript(string text, CreativeTiming? timing, (string Path, string Sha256)[]? references = null,
        ChatReference? chat = null, Action<string, Action>? commit = null)
    {
        if (_sessionStore == null) throw new InvalidOperationException();
        FlushPendingTransferSource();
        if (references != null && references.Length > StudioPictureLimit)
            throw new InvalidOperationException(Pick($"请减少参考图，最多 {StudioPictureLimit} 张。",$"Choose up to {StudioPictureLimit} reference images."));
        var window = CreateTransferredDraft(target =>
        {
            target.DraftChatSource = chat;
            if (references is { Length: > 0 }) target.SetTransferredImages(references, firstFrame: false);
            target.DraftPrompt = timing == null ? text : Pick(
                $"字幕 {timing.Start:0.###} 至 {timing.End:0.###} 秒\n{text}",
                $"Subtitle {timing.Start:0.###} – {timing.End:0.###} s\n{text}");
            target.Title = VideoSession.SuggestTitle(text);
        }, commit);
        _studioEntrySessions.Add(window.Id);
        _ = ApplySessionToUiAsync(window);
        SessionsChanged?.Invoke(this,EventArgs.Empty);
    }

    private static string StudioShotTitle(VideoSession owner,int number) =>
        Pick($"第 {number} 镜 · ",$"Shot {number} · ") + owner.Title;

    private static string StudioRevision(VideoSession owner,VideoClipVersion version)
    {
        var revision = owner.Versions.ToList().IndexOf(version)+1;
        return Pick($"第 {revision} 版",$"Version {revision}");
    }

    internal CreativePiece DescribeStudioShot(CreativePiece piece)
    {
        if (piece.Locator == null || JsonSerializer.Deserialize<CreativeShotAnchor>(piece.Locator) is not { ShotNumber: > 0 } shot ||
            !CreativeShotLocator.TryResolve(_sessions,shot,out var found,out _) || found == null)
            throw new InvalidDataException(Pick("这一镜已更改，请重新选择。","This shot changed. Select it again."));
        return piece with { Caption=StudioShotTitle(found.Session,shot.ShotNumber),VersionLabel=StudioRevision(found.Session,found.Version) };
    }

    internal async Task<CreativePiece?> CurrentPieceAsync()
    {
        FlushActiveDraft();
        var session = ActiveSession;
        if (session.SelectedVersion is not { } version)
        {
            if (string.IsNullOrWhiteSpace(session.DraftPrompt)) return null;
            return new(StudioArea.Video,session.Id,"draft",CreativePiece.Digest(session.DraftPrompt),
                session.Title,session.DraftPrompt);
        }
        var metadata = version.Edit?.Film;
        var index = metadata == null ? 0 : Math.Clamp(_selectedStripShot,0,metadata.Scenes.Length - 1);
        var number = index+1;
        var caption = session.Title;
        var line = version.Request?.Prompt ?? "";
        var seconds = Math.Max(0,PreviewPosition().TotalSeconds);
        var digest = await VideoVersionFiles.DigestAsync(version.OutputPath, CancellationToken.None);
        if (version.OutputSha256 is { Length: > 0 } hash && !hash.Equals(digest,StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException(Pick("原片已变更，请重新选择。","The source film changed. Select it again."));
        if (!StillSelected(session,version)) return null;
        CreativeShotAnchor address;
        CreativeTiming? timing = null;
        string item;
        if (metadata != null)
        {
            var clock = metadata.ShotClock();
            var start = clock.Seconds[index];
            var end = clock.Seconds[index+1];
            item = CreativeShotAnchor.ItemKey(version.Id,metadata,number);
            var cues = metadata.DisplayedCaptions().Where(c => clock.Shows(index,c)).ToArray();
            var cue = cues.FirstOrDefault(c=>c.Start<=seconds && seconds<c.End) ?? cues.FirstOrDefault();
            if (!TryCreateCreativeShotAnchor(number,cue,out var anchor,out _) || anchor == null)
                throw new InvalidDataException(Pick("这一镜缺少原片。","Source shot unavailable."));
            address = anchor with { SourceOutputSha256 = digest };
            caption = StudioShotTitle(session,number);
            line = cue?.Text ?? metadata.Scenes[index].Action;
            timing = new(cue?.Start ?? start,cue?.End ?? end,cue?.Text ?? "");
        }
        else
        {
            if (seconds >= _clipSeconds) seconds = 0;
            address = new(session.Id,version.Id,version.Id,0,seconds,version.OutputPath,digest);
            item = $"{version.Id}/0/{seconds:R}";
            caption = Pick($"片段 {seconds:0.##} 秒 · ",$"Clip {seconds:0.##} s · ") + caption;
            if (_clipSeconds > 0) timing = new(0,_clipSeconds,"");
        }
        // The key identifies the whole shot even when playback or a cue starts later.
        return new(StudioArea.Video,session.Id,item,
            digest,caption,line,Locator:JsonSerializer.Serialize(address),Cue:timing,
            VersionLabel:StudioRevision(session,version));
    }

    internal VideoCue[] StudioCaptions(CreativePiece piece)
    {
        if (piece.Locator == null || JsonSerializer.Deserialize<CreativeShotAnchor>(piece.Locator) is not { ShotNumber: > 0 } anchor ||
            !CreativeShotLocator.TryResolve(_sessions,anchor,out var found,out _) || found?.Version.Edit?.Film is not { } film) return [];
        var clock = film.ShotClock();
        return film.DisplayedCaptions().Where(c=>clock.Shows(anchor.ShotNumber-1,c)).ToArray();
    }

    internal CreativeShotAnchor StudioCueAnchor(CreativeShotAnchor shot,VideoCue cue)
    {
        if (CreativeShotLocator.TryResolve(_sessions,shot,out var found,out _) && found != null &&
            CreativeShotAnchor.TryCreate(found.Session,found.Version,shot.ShotNumber,cue,out var selected,out _) &&
            selected != null) return selected with { SourceOutputSha256=shot.SourceOutputSha256 };
        throw new InvalidDataException(Pick("这一镜已更改，请重新选择。","This shot changed. Select it again."));
    }

    internal async Task<bool> StudioSourceExistsAsync(CreativePiece piece)
    {
        var session = _sessions.Find(piece.Session);
        if (session == null) return false;
        if (piece.Item == "draft")
            return CreativePiece.Digest(session.DraftPrompt) == piece.Version;
        if (piece.Locator == null) return false;
        var anchor = JsonSerializer.Deserialize<CreativeShotAnchor>(piece.Locator);
        if (anchor == null || anchor.SessionId != session.Id ||
            !CreativeShotLocator.TryResolve(_sessions,anchor,out var found,out _) || found == null ||
            !File.Exists(found.Version.OutputPath)) return false;
        var hash = await VideoVersionFiles.DigestAsync(found.Version.OutputPath,CancellationToken.None);
        return hash.Equals(piece.Version,StringComparison.OrdinalIgnoreCase);
    }

    internal string SourceVideoFile(CreativePiece piece)
    {
        if (piece.Locator == null || JsonSerializer.Deserialize<CreativeShotAnchor>(piece.Locator) is not { } source ||
            source.SessionId != piece.Session || !CreativeShotLocator.TryResolve(_sessions,source,out var found,out _) || found == null)
            throw new InvalidOperationException(Pick("原片已不可用。","The original clip is unavailable."));
        return found.Version.OutputPath;
    }

    internal QwenLocalChat.Captions.EditableCaptionTrack? EditableTrack(CreativePiece? source, string text)
    {
        if (source?.Locator == null || JsonSerializer.Deserialize<CreativeShotAnchor>(source.Locator) is not { SubtitleCue: { } cue } anchor ||
            !CreativeShotLocator.TryResolve(_sessions,anchor,out var match,out _) || match == null ||
            _sessions.Find(source.Session) is not { } owner || anchor.SessionId != owner.Id) return null;
        return QwenLocalChat.Captions.EditableCaptionTrack.Replace(owner,match.Version,cue,text);
    }

    internal CreativePiece? KeepCaptionVersion(CreativePiece? source,string? destination,QwenLocalChat.Captions.CaptionRenderResult result,
        QwenLocalChat.Captions.EditableCaptionTrack? track=null)
    {
        if (_detaching) return null;
        var owner = _sessions.Find(destination ?? source!.Session);
        if (owner == null) return null;
        VideoClipVersion? added;
        if (destination != null)
        {
            if (owner.Versions.Count > 0) return null;
            added = owner.RecordCaptionCopy(result.OutputPath,result.OutputSha256);
        }
        else
        {
            var anchor = JsonSerializer.Deserialize<CreativeShotAnchor>(source!.Locator!)!;
            if (!CreativeShotLocator.TryResolve(_sessions,anchor,out var found,out _) || found == null) return null;
            var meta = result.Metadata;
            var film = track == null ? null : track.Film with { Rendered = track.Film.RenderTiming(meta,track.Cues) };
            added = owner.RecordEdit(found.Version,result.OutputPath,result.OutputSha256,
                new(found.Version.Id,new(),meta.Width,meta.Height,meta.DurationSeconds,meta.HasAudio,film),select:false);
        }
        if (added == null) return null;
        PersistSessions();
        SessionsChanged?.Invoke(this,EventArgs.Empty);
        CreativeShotAnchor? address;
        if (track is null || destination != null)
            address = new(owner.Id,added.Id,added.Id,0,source?.Cue?.Start ?? 0,added.OutputPath,result.OutputSha256);
        else
        {
            var original = JsonSerializer.Deserialize<CreativeShotAnchor>(source!.Locator!)!;
            var index = Array.IndexOf(track.Prior,original.SubtitleCue);
            if (index < 0 || !CreativeShotAnchor.TryCreate(owner,added,original.ShotNumber,track.Cues[index],
                out address,out _) || address == null) return null;
        }
        var cue=address.SubtitleCue;
        return new(StudioArea.Video,owner.Id,$"{added.Id}/{address.ShotNumber}/{address.PositionSeconds:R}",
            result.OutputSha256,Pick("字幕版","Subtitled copy"),cue?.Text ?? "",
            Locator:JsonSerializer.Serialize(address),Cue:cue==null ? null : new(cue.Start,cue.End,cue.Text));
    }

    internal async Task<bool> LocateStudioSourceAsync(CreativePiece piece)
    {
        if (!await StudioSourceExistsAsync(piece)) return false;
        if (ActiveSession.Id != piece.Session)
        {
            if (!_sessions.TryActivate(piece.Session,CaptureIntoSession,out var activated)) return false;
            _watchRequestedFor = null;
            SetJobParametersExpanded(false,focus:false);
            await ApplySessionToUiAsync(activated);
            if (ActiveSession != activated) return false;
            PersistSessions();
            SessionsChanged?.Invoke(this,EventArgs.Empty);
        }
        if (piece.Locator == null)
        {
            if (piece.Item=="draft") OpenVideoPromptEditor();
            return true;
        }
        var target = JsonSerializer.Deserialize<CreativeShotAnchor>(piece.Locator)!;
        var session = ActiveSession;
        if (session.SelectedVersionId != target.VersionId)
        {
            if (!session.SelectVersion(target.VersionId)) return false;
            ClearVideoPreview();
            UpdateVideoResultPresentation();
            PersistSessions();
            SessionsChanged?.Invoke(this,EventArgs.Empty);
        }
        if (session.SelectedVersion is not { } selected) return false;
        await TryOpenVersionAsync(selected.OutputPath,session.Id);
        if (ActiveSession != session || session.SelectedVersion != selected || selected.Id != target.VersionId) return false;
        _selectedStripShot = Math.Max(0,target.ShotNumber-1);
        if (target.ShotNumber > 0 && selected.Edit?.Film is { Scenes.Length: > 1 })
            _shotStripExpanded = true;
        if (VideoPreview.MediaPlayer?.PlaybackSession is { } playback)
        {
            VideoPreview.MediaPlayer.Pause();
            SeekPreview(playback,target.PlaybackPosition(selected));
        }
        UpdatePreviewTimeline();
        RefreshShotStrip();
        // The still at a shot boundary may precede the selected caption. SeekPreview
        // also presents the decoded frame when native playback is paused.
        return true;
    }
}
