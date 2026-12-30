using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class RuntimeSettingsPanel
{
    private ModelProfileCatalog? _openedTexts;
    private VideoModelProfileCatalog? _openedVideos;
    private bool _syncingPaths;
    private TextBlock? _activeTextName, _activeVideoName;
    internal VideoGenerationPresetStore? VideoPresetStore { get; set; }

    private string? VideoPresetRemovalBlock(string[] ids)
    {
        if (ids.Length == 0) return null;
        IReadOnlySet<string>? linked = null;
        VideoPresetStore?.Load(out linked);
        if (linked is null)
            return UiLanguage.Pick("无法读取视频参数预设，请检查预设文件后再移除档案。",
                "Could not read video presets. Check the preset file before removing a profile.");
        return ids.Any(linked.Contains)
            ? UiLanguage.Pick("此档案有视频参数预设。请先在视频页处理这些预设。", "Manage this profile’s saved presets in Video first.")
            : null;
    }

    private void InitializeProfileActions()
    {
        AutomationProperties.SetName(CloseSettingsButton, ReturnToWorkspaceText.Text);
        TextProfileNameLabel.Text = VideoProfileNameLabel.Text = UiLanguage.Pick("显示名", "Display name");
        TextProfileDisplayNameBox.TextChanging += (_, _) =>
        {
            if (!_populatingProfiles && _activeTextName != null)
                _activeTextName.Text = TextProfileDisplayNameBox.Text;
        };
        VideoProfileDisplayNameBox.TextChanging += (_, _) =>
        {
            if (!_populatingProfiles && _activeVideoName != null)
                _activeVideoName.Text = VideoProfileDisplayNameBox.Text;
        };
        static void Label(Button button, string text, string? hint = null)
        {
            button.Content = text;
            AutomationProperties.SetName(button, text);
            if (hint != null) ToolTipService.SetToolTip(button, hint);
        }
        foreach (var video in new[] { false, true })
        {
            var box = video ? VideoProfileDisplayNameBox : TextProfileDisplayNameBox;
            box.PlaceholderText = UiLanguage.Pick("档案显示名", "Profile name");
            AutomationProperties.SetName(box, video ? UiLanguage.Pick("视频档案显示名", "Video profile name") :
                UiLanguage.Pick("文本档案显示名", "Text profile name"));
            Label(video ? EarlierVideoProfileButton : EarlierTextProfileButton, UiLanguage.Pick("前移", "Earlier"));
            Label(video ? LaterVideoProfileButton : LaterTextProfileButton, UiLanguage.Pick("后移", "Later"));
            Label(video ? RemoveVideoProfileButton : RemoveTextProfileButton, UiLanguage.Pick("移除", "Remove"),
                UiLanguage.Pick("移除档案，保留本地文件", "Remove profile and keep local files"));
        }
        Label(NewTextProfileButton, UiLanguage.Pick("新建档案", "New profile"));
        Label(NewVideoProfileButton, UiLanguage.Pick("复制为新档案", "Duplicate profile"),
            UiLanguage.Pick("复用所选目录和工作流，可单独调整参数", "Reuse the folder and workflow with independent settings"));
        Label(TextImportButton, UiLanguage.Pick("从 GGUF 新增", "Add from GGUF"),
            UiLanguage.Pick("分片模型可选任一片，将从第一片加载", "Choose any shard. Loading starts with the first."));
        Label(VideoImportButton, UiLanguage.Pick("从目录新增", "Add from folder"),
            UiLanguage.Pick("选择本机 ComfyUI 根目录，沿用所选工作流", "Choose a local ComfyUI folder and reuse the selected workflow"));
        ModelPathBox.TextChanging += (_, _) => SyncSharedPath(fromFill: false);
        HanhuaFillModelPathBox.TextChanging += (_, _) => SyncSharedPath(fromFill: true);
    }

    // The GGUF is a property of the profile, shared across both uses of that ID.
    // Synchronize immediately. An asynchronous TextChanged may refer to another selection.
    private void SyncSharedPath(bool fromFill)
    {
        if (_populatingProfiles || _syncingPaths || _textProfiles is null ||
            HanhuaFillProfileBox.SelectedItem is not TextModelProfile fill) return;
        _syncingPaths = true;
        try
        {
            if (fill.Id == _textCardId)
            {
                if (fromFill) ModelPathBox.Text = HanhuaFillModelPathBox.Text;
                else HanhuaFillModelPathBox.Text = ModelPathBox.Text;
            }
            else if (fromFill)
            {
                var previous = _textProfiles.Resolve(fill.Id);
                _textProfiles = _textProfiles.Replace(previous with
                    { Service = previous.Service with { ModelPath = HanhuaFillModelPathBox.Text.Trim() } });
            }
        }
        finally { _syncingPaths = false; }
    }

    // The combo may already point at the next item. Always flush the controls
    // into the outgoing ID, including fields outside the generation card.
    private void CaptureTextProfile()
    {
        if (_populatingProfiles || _textProfiles is null || _textCardId is null) return;
        var profile = _textProfiles.Resolve(_textCardId);
        var updated = profile with { DisplayName = TextProfileDisplayNameBox.Text.Trim(),
            Service = BuildDraft().ApplyToModelService(profile.Service) };
        if (profile != updated) _textProfiles = _textProfiles.Replace(updated);
    }

    private void CaptureVideoProfile()
    {
        if (_populatingProfiles || _videoProfiles is null || _videoCardId is null) return;
        RememberVideoCard();
        var profile = _videoProfiles.Resolve(_videoCardId);
        var updated = BuildEditedVideoProfile(profile);
        if (!IsSemanticallySameVideoProfile(profile, updated)) _videoProfiles = _videoProfiles.AddOrReplace(updated);
    }

    private void SelectTextProfile(string selectedId)
    {
        var catalog = _textProfiles!;
        var fillId = (HanhuaFillProfileBox.SelectedItem as TextModelProfile)?.Id;
        var profile = catalog.Resolve(selectedId);
        _populatingProfiles = true;
        try
        {
            TextModelProfileBox.ItemsSource = catalog.Profiles;
            TextModelProfileBox.SelectedItem = profile;
            LoadTextProfile(profile);
            PopulateHanhuaFillProfile(fillId);
        }
        finally { _populatingProfiles = false; }
        PopulateTextProfileCards();
        QueueSaveHint();
    }

    private void SelectVideoProfile(string selectedId)
    {
        var catalog = _videoProfiles!;
        var profile = catalog.Resolve(selectedId);
        _populatingProfiles = true;
        try
        {
            VideoModelProfileBox.ItemsSource = catalog.Profiles;
            VideoModelProfileBox.SelectedItem = profile;
            LoadVideoProfile(profile);
        }
        finally { _populatingProfiles = false; }
        PopulateVideoProfileCards();
        QueueSaveHint();
    }

    private bool _profileCardsFit;

    private void UpdateProfileChoices(bool video)
    {
        int count = video ? _videoProfiles?.Profiles.Count ?? 0 : _textProfiles?.Profiles.Count ?? 0;
        var cards = _profileCardsFit && count > 1;
        var picker = video ? VideoModelProfileBox : TextModelProfileBox;
        var host = video ? VideoModelProfileCardsHost : TextModelProfileCardsHost;
        var group = video ? VideoProfileChoices : TextProfileChoices;
        picker.Visibility = cards ? Visibility.Collapsed : Visibility.Visible;
        host.Visibility = cards ? Visibility.Visible : Visibility.Collapsed;
        group.Header = UiLanguage.Pick($"切换模型 · {count} 个档案", count == 1 ? "Switch model · 1 profile" : $"Switch model · {count} profiles");
        group.Description = count switch
        {
            0 => UiLanguage.Pick("从本机添加模型档案。", "Add a local model profile."),
            1 => UiLanguage.Pick("当前只有一个档案。添加其他档案后可在此切换。", "Add another profile to switch models here."),
            _ when cards => UiLanguage.Pick("点选档案，保存后生效。拖动可排序。", "Select a profile and save to apply. Drag to reorder."),
            _ => UiLanguage.Pick("选择档案，保存后生效。", "Select a profile and save to apply.")
        };
    }

    private void PopulateVideoProfileCards()
    {
        VideoModelProfileCardsHost.Children.Clear();
        UpdateProfileChoices(true);
        foreach (var profile in _videoProfiles?.Profiles ?? [])
        {
            var selected = profile.Id == _videoCardId;
            var button = new Button
            {
                Tag = profile.Id,
                Content = new TextBlock { Text = profile.DisplayName, TextTrimming = TextTrimming.CharacterEllipsis, MaxWidth = 240 },
                Style = (Style)Application.Current.Resources["SecondaryButtonStyle"],
                BorderBrush = (Brush)Application.Current.Resources[selected ? "AccentBrush" : "BorderBrush"],
                BorderThickness = new Thickness(selected ? 2 : 1),
            };
            if (selected) _activeVideoName = (TextBlock)button.Content;
            AutomationProperties.SetAutomationId(button, $"VideoModelProfileCard_{profile.Id}");
            AutomationProperties.SetName(button, UiLanguage.Pick("选择视频档案 ", "Select video profile ") + profile.DisplayName);
            ToolTipService.SetToolTip(button, profile.DisplayName);
            ItemReorder.Attach(button, "profiles/video", profile.Id, true, (from, to) => ReorderProfiles(true, from, to));
            button.Click += (_, _) =>
            {
                VideoModelProfileBox.SelectedItem = profile;
                VideoModelProfileCardsHost.Children.OfType<Button>().FirstOrDefault(b => b.Tag as string == profile.Id)
                    ?.Focus(FocusState.Programmatic);
            };
            VideoModelProfileCardsHost.Children.Add(button);
        }
        UpdateMoveButtons(true);
    }

    private string[] ProfileIds(bool video) => video
        ? _videoProfiles!.Profiles.Select(v => v.Id).ToArray()
        : _textProfiles!.Profiles.Select(v => v.Id).ToArray();

    private void UpdateMoveButtons(bool video)
    {
        var ids = ProfileIds(video);
        var index = Array.IndexOf(ids, video ? _videoCardId : _textCardId);
        (video ? EarlierVideoProfileButton : EarlierTextProfileButton).IsEnabled = index > 0;
        (video ? LaterVideoProfileButton : LaterTextProfileButton).IsEnabled = index >= 0 && index < ids.Length - 1;
    }

    private void MoveProfile_Click(object sender, RoutedEventArgs e)
    {
        var video = (sender as Button) == EarlierVideoProfileButton || (sender as Button) == LaterVideoProfileButton;
        var delta = (sender as Button) == EarlierVideoProfileButton || (sender as Button) == EarlierTextProfileButton ? -1 : 1;
        var ids = ProfileIds(video);
        var index = Array.IndexOf(ids, video ? _videoCardId : _textCardId);
        var target = index + delta;
        if (index >= 0 && target >= 0 && target < ids.Length) ReorderProfiles(video, ids[index], ids[target]);
    }

    private void ReorderProfiles(bool video, string from, string to)
    {
        var ids = ProfileIds(video).ToList();
        int target = ids.IndexOf(to);
        if (from == to || target < 0 || !ids.Remove(from)) return;
        ids.Insert(target, from);
        if (video)
        {
            CaptureVideoProfile();
            _videoProfiles = _videoProfiles! with { Profiles = ids.Select(_videoProfiles!.Resolve).ToArray() };
            SelectVideoProfile(_videoCardId!);
        }
        else
        {
            CaptureTextProfile();
            _textProfiles = _textProfiles! with { Profiles = ids.Select(_textProfiles!.Resolve).ToArray() };
            SelectTextProfile(_textCardId!);
        }
    }

    private static string AvailableName(IEnumerable<string> names, string stem)
    {
        var existing = names.ToHashSet(StringComparer.OrdinalIgnoreCase);
        var result = stem;
        for (var i = 2; existing.Contains(result); i++) result = $"{stem} ({i})";
        return result;
    }

    private void NewProfile_Click(object sender, RoutedEventArgs e)
    {
        var video = (sender as Button) == NewVideoProfileButton;
        if (video)
        {
            CaptureVideoProfile();
            var template = _videoProfiles!.Resolve(_videoCardId);
            var name = AvailableName(_videoProfiles.Profiles.Select(v => v.DisplayName),
                template.DisplayName + UiLanguage.Pick(" 副本", " copy"));
            AddVideoProfile(template with { Id = $"video-{Guid.NewGuid():N}", DisplayName = name });
        }
        else
        {
            CaptureTextProfile();
            var template = _textProfiles!.Resolve(_textCardId);
            var name = AvailableName(_textProfiles.Profiles.Select(t => t.DisplayName), UiLanguage.Pick("新文本模型", "New text model"));
            var id = $"text-{Guid.NewGuid():N}";
            AddTextProfile(template with { Id = id, DisplayName = name,
                Service = template.Service with { ModelPath = "", ModelAlias = id[..13] } });
            SetModelOperationStatus(false, UiLanguage.Pick("请为新档案选择模型文件。保存后切换。", "Choose a file for this new profile. Save to switch."), false);
        }
        var box = video ? VideoProfileDisplayNameBox : TextProfileDisplayNameBox;
        box.Focus(FocusState.Programmatic);
        box.SelectAll();
    }

    internal void SaveFirstModel() => SaveButton_Click(HeaderSaveSettingsButton, new RoutedEventArgs());

    public void StageTextImport(string path)
    {
        CaptureTextProfile();
        var profile = TextModelProfileImport.CreateProfile(_textProfiles!, _textProfiles!.Resolve(_textCardId), path);
        AddTextProfile(profile with { DisplayName = AvailableName(_textProfiles.Profiles.Select(t => t.DisplayName), profile.DisplayName) });
    }

    public void StageVideoImport(string directory)
    {
        CaptureVideoProfile();
        var profile = VideoModelProfileImport.CreateCompatibleProfile(_videoProfiles!, _videoProfiles!.Resolve(_videoCardId), directory);
        AddVideoProfile(profile with { DisplayName = AvailableName(_videoProfiles.Profiles.Select(v => v.DisplayName), profile.DisplayName) });
    }

    private void AddTextProfile(TextModelProfile profile)
    {
        _textCards[profile.Id] = _textCards[_textCardId!] with { Support = TextModelSettingSupport.ForProfile(profile) };
        _textProfiles = _textProfiles!.AddOrReplace(profile);
        SelectTextProfile(profile.Id);
        TextModelDownloadHelpButton.Visibility = Visibility.Collapsed;
    }

    private void AddVideoProfile(VideoModelProfile profile)
    {
        _videoCards[profile.Id] = _videoCards[_videoCardId!];
        _videoProfiles = _videoProfiles!.AddOrReplace(profile);
        SelectVideoProfile(profile.Id);
    }

    private void RemoveProfile_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button owner) return;
        var video = (sender as Button) == RemoveVideoProfileButton;
        var ids = ProfileIds(video).ToList();
        var id = video ? _videoCardId! : _textCardId!;
        var index = ids.IndexOf(id);
        if (index < 0) return;
        var blocking = ids.Count == 1 ? UiLanguage.Pick("至少需要一个档案，请先新增。", "Add another profile before removing the last one.")
            : !video && (HanhuaFillProfileBox.SelectedItem as TextModelProfile)?.Id == id
                ? UiLanguage.Pick("汉化填字正在使用此档案，请先在汉化设置中改选。", "Choose another translation profile in Localization first.")
            : video ? VideoPresetRemovalBlock([id]) : null;
        if (blocking is not null) { SetModelOperationStatus(video, blocking, false); return; }
        ids.RemoveAt(index);
        var next = ids[Math.Min(index, ids.Count - 1)];
        var name = (video ? VideoProfileDisplayNameBox : TextProfileDisplayNameBox).Text;
        var nextName = video ? _videoProfiles!.Resolve(next).DisplayName : _textProfiles!.Resolve(next).DisplayName;
        var content = new StackPanel { Spacing = 12, MaxWidth = 310 };
        content.Children.Add(new TextBlock { TextWrapping = TextWrapping.Wrap,
            Text = UiLanguage.Pick($"移除「{name}」？保存后切换到「{nextName}」。模型文件和工作流会保留。",
                $"Remove “{name}”? Saving switches to “{nextName}”. Model files and workflows are kept.") });
        var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        var cancel = new Button { Content = UiLanguage.Pick("取消", "Cancel"),
            Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
        var remove = new Button { Content = UiLanguage.Pick("移除档案", "Remove profile"),
            Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
        AutomationProperties.SetAutomationId(cancel, "CancelProfileRemoval");
        AutomationProperties.SetAutomationId(remove, "ConfirmProfileRemoval");
        row.Children.Add(cancel);
        row.Children.Add(remove);
        content.Children.Add(row);
        var flyout = new Flyout { Content = content };
        cancel.Click += (_, _) => flyout.Hide();
        remove.Click += (_, _) =>
        {
            flyout.Hide();
            if ((video ? _videoCardId : _textCardId) != id) return;
            if (video)
            {
                var catalog = _videoProfiles!;
                _videoProfiles = catalog with { DefaultId = catalog.DefaultId == id ? next : catalog.DefaultId,
                    Profiles = catalog.Profiles.Where(v => v.Id != id).ToArray() };
                _videoCards.Remove(id);
                SelectVideoProfile(next);
            }
            else
            {
                var catalog = _textProfiles!;
                _textProfiles = catalog with { DefaultId = catalog.DefaultId == id ? next : catalog.DefaultId,
                    Profiles = catalog.Profiles.Where(t => t.Id != id).ToArray() };
                _textCards.Remove(id);
                SelectTextProfile(next);
            }
            SetModelOperationStatus(video, UiLanguage.Pick("已从草稿移除，保存后生效。", "Removed from this draft. Save to apply."), false);
        };
        flyout.ShowAt(owner);
    }
}
