using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using System.Text.Json;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private string? _jobLoraFileName;
    private IReadOnlyList<H3LoraItem> _loraFiles = [];
    private IReadOnlyDictionary<string, string> _loraNames = new Dictionary<string, string>();
    private string? _loraRoot;
    private int _loraScan;
    private bool _readingLoraFiles;
    private string? _loraReadError;
    // A temporary fold is not a save. Keep the file and text with the editor
    // that opened them, even if the active session has changed in the meantime.
    private readonly Dictionary<(string Session, string Root), (string File, string Alias)> _loraEdits = [];
    private (string Session, string Root)? _loraOwner;

    private string LoraDisplayName(H3LoraItem file) =>
        file.Files.Select(name => _loraNames.GetValueOrDefault(name)).FirstOrDefault(name => !string.IsNullOrWhiteSpace(name)) ?? file.AutoName;

    private string LoraLabel(string? name)
    {
        var file = H3LoraCatalog.Find(_loraFiles, name);
        if (file != null) return LoraDisplayName(file);
        if (name != null) return H3LoraCatalog.AutoName(name);
        return "LoRA";
    }

    private void SetJobLora(string? file)
    {
        CloseLoraEditor(focus: false);
        _jobLoraFileName = file;
        if (SupportsH3Lora && _loraRoot != CurrentProfile.Service.ComfyUiRoot)
            RefreshLoraFiles();
        UpdateExtremeRealismLoraUi();
    }

    private async void RefreshLoraFiles(bool edit = false)
    {
        if (!SupportsH3Lora || _detaching) return;
        var root = CurrentProfile.Service.ComfyUiRoot;
        var request = ++_loraScan;
        if (_loraRoot != root)
        {
            _loraRoot = root;
            _loraFiles = [];
            _loraNames = new Dictionary<string, string>();
        }
        if (edit)
        {
            _loraOwner = (ActiveSession.Id, root);
            VideoLoraEditor.Visibility = Visibility.Visible;
            VideoLoraFiles.Items.Clear();
            PopulateLoraEditor();
            VideoLoraPath.Text = L("正在读取本地文件…", "Reading local files…");
        }
        try
        {
            var names = new H3LoraNames(_workflowData);
            var found = await Task.Run(() => (files: H3LoraCatalog.Discover(root), labels: names.ForRoot(root)));
            if (request != _loraScan || _detaching || CurrentProfileOrNull()?.Service.ComfyUiRoot != root) return;
            _loraFiles = found.files;
            _loraNames = found.labels;
            _loraReadError = null;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException or ArgumentException)
        {
            if (request != _loraScan || _detaching) return;
            _loraReadError = L("读取 LoRA 失败。", "Could not read LoRA files. ") + error.Message;
        }
        UpdateExtremeRealismLoraUi();
        if (!edit || VideoLoraEditor.Visibility != Visibility.Visible) return;
        _readingLoraFiles = true;
        try
        {
            var draft = _loraEdits.GetValueOrDefault((ActiveSession.Id, root));
            var current = (draft.File is null ? null : H3LoraCatalog.Find(_loraFiles, draft.File))
                ?? H3LoraCatalog.Find(_loraFiles, _jobLoraFileName);
            var duplicates = _loraFiles.GroupBy(LoraDisplayName, StringComparer.OrdinalIgnoreCase)
                .Where(group => group.Count() > 1).Select(group => group.Key).ToHashSet(StringComparer.OrdinalIgnoreCase);
            foreach (var file in _loraFiles)
            {
                var label = LoraDisplayName(file);
                if (duplicates.Contains(label)) label += " · " + file.FileName;
                VideoLoraFiles.Items.Add(new ComboBoxItem { Content = label, Tag = file.FileName });
            }
            if (current != null) VideoLoraFiles.SelectedIndex = _loraFiles.ToList().IndexOf(current);
            else if (_jobLoraFileName == null && _loraFiles.Count == 1) VideoLoraFiles.SelectedIndex = 0;
        }
        finally { _readingLoraFiles = false; }
        PopulateLoraEditor();
        VideoLoraEditor.StartBringIntoView();
    }

    private void UpdateLoraName()
    {
        var file = H3LoraCatalog.Find(_loraFiles, _jobLoraFileName);
        var label = LoraLabel(_jobLoraFileName);
        if (file == null && _jobLoraFileName != null)
            label += L("（缺失）", " (missing)");
        var title = label == "LoRA" ? label : label + " LoRA";
        VideoJobExtremeRealismLoraToggle.Header = label;
        AutomationProperties.SetName(VideoJobExtremeRealismLoraToggle, L("启用 ", "Enable ") + title);
        AutomationProperties.SetName(VideoJobExtremeRealismLoraStrengthBox, title + L(" 强度", " strength"));
        ToolTipService.SetToolTip(VideoJobExtremeRealismLoraToggle, file == null ? label : label + "\n" + file.FileName);
    }

    private H3LoraItem? EditingLora => VideoLoraFiles.SelectedItem is ComboBoxItem { Tag: string name }
        ? H3LoraCatalog.Find(_loraFiles, name) : null;

    private void PopulateLoraEditor()
    {
        var file = EditingLora;
        VideoLoraFeedback.Visibility = Visibility.Collapsed;
        VideoLoraFiles.PlaceholderText = L("选择 LoRA 文件", "Select a LoRA file");
        VideoLoraPath.Text = _loraReadError ?? file?.FileName ?? (_loraFiles.Count == 0
            ? L("未找到 H3 LoRA。请检查 models/loras 目录。", "No H3 LoRA found. Check models/loras.")
            : _jobLoraFileName == null ? L("请选择本次使用的文件。", "Choose a file for this job.")
            : L("找不到原文件 ", "File not found: ") + _jobLoraFileName);
        VideoLoraAlias.Text = file == null ? ""
            : _loraOwner is { } owner && _loraEdits.TryGetValue(owner, out var draft)
                && StringComparer.OrdinalIgnoreCase.Equals(file.FileName, draft.File) ? draft.Alias : LoraDisplayName(file);
        VideoLoraAlias.PlaceholderText = file?.AutoName ?? "";
        VideoLoraSave.IsEnabled = VideoLoraAuto.IsEnabled = VideoLoraAlias.IsEnabled = file != null && _loraReadError == null;
    }

    private void VideoLoraEdit_Click(object sender, RoutedEventArgs e)
    {
        if (VideoLoraEditor.Visibility == Visibility.Visible) CloseLoraEditor();
        else RefreshLoraFiles(edit: true);
    }

    private void VideoLoraFiles_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_readingLoraFiles && VideoLoraAlias != null) PopulateLoraEditor();
    }

    private void VideoLoraAuto_Click(object sender, RoutedEventArgs e)
    {
        if (EditingLora is { } file) VideoLoraAlias.Text = file.AutoName;
    }

    private void VideoLoraSave_Click(object sender, RoutedEventArgs e)
    {
        if (EditingLora is not { } file || _loraRoot != CurrentProfile.Service.ComfyUiRoot) return;
        try
        {
            if (!File.Exists(Path.Combine(_loraRoot, "models", "loras", file.FileName)))
                throw new FileNotFoundException(L("文件已移走，请重新打开选择列表。", "File moved. Reopen the list."));
            var name = VideoLoraAlias.Text.Trim();
            if (LoraDisplayName(file) != name)
            {
                var store = new H3LoraNames(_workflowData);
                store.Set(_loraRoot, file, name);
                _loraNames = store.ForRoot(_loraRoot);
            }
            var changed = !file.Files.Contains(_jobLoraFileName ?? H3LoraCatalog.LegacyFileName, StringComparer.OrdinalIgnoreCase);
            if (changed) _jobLoraFileName = file.FileName;
            CloseLoraEditor(discard: true);
            UpdateLoraName();
            if (changed) MarkJobParametersEdited();
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException or ArgumentException)
        {
            VideoLoraFeedback.Text = L("未保存。", "Not saved. ") + error.Message;
            VideoLoraFeedback.Visibility = Visibility.Visible;
        }
    }

    private void VideoLoraCancel_Click(object sender, RoutedEventArgs e) => CloseLoraEditor(discard: true);

    private void CloseLoraEditor(bool focus = true, bool discard = false)
    {
        if (VideoLoraEditor.Visibility != Visibility.Visible) return;
        if (_loraOwner is { } owner)
        {
            if (discard) _loraEdits.Remove(owner);
            else if (EditingLora is { } file && VideoLoraAlias.IsEnabled)
                _loraEdits[owner] = (file.FileName, VideoLoraAlias.Text);
        }
        _loraOwner = null;
        VideoLoraEditor.Visibility = Visibility.Collapsed;
        if (focus) VideoLoraEdit.Focus(FocusState.Programmatic);
    }
}
