using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    // Supplied by MainPage so the existing user choice remains authoritative:
    // disabled exclusivity means keep the video model resident.
    public Func<bool>? AutoReleaseOwnedVideoModelEnabled { get; set; }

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
