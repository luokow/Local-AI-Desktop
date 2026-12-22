namespace QwenLocalChat.Core;

/// <summary>
/// States the minimum safety contract for automatic ComfyUI model unloading.
/// A service discovered on the configured port is never automatically changed.
/// </summary>
public static class ComfyUiIdleReleasePolicy
{
    public static bool CanUnload(bool ownsModel, bool hasRunningOrQueuedWork)
        => ownsModel && !hasRunningOrQueuedWork;
}
