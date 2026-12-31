using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    internal event Action? HomeParametersChanged;

    internal sealed record HomeDraft(VideoSession Owner, string? Api, VideoModelProfile Profile,
        VideoGenerationSettings Defaults, VideoGenerationOverrides? Saved, VideoGenerationOverrides Displayed,
        bool SupportsTuning, bool CanEdit)
    {
        internal VideoGenerationSettings Values => Displayed.ApplyTo(Defaults);
        internal bool Remote => Api != null;
        internal VideoGenerationCapabilities Limits => ParameterLimits(Profile.Capabilities, Remote);
    }

    internal HomeDraft? HomeParameters()
    {
        if (_detaching || _sessions.Sessions.Count == 0 || _profileProvider == null || _settingsProvider == null) return null;
        return new(ActiveSession, ActiveSession.ApiScopeId, CurrentProfile, CurrentSettings, ActiveSession.JobOverrides,
            ReadJobOverrides(), SupportsH3Lora && !IsApiVideoDraft,
            !IsActiveSessionGenerating && !IsActiveSessionQueued && !_preparingTake && ActiveSession.ApiPending == null);
    }

    // API widths and heights are hints; a local model's pixel/step budget is unrelated
    // to the remote frame levels. The studio and the home editor must keep the same values.
    private static VideoGenerationCapabilities ParameterLimits(VideoGenerationCapabilities local, bool remote)
        => !remote ? local : local with
        {
            MinimumDimension = VideoGenerationSettings.MinimumDimension,
            MaximumDimension = VideoGenerationSettings.MaximumDimension,
            MaximumPixels = VideoGenerationSettings.MaximumDimension * VideoGenerationSettings.MaximumDimension,
            DimensionStep = 1, MinimumDurationSeconds = VideoApiPlan.MinimumSeconds,
            MaximumDurationSeconds = VideoApiPlan.MaximumSeconds
        };

    internal string? CommitHomeParameters(HomeDraft opened, VideoGenerationSettings next, bool automaticDuration,
        string quality, bool reset)
    {
        if (!opened.CanEdit || _sessionStore == null || HomeParameters() != opened)
            return L("当前稿或模型已变更，请重新打开参数。", "The draft or model changed. Reopen parameters.");
        var before = opened.Values;
        var saved = opened.Saved;
        var owner = opened.Owner;
        // Saving a single field must not freeze every inherited setting or replace a workflow.
        var draft = DraftOverrides(opened.Displayed);
        var edited = draft with
        {
            Width = reset ? null : next.Width != before.Width ? next.Width : draft.Width,
            Height = reset ? null : next.Height != before.Height ? next.Height : draft.Height,
            DurationSeconds = reset ? null : next.DurationSeconds != before.DurationSeconds || !automaticDuration && opened.Displayed.UsesAutomaticDuration()
                ? next.DurationSeconds : draft.DurationSeconds,
            AutomaticDuration = automaticDuration,
            Steps = opened.Remote ? draft.Steps : reset ? null : next.Steps != before.Steps ? next.Steps : draft.Steps,
            QualityMode = quality,
            RandomSeed = reset ? null : next.RandomSeed != before.RandomSeed ? next.RandomSeed : draft.RandomSeed,
            Seed = reset ? null : next.Seed != before.Seed ? next.Seed : draft.Seed,
            LoraEnabled = !opened.SupportsTuning ? draft.LoraEnabled : reset ? null
                : next.LoraEnabled != before.LoraEnabled ? next.LoraEnabled : draft.LoraEnabled,
            LoraStrength = !opened.SupportsTuning ? draft.LoraStrength : reset ? null
                : next.LoraStrength != before.LoraStrength ? next.LoraStrength : draft.LoraStrength,
        };
        if (!reset && next == before && quality == opened.Displayed.QualityMode &&
            automaticDuration == opened.Displayed.UsesAutomaticDuration()) return null;

        var applied = edited.ApplyTo(opened.Defaults);
        if (opened.Limits.Validate(applied).Count != 0 || applied.Validate().Count != 0)
            return L("参数超出当前模型的范围。", "Parameters are outside the model limits.");
        var previousTime = owner.UpdatedAt;
        owner.JobOverrides = edited;
        owner.UpdatedAt = DateTimeOffset.Now;
        if (!SaveCurrentHistory())
        {
            owner.JobOverrides = saved;
            owner.UpdatedAt = previousTime;
            return L("视频参数未保存，已保留原值。", "Video parameters were not saved. Previous values retained.");
        }
        RestoreDraftParameters(edited);
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        return null;
    }
}
