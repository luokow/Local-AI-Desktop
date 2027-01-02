using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private readonly PromptDraftHistory _promptHistory = new();
    private bool _editingPromptFields;

    private static string PromptFieldCaption(StarterWorkspace area) => area == StarterWorkspace.Hanhua
        ? Pick("术语模板与试填…", "Glossary templates…") : Pick("提示词模板与试填…", "Prompt templates…");

    private void AttachPromptFields(Button anchor, StarterWorkspace area)
    {
        if (anchor.Flyout is not MenuFlyout menu) return;
        var entry = Identify(new MenuFlyoutItem { Text = PromptFieldCaption(area) }, area + "PromptFields");
        string? owner = null;
        menu.Opening += (_, _) => owner = MenuSessionId;
        entry.Click += (_, _) =>
        {
            var id = owner;
            DispatcherQueue.TryEnqueue(() =>
            {
                if (!_disposed && area == CurrentStarterWorkspace && id != null && id == MenuSessionId)
                    OpenPromptFields();
            });
        };
        if (area == StarterWorkspace.Chat) menu.Items.Add(entry);
        else menu.Items.Insert(0, entry);
    }

    private PromptDraft? CurrentPromptDraft()
    {
        if (_disposed || !IsLoaded || _shared.Paths == null || _choosingSource || SettingsPanel.IsHitTestVisible ||
            ExpandedEditorOverlay.IsHitTestVisible || ClosePromptOverlay.IsHitTestVisible ||
            ActivityDrawer.IsOpen || MenuSessionId is not string id) return null;
        var area = CurrentStarterWorkspace;
        switch (area)
        {
            case StarterWorkspace.Chat when _restoreSessions is { IsCompletedSuccessfully: true }
                && !InputBox.IsReadOnly && _chatBrowse?.IsPreview(id, InputBox.Text) != true:
                return new(area, id, "chat", PromptLines(InputBox.Text), _sessions.Active.ApiScopeId);
            case StarterWorkspace.Image when ShowingImages && !ImagePrompt.IsReadOnly &&
                _images?.Active is { } image && image != _runningImage && !_imagePromptHistory.IsPreview(id, ImagePrompt.Text):
                return new(area, id, "image", PromptLines(ImagePrompt.Text), image.ApiScopeId);
            case StarterWorkspace.Video:
                return VideoPanel.ReadPromptDraft(IsStudioHome ? StudioPrompt : null);
            case StarterWorkspace.Hanhua:
                return HanhuaPanel.ReadGlossaryDraft();
            default:
                return null;
        }
    }

    internal static string PromptLines(string text) => text.Replace("\r\n", "\n").Replace('\r', '\n');

    internal static bool FillPromptBox(TextBox box, string text)
    {
        var before = box.Text;
        if (!box.IsEnabled || box.IsReadOnly || text.Contains('\0') || (box.MaxLength > 0 && text.Length > box.MaxLength))
            return false;
        box.Text = text;
        if (PromptLines(box.Text) == text)
        {
            box.Select(box.Text.Length, 0);
            return true;
        }
        box.Text = before;
        return false;
    }

    private bool WritePromptDraft(string text)
    {
        // As in CommitExpandedEditorDraft, a switch or close may happen
        // before TextChanged copies a home edit into the owning draft.
        switch (CurrentStarterWorkspace)
        {
            case StarterWorkspace.Chat:
                return FillPromptBox(InputBox, text);
            case StarterWorkspace.Image:
                if (_images == null || !FillPromptBox(ImagePrompt, text)) return false;
                CaptureImageDraft(_images.Active);
                return true;
            case StarterWorkspace.Video:
                var home = IsStudioHome;
                if (!VideoPanel.FillPromptDraft(text, home ? StudioPrompt : null)) return false;
                if (home)
                {
                    _writingOnHome = VideoPanel.ActiveSession.Id;
                    VideoPanel.HomePrompt = StudioPrompt.Text;
                }
                return true;
            case StarterWorkspace.Hanhua:
                return HanhuaPanel.FillGlossaryDraft(text, IsStudioHome);
            default:
                return false;
        }
    }

    private async void OpenPromptFields()
    {
        if (_disposed || _editingPromptFields) return;
        _editingPromptFields = true;
        try
        {
            var original = CurrentPromptDraft();
            var title = PromptFieldCaption(CurrentStarterWorkspace).TrimEnd('…');
            if (original == null)
            {
                var unavailable = ChatDialog(title, new StackPanel { Children =
                {
                    ArtNote(Pick("当前草稿暂时无法编辑。请检查历史预览、排队状态或记录读取提示。",
                        "Draft unavailable. Check for history preview, queued work or a history error."), "PromptUnavailable")
                } }, "");
                unavailable.CloseButtonText = Pick("关闭", "Close");
                await unavailable.ShowAsync();
                return;
            }
            var revisionStore = new PromptRevisionStore(Path.Combine(_shared.Paths!.LocalChatRoot, "data"), original.Workspace);
            var form = new PromptForm(this, original, revisionStore, _promptHistory.Last(original));
            var dialog = ChatDialog(title, form.Body, Pick("填入草稿", "Fill draft"));
            form.Connect(dialog);
            await dialog.ShowAsync();
        }
        catch (Exception error) when (error is InvalidOperationException or System.Runtime.InteropServices.COMException)
        {
            if (!_disposed) ShowQuickModelError(Pick("无法打开试填，请关闭其他弹窗再试。",
                "Could not open the editor. Close other dialogs and try again."));
        }
        finally { _editingPromptFields = false; }
    }

    private IEnumerable<(string Key, string Label, string Body)> PromptSources(StarterWorkspace area)
    {
        var shortcuts = StarterController.ItemsFor(area);
        foreach (var item in shortcuts)
            if (!StarterController.ShowingFallback(area) && !string.IsNullOrWhiteSpace(item.Prompt))
                yield return ("starter-" + item.Id, Pick("快捷模块  ", "Shortcut  ") + item.Name, item.Prompt);

        if (area == StarterWorkspace.Chat && _instructionPresetStore != null)
        {
            var presets = _instructionPresetStore.Load(out var warning);
            if (warning != null) throw new IOException();
            foreach (var preset in presets)
                yield return (preset.Id, Pick("指令副本  ", "Instruction copy  ") + preset.Name, preset.Instruction);
        }
        if (area == StarterWorkspace.Video)
        {
            var phrases = VideoPanel.CurrentPhrases();
            foreach (var phrase in VideoPromptTemplatePhrases.Editors)
                yield return ("phrase-" + phrase.Key, Pick("视频模板  ", "Video  ") +
                    RuntimeSettingsPanel.PhraseEditorLabel(phrase), phrase.Read(phrases));
        }
    }
}

