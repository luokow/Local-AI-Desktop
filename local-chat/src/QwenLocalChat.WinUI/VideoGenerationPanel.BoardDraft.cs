using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    internal VideoGenerationCapabilities? BoardCaps => CurrentProfileOrNull()?.Capabilities;
    internal bool CanFilmBoard => StudioFirstFrame && SupportsH3Lora;
    internal bool IsBoardPreview(CreativeShotAnchor anchor) =>
        CreativeShotLocator.TryResolve(_sessions,anchor,out var found,out _) &&
        found?.Version.Edit?.Film?.BoardPreview == true;

    internal async Task<string> CreateBoardDraftAsync(VideoStoryboardDraft draft,string title,bool preview,
        Action<string,Action> commit)
    {
        if (_sessionStore == null || !preview && (!CanFilmBoard ||
            draft.ToStory(CurrentProfile.Capabilities,UiLanguage.IsEnglish) is not { Error: VideoEditReason.None }))
            throw new InvalidOperationException(Pick("请核对分镜、时长和当前模型。","Check the shots, duration and current model."));
        if (draft.Shots.Length < 2 || draft.Shots.Any(s => s.OpeningFrame is not { Valid:true } image ||
            !ImageSessionStore.Matches(image.Path,image.Sha256))) throw new InvalidDataException("source-changed");
        FlushPendingTransferSource();
        var parameters = ReadJobOverrides() with { AutomaticDuration=true, AutomaticMedia=false };
        var owner = CreateTransferredDraft(target =>
        {
            target.Title = VideoSession.SuggestTitle(title);
            target.ConditioningMode = VideoMediaCapabilities.ToId(VideoConditioningMode.FirstFrame);
            target.FirstFramePath = draft.Shots[0].OpeningFrame!.Path;
            target.DraftPrompt = draft.ToPrompt(UiLanguage.IsEnglish);
            target.StoryboardDraft = draft;
            target.JobOverrides = parameters;
        }, commit);
        _watchRequestedFor = null;
        _studioEntrySessions.Add(owner.Id);
        SetJobParametersExpanded(false,focus:false);
        await ApplySessionToUiAsync(owner);
        SessionsChanged?.Invoke(this,EventArgs.Empty);
        return owner.Id;
    }
}
