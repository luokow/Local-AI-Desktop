using QwenLocalChat.Core;

namespace QwenLocalChat.Tests;

public static class ComfyUiIdleReleaseContractTests
{
    // Contract: an automatic low-load release may only target a process created
    // by this client and only after ComfyUI explicitly reports an empty queue.
    public static void UnloadsOnlyOwnedAndConfirmedIdleService()
    {
        Assert(true, ComfyUiIdleReleasePolicy.CanUnload(ownsModel: true, hasRunningOrQueuedWork: false),
            "an owned service with an explicitly empty queue may unload its models");
        Assert(false, ComfyUiIdleReleasePolicy.CanUnload(ownsModel: false, hasRunningOrQueuedWork: false),
            "a reused service must never be unloaded by automatic post-generation cleanup");
        Assert(false, ComfyUiIdleReleasePolicy.CanUnload(ownsModel: true, hasRunningOrQueuedWork: true),
            "any running, pending, or indeterminate ComfyUI queue must block automatic cleanup");
    }

    private static void Assert(bool expected, bool actual, string message)
    {
        if (expected != actual) throw new InvalidOperationException(message);
    }
}