public sealed partial class VideoGenerationPanel
{
    // A manual full-body edit takes precedence over the four slots. Never
    // change a hidden slot and thereby invalidate the hand-edited body.
    internal PromptDraft? ReadPromptDraft(TextBox? home)
    {
        if (_detaching || _applyingSession || IsActiveSessionGenerating || IsActiveSessionQueued ||
            _promptBrowsers.Any(pair => pair.Value.IsPreview(ActiveSession.Id, pair.Key.Text))) return null;
        var body = HasAppliedTemplate && _assembledOverride != null;
        var box = HasAppliedTemplate ? ExtraActionBox : home ?? VideoPromptInput;
        if (box.IsReadOnly || !box.IsEnabled || home != null && HasAppliedTemplate) return null;
        var key = body ? "body" : HasAppliedTemplate ? "action" : "description";
        return new(StarterWorkspace.Video, ActiveSession.Id, key,
            MainPage.PromptLines(body ? _assembledOverride! : box.Text), ActiveSession.ApiScopeId + "\n" + _appliedTemplate);
    }

    internal bool FillPromptDraft(string text, TextBox? home)
    {
        if (HasAppliedTemplate && _assembledOverride != null)
        {
            if (text.Contains('\0')) return false;
            _assembledOverride = text;
            UpdateAssembledOverrideHint();
            ScheduleDraftPersist();
            return true;
        }
        return MainPage.FillPromptBox(HasAppliedTemplate ? ExtraActionBox : home ?? VideoPromptInput, text);
    }
}

public sealed partial class HanhuaPanel
{
    private string? _glossaryOnHome;

    internal void ConnectPromptFields(string caption, Action open)
    {
        GlossaryPromptFields.Content = caption;
        AutomationProperties.SetName(GlossaryPromptFields, caption);
        GlossaryPromptFields.Click += (_, _) => open();
    }

    internal PromptDraft? ReadGlossaryDraft()
    {
        var owner = ActiveSession;
        if (_shuttingDown || _suppressGlossary || _glossaryOwner != owner.Id || HanhuaGlossaryBox.IsReadOnly ||
            IsRunning(owner.Id) || IsQueued(owner.Id) || _sessionStore?.HasIdentityConflict == true) return null;
        return new(StarterWorkspace.Hanhua, owner.Id, "glossary", GlossaryLineEndings(HanhuaGlossaryBox.Text),
            owner.ApiScopeId + "\n" + owner.SourcePath);
    }

    internal static string PromptGlossaryLimit => GlossaryLimitNotice;
    internal static bool GlossaryFits(string text) => NormalizeGlossary(text).Length <= MaxGlossaryCharacters;

    internal bool FillGlossaryDraft(string text, bool onHome)
    {
        if (text.Contains('\0') || !GlossaryFits(text)) return false;
        if (!TrySetGlossaryEditorText(text)) return false;
        if (onHome)
        {
            _glossaryOnHome = ActiveSession.Id;
            SessionsChanged?.Invoke(this, EventArgs.Empty);
        }
        return true;
    }
}
