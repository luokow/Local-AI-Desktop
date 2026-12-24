using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    // Supplied by MainPage so the existing user choice remains authoritative:
    // disabled exclusivity means keep the video model resident.
    public Func<bool>? AutoReleaseOwnedVideoModelEnabled { get; set; }

    // A manual unload keeps the service alive. Do not touch a reused server
    // or assume that another client's ComfyUI queue is empty.
    public async Task FreeVideoMemoryAsync()
    {
        if (IsGenerating || HasPendingWork || _serviceManager is null
            || !await _serviceManager.TryUnloadOwnedIdleModelsAsync())
            throw new InvalidOperationException(UiLanguage.Pick("只能在本应用启动的视频服务空闲时释放显存。", "Only an idle video service started by this app can release memory."));
        ShowWorkspaceNotice(UiLanguage.Pick("已请求释放显存，视频服务保持运行。", "Memory release requested. The video service is still running."));
    }

    /// <summary>
    /// Best-effort preparation for CPU-only review. It never stops ComfyUI,
    /// never unloads a reused listener, and never delays a completed clip.
    /// </summary>
    private async Task<bool> ReleaseOwnedVideoModelBeforeReviewAsync(CancellationToken cancellationToken)
    {
        if (AutoReleaseOwnedVideoModelEnabled?.Invoke() != true
            || _detaching
            || _pendingRestore is not null
            || _queue.Count != 0
            || _serviceManager is null)
            return false;

        try
        {
            return await _serviceManager.TryUnloadOwnedIdleModelsAsync(cancellationToken);
        }
        catch (Exception)
        {
            // Review is optional and a completed take must remain available if
            // ComfyUI refuses its best-effort memory release.
            return false;
        }
    }
}
