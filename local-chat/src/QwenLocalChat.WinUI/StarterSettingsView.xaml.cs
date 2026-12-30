using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using System.Collections.ObjectModel;

namespace QwenLocalChat_WinUI;

public sealed partial class StarterSettingsView : UserControl
{
    private string? _selectedId;
    private StarterModule? _saved;
    private bool _refreshing;
    private bool _showingFallback;
    private bool _detachedDraft;
    private string? _validationError;
    private ShortcutFields _conflicts;
    private PendingRestore? _pendingRestore;
    private string? _pendingDeleteId;
    private StarterWorkspace _workspace = StarterWorkspace.Chat;
    private readonly ObservableCollection<StarterModule> _orderedItems = [];

    public StarterSettingsView()
    {
        InitializeComponent();
        StarterWorkspacePicker.SelectedIndex = 0;
    }

    private bool LibraryChanged() => !_orderedItems.SequenceEqual(StarterController.ItemsFor(_workspace));

    private void StarterColumns_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        bool split = e.NewSize.Width >= 1040;
        StarterColumns.ColumnSpacing = split ? 18 : 0;
        StarterColumns.ColumnDefinitions[1].Width = split
            ? new GridLength(.72, GridUnitType.Star) : new GridLength(0);
        Grid.SetRow(StarterOrderColumn, split ? 0 : 1);
        Grid.SetColumn(StarterOrderColumn, split ? 1 : 0);
        StarterModulePromptBox.MinHeight = split ? 220 : 136;
    }

    private readonly BriefFeedback _briefFeedback = new();

    public void Refresh(string? feedback = null)
    {
        _refreshing = true;
        try
        {
            var items = StarterController.ItemsFor(_workspace);
            _orderedItems.Clear();
            foreach (var item in items) _orderedItems.Add(item);
            StarterOrderList.ItemsSource = _orderedItems;
            StarterModulePicker.Items.Clear();
            foreach (var item in items)
                StarterModulePicker.Items.Add(new ComboBoxItem { Content = item.Name, Tag = item });

            StarterBuiltinPicker.Items.Clear();
            foreach (var builtin in StarterController.DefaultsFor(_workspace))
                StarterBuiltinPicker.Items.Add(new ComboBoxItem { Content = builtin.Name, Tag = builtin.Id });

            var selected = items.FirstOrDefault(item => item.Id == _selectedId);
            bool fallback = StarterController.ShowingFallback(_workspace);
            // A successful pin also reloads the catalog. It does not change
            // which shortcut owns the name, prompt or action being edited.
            bool replaced = _showingFallback && !fallback && _saved is { } shown
                && (selected is null || (selected with { Pinned = shown.Pinned }) != shown);
            _showingFallback = fallback;
            if (HasDraftChanges())
            {
                if (_saved is { } previous)
                {
                    if (selected is null || replaced)
                    {
                        // A recovered library can reuse the temporary ID for a
                        // different shortcut. Keep the draft as a new item.
                        _saved = null;
                        _selectedId = null;
                        _conflicts = ShortcutFields.None;
                        _detachedDraft = true;
                        StarterPinnedToggle.IsOn = false;
                    }
                    else MergeSavedFields(previous, selected);
                }
                StarterModulePicker.SelectedItem = StarterModulePicker.Items.OfType<ComboBoxItem>()
                    .FirstOrDefault(item => (item.Tag as StarterModule)?.Id == _selectedId);
                UpdateDraftStatus();
            }
            else
            {
                selected = replaced ? null : selected ?? items.FirstOrDefault();
                SetSelected(selected);
            }
            StarterBuiltinPicker.SelectedItem = replaced ? null : StarterBuiltinPicker.Items.OfType<ComboBoxItem>()
                .FirstOrDefault(item => item.Tag as string == selected?.Id)
                ?? StarterBuiltinPicker.Items.OfType<ComboBoxItem>().FirstOrDefault();
            _briefFeedback.Update(StarterModuleFeedbackText, feedback, StarterController.WarningFor(_workspace));
        }
        catch (Exception error)
        {
            StarterModuleFeedbackText.Text = UiLanguage.Pick($"无法读取快捷模块：{error.Message}", $"Could not load shortcuts: {error.Message}");
        }
        finally
        {
            _refreshing = false;
        }
    }

    private void StarterWorkspacePicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshing || StarterWorkspacePicker.SelectedItem is not ComboBoxItem { Tag: string tag }
            || !Enum.TryParse<StarterWorkspace>(tag, out var requested)) return;
        if (requested == _workspace) return;
        if (HasDraftChanges())
        {
            _refreshing = true;
            StarterWorkspacePicker.SelectedItem = StarterWorkspacePicker.Items.OfType<ComboBoxItem>().First(item => (item.Tag as string) == _workspace.ToString());
            _refreshing = false;
            SetSelectionFeedback(UiLanguage.Pick("当前编辑稿尚未保存。请先保存或放弃编辑后再切换工作区。", "Save or discard this draft before changing workspaces."));
            return;
        }
        _workspace = requested;
        // Values from the previous page must not be treated as a new draft.
        SetSelected(null);
        Refresh();
    }

    private void StarterModulePicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshing || StarterModulePicker.SelectedItem is not ComboBoxItem { Tag: StarterModule selected }) return;
        if (HasDraftChanges())
        {
            _refreshing = true;
            StarterModulePicker.SelectedItem = StarterModulePicker.Items.OfType<ComboBoxItem>()
                .FirstOrDefault(item => (item.Tag as StarterModule)?.Id == _selectedId);
            _refreshing = false;
            SetSelectionFeedback(UiLanguage.Pick("当前编辑稿尚未保存。请先保存或放弃编辑后再切换模块。",
                "The current draft is not saved. Save or discard it before changing shortcuts."));
            return;
        }
        SetSelected(selected);
    }

    private void NewStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (HasDraftChanges())
        {
            SetSelectionFeedback(UiLanguage.Pick("当前编辑稿尚未保存。请先保存或放弃编辑后再新建模块。",
                "The current draft is not saved. Save or discard it before creating a shortcut."));
            return;
        }
        SetSelected(null);
        StarterModuleNameBox.Focus(FocusState.Keyboard);
    }

    private void SaveStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (LibraryChanged())
        {
            Refresh();
            if (_detachedDraft || !HasDraftChanges()) return;
        }
        if (_conflicts != ShortcutFields.None) return;
        try
        {
            var saved = StarterController.Save(_workspace, _selectedId, StarterModuleNameBox.Text.Trim(),
                NormalizeLines(StarterModulePromptBox.Text), SelectedAction);
            // Save may normalize the name. Make the editor baseline exactly
            // the persisted value so a trailing space cannot become a false
            // unsaved draft that blocks a workspace change.
            SetSelected(saved);
            Refresh(UiLanguage.Pick($"已保存「{saved.Name}」。", $"Saved “{saved.Name}”."));
        }
        catch (Exception error)
        {
            if (error is StarterModuleChangedException) Refresh();
            var message = UiLanguage.Pick($"快捷模块未保存：{error.Message}", $"Shortcut was not saved: {error.Message}");
            _validationError = error is ArgumentException ? message : null;
            StarterModuleFeedbackText.Text = message;
        }
    }

    private void ClearValidationError()
    {
        if (_validationError is null) return;
        if (StarterModuleFeedbackText.Text == _validationError)
            _briefFeedback.Update(StarterModuleFeedbackText, null, StarterController.WarningFor(_workspace));
        _validationError = null;
    }

    private void DiscardStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (_saved is null)
        {
            SetSelected(null);
            _briefFeedback.Update(StarterModuleFeedbackText, UiLanguage.Pick("已放弃未保存的编辑。", "Unsaved edits discarded."), StarterController.WarningFor(_workspace));
            return;
        }
        SetSelected(_saved);
        _briefFeedback.Update(StarterModuleFeedbackText, UiLanguage.Pick("已放弃未保存的编辑。", "Unsaved edits discarded."), StarterController.WarningFor(_workspace));
    }

    private void DeleteStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (_saved is null)
        {
            SetSelectionFeedback(UiLanguage.Pick("新模块还未保存，无需删除。", "The new shortcut is not saved, so there is nothing to delete."));
            return;
        }
        if (HasDraftChanges()) return;
        HideRestoreConfirm();
        _pendingDeleteId = _saved.Id;
        StarterDeleteConfirm.Visibility = Visibility.Visible;
    }

    private void CancelDeleteStarterModuleButton_Click(object sender, RoutedEventArgs e)
        => HideDeleteConfirm();

    private void ConfirmDeleteStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (LibraryChanged()) { Refresh(); return; }
        if (_pendingDeleteId is not { } id || _saved is not { Id: var selectedId } || selectedId != id || HasDraftChanges())
        {
            HideDeleteConfirm();
            return;
        }
        try
        {
            string removedName = _saved.Name;
            StarterController.Remove(_workspace, id);
            SetSelected(null);
            HideDeleteConfirm();
            Refresh(UiLanguage.Pick($"已删除「{removedName}」。可在下方补回内置模块。", $"Deleted “{removedName}”. Restore built-in shortcuts below if needed."));
        }
        catch (Exception error)
        {
            if (error is StarterModuleChangedException) Refresh();
            StarterModuleFeedbackText.Text = UiLanguage.Pick($"快捷模块未删除：{error.Message}", $"Shortcut was not deleted: {error.Message}");
        }
    }

    private void StarterBuiltinPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_refreshing) HideRestoreConfirm();
    }

    private void RestoreStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (LibraryChanged()) { Refresh(); return; }
        if (StarterBuiltinPicker.SelectedItem is not ComboBoxItem { Tag: string id })
        {
            SetSelectionFeedback(UiLanguage.Pick("请先选择要恢复的内置模块。", "Choose a built-in shortcut to restore first."));
            return;
        }
        if (HasDraftChanges())
        {
            SetSelectionFeedback(UiLanguage.Pick("当前编辑稿尚未保存。请先保存或放弃编辑。", "The current draft is not saved. Save or discard it first."));
            return;
        }
        HideDeleteConfirm();
        var builtin = StarterController.DefaultFor(_workspace, id);
        var existing = StarterController.ItemsFor(_workspace).FirstOrDefault(item => item.Id == id);
        if (builtin is not null && existing is not null && existing != builtin)
        {
            _pendingRestore = new(_workspace, id, _selectedId);
            StarterRestoreConfirmText.Text = UiLanguage.Pick($"恢复会覆盖「{existing.Name}」的已保存内容。是否继续？",
                $"Restoring will overwrite saved content for “{existing.Name}”. Continue?");
            StarterRestoreConfirm.Visibility = Visibility.Visible;
            return;
        }
        RestoreBuiltin(id);
    }

    private void ConfirmRestoreStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (LibraryChanged()) { Refresh(); return; }
        if (_pendingRestore is not { } pending) return;
        if (pending.Workspace != _workspace || pending.SelectedId != _selectedId || HasDraftChanges()
            || (StarterBuiltinPicker.SelectedItem as ComboBoxItem)?.Tag as string != pending.Id)
        {
            HideRestoreConfirm();
            return;
        }
        RestoreBuiltin(pending.Id);
    }

    private void CancelRestoreStarterModuleButton_Click(object sender, RoutedEventArgs e)
        => HideRestoreConfirm();

    private void RestoreBuiltin(string id)
    {
        try
        {
            StarterController.Restore(_workspace, id);
            _selectedId = id;
            HideDeleteConfirm();
            HideRestoreConfirm();
            var restoredName = StarterController.DefaultFor(_workspace, id)?.Name ?? id;
            Refresh(UiLanguage.Pick($"已恢复内置模块「{restoredName}」。", $"Restored built-in shortcut “{restoredName}”."));
        }
        catch (Exception error)
        {
            if (error is StarterModuleChangedException)
            {
                Refresh();
                StarterBuiltinPicker.SelectedItem = null;
            }
            StarterModuleFeedbackText.Text = UiLanguage.Pick($"内置模块未恢复：{error.Message}", $"Built-in shortcut was not restored: {error.Message}");
        }
    }

    private void StarterModuleDraft_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (_refreshing) return;
        ClearValidationError();
        InvalidatePendingConfirmation();
        UpdateDraftStatus();
    }

    private string SelectedAction =>
        (StarterActionPicker.SelectedItem as ComboBoxItem)?.Tag as string ?? "prompt";

    private void StarterActionPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshing) return;
        ClearValidationError();
        InvalidatePendingConfirmation();
        UpdateDraftStatus();
    }

    private void SetAction(StarterModule? item)
    {
        StarterController.ConfigureActions(StarterActionPicker, _workspace, item);
        bool chat = _workspace is StarterWorkspace.Chat or StarterWorkspace.Image;
        StarterActionPicker.Visibility = chat ? Visibility.Collapsed : Visibility.Visible;
        StarterModulePromptBox.Visibility = _workspace == StarterWorkspace.Hanhua
            ? Visibility.Collapsed : Visibility.Visible;
        StarterModulePromptBox.Header = chat ? UiLanguage.Pick("提示词", "Prompt")
            : UiLanguage.Pick("提示词（可选）", "Prompt (optional)");
    }

    private bool HasDraftChanges()
        => _saved is null
            ? StarterActionPicker.SelectedIndex > 0 || !string.IsNullOrWhiteSpace(StarterModuleNameBox.Text) || !string.IsNullOrWhiteSpace(StarterModulePromptBox.Text)
            : _saved.Action != SelectedAction || _saved.Name != StarterModuleNameBox.Text || NormalizeLines(_saved.Prompt) != NormalizeLines(StarterModulePromptBox.Text);

    private void MergeSavedFields(StarterModule previous, StarterModule latest)
    {
        var draft = previous with { Name = StarterModuleNameBox.Text, Prompt = StarterModulePromptBox.Text, Action = SelectedAction };
        var (merged, conflicts) = StarterController.Merge(previous, draft, latest);
        _conflicts |= conflicts;
        StarterModuleNameBox.Text = merged.Name;
        StarterModulePromptBox.Text = merged.Prompt;
        SetAction(merged);
        _saved = latest;
        StarterPinnedToggle.IsOn = latest.Pinned;
    }

    private void UpdateConflict()
    {
        if (_saved is { } saved && _conflicts != ShortcutFields.None)
        {
            if (StarterModuleNameBox.Text == saved.Name) _conflicts &= ~ShortcutFields.Name;
            if (NormalizeLines(StarterModulePromptBox.Text) == NormalizeLines(saved.Prompt)) _conflicts &= ~ShortcutFields.Prompt;
            if (SelectedAction == saved.Action) _conflicts &= ~ShortcutFields.Action;
        }
        StarterConflictPanel.Visibility = _conflicts == ShortcutFields.None ? Visibility.Collapsed : Visibility.Visible;
        if (_conflicts == ShortcutFields.None || _saved is null) return;
        StarterConflictSummary.Text = StarterController.DescribeConflict(_workspace, _saved, _conflicts);
        UseSavedShortcutFields.Content = UiLanguage.Pick("采用已保存内容", "Use saved");
        KeepDraftShortcutFields.Content = UiLanguage.Pick("保留我的编辑", "Keep my edits");
    }

    private void UseSavedShortcutFields_Click(object sender, RoutedEventArgs e)
    {
        if (_saved is not { } saved) return;
        _refreshing = true;
        try
        {
            if (_conflicts.HasFlag(ShortcutFields.Name)) StarterModuleNameBox.Text = saved.Name;
            if (_conflicts.HasFlag(ShortcutFields.Prompt)) StarterModulePromptBox.Text = saved.Prompt;
            if (_conflicts.HasFlag(ShortcutFields.Action)) SetAction(saved);
        }
        finally { _refreshing = false; }
        _conflicts = ShortcutFields.None;
        UpdateDraftStatus();
    }

    private void KeepDraftShortcutFields_Click(object sender, RoutedEventArgs e)
    {
        _conflicts = ShortcutFields.None;
        UpdateDraftStatus();
    }

    private static string NormalizeLines(string? value)
        => (value ?? string.Empty).ReplaceLineEndings("\n");

    private void SetSelected(StarterModule? item)
    {
        _selectedId = item?.Id;
        _saved = item;
        _detachedDraft = false;
        _conflicts = ShortcutFields.None;
        ClearValidationError();
        _refreshing = true;
        StarterModulePicker.SelectedItem = StarterModulePicker.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(choice => (choice.Tag as StarterModule)?.Id == item?.Id);
        SetAction(item);
        StarterModuleNameBox.Text = item?.Name ?? string.Empty;
        StarterModulePromptBox.Text = item?.Prompt ?? string.Empty;
        StarterPinnedToggle.IsOn = item?.Pinned ?? false;
        _refreshing = false;
        HideDeleteConfirm();
        HideRestoreConfirm();
        ClearSelectionFeedback();
        UpdateDraftStatus();
    }

    private void UpdateDraftStatus()
    {
        bool changed = HasDraftChanges();
        StarterOrderTarget.Text = _saved is { } item
            ? UiLanguage.Pick($"当前模块 · {item.Name}", $"Selected · {item.Name}")
            : UiLanguage.Pick("新模块保存后可排序", "Save the new shortcut before reordering");
        UpdateConflict();
        StarterDraftStatusText.Text = _conflicts != ShortcutFields.None
            ? UiLanguage.Pick("请选择要保留的内容。其他修改不受影响。", "Choose which changes to keep. Other fields are unaffected.")
            : _detachedDraft
            ? UiLanguage.Pick("原模块已移除或更改。保存会创建新模块。", "The original was removed or changed. Save to create a new shortcut.")
            : changed
            ? UiLanguage.Pick("有未保存的编辑。保存后更新当前首页。", "Save your edits to update this workspace.")
            : _saved is null ? UiLanguage.Pick("填写模块信息后保存。", "Enter the shortcut details and save.")
                : UiLanguage.Pick("已保存的模块。", "Saved shortcut.");
        SaveStarterModuleButton.IsEnabled = changed && _conflicts == ShortcutFields.None;
        DiscardStarterModuleButton.IsEnabled = changed;
        DeleteStarterModuleButton.IsEnabled = _saved is not null && !changed;
        StarterPinnedToggle.IsEnabled = _saved is not null;
        List<StarterModule> group = _saved is null ? [] : _orderedItems.Where(item => item.Pinned == _saved.Pinned).ToList();
        var index = _saved is null ? -1 : group.FindIndex(item => item.Id == _saved.Id);
        MoveStarterModuleUpButton.IsEnabled = !changed && index > 0;
        MoveStarterModuleDownButton.IsEnabled = !changed && index >= 0 && index < group.Count - 1;
        if (!changed) ClearSelectionFeedback();
    }

    private void HideDeleteConfirm()
    {
        _pendingDeleteId = null;
        StarterDeleteConfirm.Visibility = Visibility.Collapsed;
    }

    private void HideRestoreConfirm()
    {
        _pendingRestore = null;
        StarterRestoreConfirm.Visibility = Visibility.Collapsed;
    }

    private void InvalidatePendingConfirmation()
    {
        if (_pendingDeleteId is null && _pendingRestore is null) return;
        HideDeleteConfirm();
        HideRestoreConfirm();
        SetSelectionFeedback(UiLanguage.Pick("编辑内容已变更，待确认操作已取消。", "The draft changed, so the pending confirmation was cancelled."));
    }

    private void SetSelectionFeedback(string message)
    {
        StarterSelectionFeedbackText.Text = message;
        StarterSelectionFeedbackText.Visibility = Visibility.Visible;
    }

    private void ClearSelectionFeedback()
    {
        StarterSelectionFeedbackText.Text = string.Empty;
        StarterSelectionFeedbackText.Visibility = Visibility.Collapsed;
    }

    private void StarterPinnedToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (_refreshing || _saved is null) return;
        try
        {
            StarterController.SetPinned(_workspace, _saved.Id, StarterPinnedToggle.IsOn);
            Refresh(StarterPinnedToggle.IsOn ? UiLanguage.Pick("已置顶模块。", "Shortcut pinned.") : UiLanguage.Pick("已取消置顶模块。", "Shortcut unpinned."));
        }
        catch (Exception error) { RestoreOrderAfterFailure(error); }
    }

    private void RestoreOrderAfterFailure(Exception error)
    {
        // The toggle and drag list already moved. Roll back the visible state
        // from the last successful catalog without dropping typed fields.
        Refresh();
        StarterModuleFeedbackText.Text = UiLanguage.Pick($"无法更新模块顺序：{error.Message}", $"Could not update shortcut order: {error.Message}");
    }

    private void MoveStarterModuleUpButton_Click(object sender, RoutedEventArgs e) => MoveStarter(-1);
    private void MoveStarterModuleDownButton_Click(object sender, RoutedEventArgs e) => MoveStarter(1);

    private void MoveStarter(int delta)
    {
        if (_saved is null) return;
        var group = _orderedItems.Where(item => item.Pinned == _saved.Pinned).ToList();
        var index = group.FindIndex(item => item.Id == _saved.Id);
        if (index < 0 || Math.Clamp(index + delta, 0, group.Count - 1) == index) return;
        try { StarterController.Move(_workspace, _saved.Id, delta); Refresh(UiLanguage.Pick("已更新首页顺序。", "Home-page order updated.")); }
        catch (Exception error) { RestoreOrderAfterFailure(error); }
    }

    private void StarterOrderList_DragItemsCompleted(ListViewBase sender, DragItemsCompletedEventArgs args)
    {
        if (_refreshing) return;
        try
        {
            var current = StarterController.ItemsFor(_workspace);
            var pinned = current.ToDictionary(item => item.Id, item => item.Pinned, StringComparer.Ordinal);
            var requested = _orderedItems.Select(item => item.Id).ToList();
            var effective = requested.Where(id => pinned[id]).Concat(requested.Where(id => !pinned[id])).ToList();
            bool changed = requested.SequenceEqual(effective) && !current.Select(item => item.Id).SequenceEqual(effective);
            if (changed) StarterController.Reorder(_workspace, requested);
            Refresh(changed ? UiLanguage.Pick("已更新首页顺序。", "Home-page order updated.") : null);
        }
        catch (Exception error) { RestoreOrderAfterFailure(error); }
    }

    private sealed record PendingRestore(StarterWorkspace Workspace, string Id, string? SelectedId);
}
