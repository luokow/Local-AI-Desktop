using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private bool StillAdopted(CreativeShotRetakeDraft prepared) => AdoptedImage(prepared) != null;

    private CreativePiece? AdoptedImage(CreativeShotRetakeDraft prepared)
    {
        if (_sessionStore == null || prepared.ReturnId == null) return null;
        var book = new CreativeStudioStore(Path.GetFullPath(Path.Combine(_sessionStore.Path,"..",".."))).Load();
        var result = book.Returns.SingleOrDefault(x => x.Id == prepared.ReturnId);
        var trip = book.Trips.SingleOrDefault(t => t.Id == result?.TripId);
        return trip != null && book.Chosen(trip)?.Id == prepared.ReturnId &&
            result?.Output.Picture == prepared.ImageSha256 && trip.Source.Locator != null &&
            System.Text.Json.JsonSerializer.Deserialize<CreativeShotAnchor>(trip.Source.Locator) == prepared.Anchor
                ? result.Output : null;
    }

    internal async Task<bool> SaveStudioChoiceAsync(CreativeStudioStore store, CreativeStudio book,
        string sessionId, string returnId)
    {
        if (_sessions.Find(sessionId) is not { } session || session.CreativeShotRetake?.ReturnId != returnId)
        {
            store.Save(book);
            return false;
        }
        if (_clipOperation != null || IsRunning(sessionId) || IsQueued(sessionId))
            throw new InvalidOperationException(Pick("镜头已在处理，请先等它结束或取消任务。","Wait for the shot or cancel the job first."));
        if (session == ActiveSession) CaptureIntoSession(session);
        var edited = false;
        store.Save(book, () => edited = session.WithdrawCreativeRetake(returnId, () => _sessionStore!.Save(_sessions)));
        if (session == ActiveSession) await ApplySessionToUiAsync(session,preservePreview:true);
        SessionsChanged?.Invoke(this,EventArgs.Empty);
        return edited;
    }

    internal bool TryCreateCreativeShotAnchor(int shotNumber, VideoCue? cue,
        out CreativeShotAnchor? anchor, out string? reason)
    {
        anchor = null;
        reason = null;
        if (_sessions.Sessions.Count == 0 || ActiveSession.SelectedVersion is not { } selected)
        {
            reason = "shot-not-found";
            return false;
        }
        return CreativeShotAnchor.TryCreate(ActiveSession, selected, shotNumber, cue, out anchor, out reason);
    }

    internal async Task<CreativeShotFrame?> CaptureCreativeShotAsync(CreativeShotAnchor anchor, CancellationToken token)
    {
        if (!CreativeShotLocator.TryResolve(_sessions, anchor, out var resolved, out var reason) || resolved is null)
        {
            ShowVersionMessage(Pick("来源镜头已变化，请重新选择。", "The source shot changed. Select it again."));
            return null;
        }
        if (!File.Exists(resolved.Version.OutputPath))
        {
            ShowVersionMessage(Pick("原视频已找不到，请恢复后重试。", "The source video is missing. Restore it, then try again."));
            return null;
        }
        var digest = await VideoVersionFiles.DigestAsync(resolved.Version.OutputPath, token);
        if (anchor.SourceOutputSha256 is { Length: > 0 } expected && !string.Equals(expected, digest, StringComparison.OrdinalIgnoreCase))
        {
            ShowVersionMessage(Pick("原视频已被替换，未取帧。", "The source video was replaced; no frame was extracted."));
            return null;
        }
        var root = _sessionStore is null ? null : Path.GetDirectoryName(_sessionStore.Path);
        if (string.IsNullOrWhiteSpace(root)) throw new InvalidOperationException("video-session-store-missing");
        var folder = Path.Combine(root, "video-clips");
        Directory.CreateDirectory(folder);
        var frame = Path.Combine(folder, $"creative-shot-{Guid.NewGuid():N}.png");
        try
        {
            await new VideoClipProcessor(CurrentProfile.Service.ComfyUiRoot).FrameAsync(resolved.Version, frame,
                VideoClipProcessor.FrameTime(anchor.PlaybackPosition(resolved.Version)), token);
            var frameHash = await VideoVersionFiles.DigestAsync(frame, token);
            return new(anchor, frame, frameHash);
        }
        catch
        {
            try { if (File.Exists(frame)) File.Delete(frame); } catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
            throw;
        }
    }

    internal async Task<bool> PrepareCreativeShotRetakeAsync(CreativeShotAnchor anchor, string adoptedImagePath,
        string adoptedImageSha256, string returnId, CancellationToken token)
    {
        if (!StudioFirstFrame) throw new InvalidOperationException(Pick("当前模型不支持首帧。已保留修图，请选择支持首帧的视频模型。","Choose a video model that supports first frames. The edit is kept."));
        if (!CreativeShotLocator.TryResolve(_sessions, anchor, out var resolved, out _) || resolved is null ||
            !StillSelected(resolved.Session, resolved.Version) || !File.Exists(adoptedImagePath))
        {
            ShowVersionMessage(Pick("来源已变化或修图不存在，未改动草稿。", "The source changed or the edited image is missing; the draft was not changed."));
            return false;
        }
        var actual = await VideoVersionFiles.DigestAsync(adoptedImagePath, token);
        if (!string.Equals(actual, adoptedImageSha256, StringComparison.OrdinalIgnoreCase))
        {
            ShowVersionMessage(Pick("修图文件已被替换，未改动草稿。", "The edited image was replaced; the draft was not changed."));
            return false;
        }
        if (!StillSelected(resolved.Session, resolved.Version) || IsActiveSessionGenerating || IsActiveSessionQueued) return false;
        FlushActiveDraft();
        var command = Pick($"只重拍第{anchor.ShotNumber}镜，", $"Reshoot shot {anchor.ShotNumber}, ");
        var prepared = new CreativeShotRetakeDraft(anchor,adoptedImagePath,adoptedImageSha256,command,returnId);
        if (!StillAdopted(prepared)) return false;
        if (!resolved.Session.PrepareCreativeShotRetake(prepared,out var reason))
        {
            if (reason == "pending-retake") throw new InvalidOperationException(Pick(
                "请先撤销上次首帧选用，保留原草稿。","Undo the previous frame selection first to protect the draft."));
            return false;
        }
        await ApplySessionToUiAsync(resolved.Session, preservePreview: true);
        PersistSessions();
        ShowClipEditor();
        ShowVersionMessage(Pick("已把修正版作为这一镜的首帧；可补充动作，确认后再点生成。原片和原草稿均保留。",
            "The edited image is this shot's first frame. Add action if needed, then choose Generate. The original take and draft are kept."));
        return true;
    }
}
