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
    private string? _pendingRestoreId;
    private readonly ObservableCollection<StarterModule> _orderedItems = [];

    public StarterSettingsView()
    {
        InitializeComponent();
    }

    public void Refresh(string? feedback = null)
    {
        _refreshing = true;
        try
        {
            var items = StarterController.Items;
            _orderedItems.Clear();
            foreach (var item in items) _orderedItems.Add(item);
            StarterOrderList.ItemsSource = _orderedItems;
            StarterModulePicker.Items.Clear();
            foreach (var item in items)
                StarterModulePicker.Items.Add(new ComboBoxItem { Content = item.Name, Tag = item });

            StarterBuiltinPicker.Items.Clear();
            foreach (var builtin in StarterCatalog.Defaults)
                StarterBuiltinPicker.Items.Add(new ComboBoxItem { Content = builtin.Name, Tag = builtin.Id });

            var selected = items.FirstOrDefault(item => item.Id == _selectedId) ?? items.FirstOrDefault();
            if (CanKeepDraft(selected))
            {
                if (_selectedId is not null)
                {
                    _saved = selected;
                    StarterPinnedToggle.IsOn = selected?.Pinned ?? false;
                }
                StarterModulePicker.SelectedItem = StarterModulePicker.Items.OfType<ComboBoxItem>()
                    .FirstOrDefault(item => (item.Tag as StarterModule)?.Id == _selectedId);
                UpdateDraftStatus();
            }
            else SetSelected(selected);
            StarterBuiltinPicker.SelectedItem = StarterBuiltinPicker.Items.OfType<ComboBoxItem>()
                .FirstOrDefault(item => item.Tag as string == selected?.Id)
                ?? StarterBuiltinPicker.Items.OfType<ComboBoxItem>().FirstOrDefault();
            StarterModuleFeedbackText.Text = feedback ?? StarterController.Warning ?? string.Empty;
        }
        catch (Exception error)
        {
            StarterModuleFeedbackText.Text = $"无法读取快捷模块：{error.Message}";
        }
        finally
        {
            _refreshing = false;
        }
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
            SetSelectionFeedback("当前编辑稿尚未保存。请先保存或放弃编辑后再切换模块。");
            return;
        }
        SetSelected(selected);
    }

    private void NewStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (HasDraftChanges())
        {
            SetSelectionFeedback("当前编辑稿尚未保存。请先保存或放弃编辑后再新建模块。");
            return;
        }
        _selectedId = null;
        _saved = null;
        _refreshing = true;
        StarterModulePicker.SelectedItem = null;
        StarterModuleNameBox.Text = string.Empty;
        StarterModulePromptBox.Text = string.Empty;
        _refreshing = false;
        HideDeleteConfirm();
        ClearSelectionFeedback();
        UpdateDraftStatus();
        StarterModuleNameBox.Focus(FocusState.Keyboard);
    }

    private void SaveStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var saved = StarterController.Save(_selectedId, StarterModuleNameBox.Text.Trim(), NormalizeLines(StarterModulePromptBox.Text));
            _selectedId = saved.Id;
            _saved = saved;
            HideDeleteConfirm();
            Refresh($"已保存「{saved.Name}」。");
        }
        catch (Exception error)
        {
            StarterModuleFeedbackText.Text = $"快捷模块未保存：{error.Message}";
        }
    }

    private void DiscardStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (_saved is null)
        {
            SetSelected(null);
            StarterModuleFeedbackText.Text = "已放弃未保存的编辑。";
            return;
        }
        SetSelected(_saved);
        StarterModuleFeedbackText.Text = "已放弃未保存的编辑。";
    }

    private void DeleteStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (_saved is null)
        {
            StarterModuleFeedbackText.Text = "新模块还未保存，无需删除。";
            return;
        }
        StarterDeleteConfirm.Visibility = Visibility.Visible;
        StarterModuleFeedbackText.Text = $"请确认是否删除「{_saved.Name}」。";
    }

    private void CancelDeleteStarterModuleButton_Click(object sender, RoutedEventArgs e)
        => HideDeleteConfirm();

    private void ConfirmDeleteStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (_saved is null) return;
        try
        {
            string removedName = _saved.Name;
            StarterController.Remove(_saved.Id);
            SetSelected(null);
            HideDeleteConfirm();
            Refresh($"已删除「{removedName}」。可在下方补回内置模块。");
        }
        catch (Exception error)
        {
            StarterModuleFeedbackText.Text = $"快捷模块未删除：{error.Message}";
        }
    }

    private void RestoreStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (StarterBuiltinPicker.SelectedItem is not ComboBoxItem { Tag: string id })
        {
            StarterModuleFeedbackText.Text = "请先选择要恢复的内置模块。";
            return;
        }
        if (HasDraftChanges())
        {
            StarterModuleFeedbackText.Text = "当前编辑稿尚未保存。请先保存或放弃编辑。";
            return;
        }
        var builtin = StarterCatalog.Find(id);
        var existing = StarterController.Items.FirstOrDefault(item => item.Id == id);
        if (builtin is not null && existing is not null && existing != builtin)
        {
            _pendingRestoreId = id;
            StarterRestoreConfirmText.Text = $"恢复会覆盖「{existing.Name}」的已保存内容。是否继续？";
            StarterRestoreConfirm.Visibility = Visibility.Visible;
            return;
        }
        RestoreBuiltin(id);
    }

    private void ConfirmRestoreStarterModuleButton_Click(object sender, RoutedEventArgs e)
    {
        if (_pendingRestoreId is { } id) RestoreBuiltin(id);
    }

    private void CancelRestoreStarterModuleButton_Click(object sender, RoutedEventArgs e)
        => HideRestoreConfirm();

    private void RestoreBuiltin(string id)
    {
        try
        {
            StarterController.Restore(id);
            _selectedId = id;
            HideDeleteConfirm();
            HideRestoreConfirm();
            Refresh($"已恢复内置模块「{StarterCatalog.Find(id)?.Name ?? id}」。");
        }
        catch (Exception error)
        {
            StarterModuleFeedbackText.Text = $"内置模块未恢复：{error.Message}";
        }
    }

    private void StarterModuleDraft_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (!_refreshing) UpdateDraftStatus();
    }

    private bool HasDraftChanges()
        => _saved is null
            ? !string.IsNullOrWhiteSpace(StarterModuleNameBox.Text) || !string.IsNullOrWhiteSpace(StarterModulePromptBox.Text)
            : _saved.Name != StarterModuleNameBox.Text || NormalizeLines(_saved.Prompt) != NormalizeLines(StarterModulePromptBox.Text);

    private bool CanKeepDraft(StarterModule? current)
        => HasDraftChanges() && ((_saved is null && _selectedId is null) || current?.Id == _selectedId);

    private static string NormalizeLines(string? value)
        => (value ?? string.Empty).ReplaceLineEndings("\n");

    private void SetSelected(StarterModule? item)
    {
        _selectedId = item?.Id;
        _saved = item;
        _refreshing = true;
        StarterModulePicker.SelectedItem = StarterModulePicker.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(choice => (choice.Tag as StarterModule)?.Id == item?.Id);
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
        StarterDraftStatusText.Text = changed
            ? "有未保存的编辑。保存后才会更新聊天首页。"
            : _saved is null ? "可填写名称和提示词后保存为新模块。" : "已保存的模块。";
        SaveStarterModuleButton.IsEnabled = changed;
        DiscardStarterModuleButton.IsEnabled = changed;
        DeleteStarterModuleButton.IsEnabled = _saved is not null;
        StarterPinnedToggle.IsEnabled = _saved is not null;
    }

    private void HideDeleteConfirm()
        => StarterDeleteConfirm.Visibility = Visibility.Collapsed;

    private void HideRestoreConfirm()
    {
        _pendingRestoreId = null;
        StarterRestoreConfirm.Visibility = Visibility.Collapsed;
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
            StarterController.SetPinned(_saved.Id, StarterPinnedToggle.IsOn);
            Refresh(StarterPinnedToggle.IsOn ? "已置顶模块。" : "已取消置顶模块。");
        }
        catch (Exception error) { StarterModuleFeedbackText.Text = $"无法更新模块顺序：{error.Message}"; }
    }

    private void MoveStarterModuleUpButton_Click(object sender, RoutedEventArgs e) => MoveStarter(-1);
    private void MoveStarterModuleDownButton_Click(object sender, RoutedEventArgs e) => MoveStarter(1);

    private void MoveStarter(int delta)
    {
        if (_saved is null) return;
        try { StarterController.Move(_saved.Id, delta); Refresh("已更新首页顺序。"); }
        catch (Exception error) { StarterModuleFeedbackText.Text = $"无法更新模块顺序：{error.Message}"; }
    }

    private void StarterOrderList_DragItemsCompleted(ListViewBase sender, DragItemsCompletedEventArgs args)
    {
        if (_refreshing) return;
        try
        {
            StarterController.Reorder(_orderedItems.Select(item => item.Id));
            Refresh("已更新首页顺序。");
        }
        catch (Exception error) { StarterModuleFeedbackText.Text = $"无法更新模块顺序：{error.Message}"; }
    }
}
