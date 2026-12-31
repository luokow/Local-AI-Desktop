using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private VideoStoryboardDraft? _storyboardDraft;
    // These shortcuts only write the existing per-take override controls. The
    // profile capability bounds remain the source of truth for every value.
    private void RefreshVisualAspectCards()
    {
        if (VideoAspectSummaryText is null || VideoJobWidthBox is null || VideoJobHeightBox is null) return;
        var width = (int)Math.Round(VideoJobWidthBox.Value);
        var height = (int)Math.Round(VideoJobHeightBox.Value);
        VideoAspectSummaryText.Text = width > 0 && height > 0
            ? IsApiVideoDraft ? UiLanguage.Pick("提交 ", "Send ") + DraftFrameLabel(width, height)
                : UiLanguage.Pick($"当前 {width} × {height}", $"Current {width} × {height}") : "";
        UpdateStudioAspectFrame(VideoStudioEmptyPreview.Visibility == Visibility.Visible);
    }

    private void VideoAspectButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: string aspect } || _populatingJobParameters) return;
        var caps = ParameterLimits(CurrentProfile.Capabilities, IsApiVideoDraft);
        var currentWidth = Math.Max(caps.MinimumDimension, (int)Math.Round(VideoJobWidthBox.Value));
        var currentHeight = Math.Max(caps.MinimumDimension, (int)Math.Round(VideoJobHeightBox.Value));
        var longEdge = Math.Max(currentWidth, currentHeight);
        var (width, height) = FitVideoAspect(aspect, longEdge, caps, IsApiVideoDraft);
        VideoJobWidthBox.Value = width;
        VideoJobHeightBox.Value = height;
        _qualityMode = VideoQuality.Manual;
        UpdateJobParameterSummary();
        RefreshVisualAspectCards();
    }

    private void VideoDurationQuickButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: string raw } || !int.TryParse(raw, out var requested)
            || _populatingJobParameters) return;
        var caps = CurrentProfile.Capabilities;
        var seconds = Math.Clamp(requested, caps.MinimumDurationSeconds, caps.MaximumDurationSeconds);
        if ((int)Math.Round(VideoJobDurationBox.Value) == seconds)
        {
            UpdateJobParameterSummary();
            return;
        }
        // Assigning the existing NumberBox intentionally reuses its persisted
        // override, validation, preview refresh and session-capture path.
        VideoJobDurationBox.Value = seconds;
    }

    internal static (int Width, int Height) FitVideoAspect(string aspect, int longEdge, VideoGenerationCapabilities caps, bool remote)
    {
        if (remote)
        {
            int shortEdge = Math.Max(caps.MinimumDimension, (int)Math.Round(longEdge * 9d / 16d));
            return aspect switch
            {
                "portrait" => (shortEdge, longEdge), "square" => (longEdge, longEdge), _ => (longEdge, shortEdge)
            };
        }
        var target = aspect switch
        {
            "portrait" => (width: (int)Math.Round(longEdge * 9d / 16d), height: longEdge),
            "square" => (width: longEdge, height: longEdge),
            _ => (width: longEdge, height: (int)Math.Round(longEdge * 9d / 16d))
        };
        int Snap(int value) => Math.Clamp((int)Math.Round(value / (double)caps.DimensionStep) * caps.DimensionStep,
            caps.MinimumDimension, caps.MaximumDimension);
        return FitAspectToCapabilities(Snap(target.width), Snap(target.height), caps);
    }

    private static (int Width, int Height) FitAspectToCapabilities(int desiredWidth, int desiredHeight,
        VideoGenerationCapabilities caps)
    {
        // The shortcut must not leave an appealing-looking card that the selected
        // profile will reject for pixels. Keep the requested ratio as closely as a
        // supported width/height pair permits, while retaining as much of the
        // current working area as the profile allows.
        var desiredRatio = desiredWidth / (double)Math.Max(1, desiredHeight);
        var desiredArea = Math.Min((long)desiredWidth * desiredHeight, caps.MaximumPixels);
        var bestScore = double.MaxValue;
        var best = (Width: caps.MinimumDimension, Height: caps.MinimumDimension);
        for (var width = caps.MinimumDimension; width <= caps.MaximumDimension; width += caps.DimensionStep)
        {
            var maximumHeight = Math.Min(caps.MaximumDimension, caps.MaximumPixels / width);
            if (maximumHeight < caps.MinimumDimension) continue;
            for (var height = caps.MinimumDimension; height <= maximumHeight; height += caps.DimensionStep)
            {
                var ratioError = Math.Abs(Math.Log((width / (double)height) / desiredRatio));
                var areaError = Math.Abs(Math.Log((width * (double)height) / Math.Max(1, desiredArea)));
                var score = 4 * ratioError + areaError;
                if (score >= bestScore) continue;
                (bestScore, best) = (score, (width, height));
            }
        }
        return best;
    }

    private void PreviewFirstFrameButton_Click(object sender, RoutedEventArgs e) => ShowImagePreview(_firstFramePath,
        UiLanguage.Pick("首帧预览", "First-frame preview"));

    private void PreviewLastFrameButton_Click(object sender, RoutedEventArgs e) => ShowImagePreview(_lastFramePath,
        UiLanguage.Pick("尾帧预览", "Last-frame preview"));

    private void ShowImagePreview(string? path, string title)
    {
        if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
        {
            ShowWorkspaceNotice(UiLanguage.Pick("还没有可预览的图片。", "There is no image to preview."));
            return;
        }
        var image = new Image
        {
            Source = new BitmapImage(new Uri(path)), Stretch = Microsoft.UI.Xaml.Media.Stretch.Uniform,
            MaxHeight = 520, MaxWidth = 760
        };
        AutomationProperties.SetAutomationId(image, "VideoImagePreview");
        var dialog = new ContentDialog
        {
            Tag = new FloatingPanel.Purpose("video-preview"),
            XamlRoot = XamlRoot, RequestedTheme = ActualTheme, Title = title, Content = image,
            CloseButtonText = UiLanguage.Pick("关闭", "Close")
        };
        _ = DialogAppearance.AllowPreviewDismiss(dialog).ShowAsync();
    }

    private void SwapVideoFramesButton_Click(object sender, RoutedEventArgs e)
    {
        if (string.IsNullOrWhiteSpace(_firstFramePath) || string.IsNullOrWhiteSpace(_lastFramePath))
        {
            ShowWorkspaceNotice(UiLanguage.Pick("选择首帧和尾帧后才能交换。", "Choose both frames before swapping."));
            return;
        }
        RememberPendingReferences();
        ActiveSession.SwapTransferredFrames();
        (_firstFramePath, _lastFramePath) = (_lastFramePath, _firstFramePath);
        UpdateMediaPathLabels();
        ShowWorkspaceNotice(UiLanguage.Pick("已交换首尾帧。", "First and last frames swapped."));
    }

    private async void VideoShotPreviewButton_Click(object sender, RoutedEventArgs e)
    {
        var view = DescribeShot();
        if (view.Story is not { Scenes.Length: > 1 } story)
        {
            OpenVideoPromptEditor();
            return;
        }
        var owner = ActiveSession.Id;
        var original = VideoPromptInput.Text;
        var caps = CurrentProfile.Capabilities;
        var originalDraft = _storyboardDraft is { } saved && saved.Matches(original)
            ? saved : VideoStoryboardDraft.FromStory(story);
        var shots = originalDraft.Shots.ToList();
        var body = new StackPanel { Spacing = 10, MinWidth = Math.Clamp(ActualWidth - 110, 200, 430) };
        var cards = new StackPanel { Spacing = 12 };
        var status = new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], };
        AutomationProperties.SetAutomationId(status, "VideoStoryboardStatus");
        body.Children.Add(status);
        if (!string.IsNullOrWhiteSpace(view.Warning))
            body.Children.Add(new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = view.Warning, TextWrapping = TextWrapping.Wrap });
        var group = "video/shots/" + Guid.NewGuid().ToString("N");
        var dirty = false;
        var review = new CheckBox
        {
            IsChecked = originalDraft.ReviewEachShot,
            Content = new TextBlock { Text = UiLanguage.Pick("每拍完一镜先停下查看，再决定是否继续",
                "Pause after each shot for review"), TextWrapping = TextWrapping.Wrap }
        };
        AutomationProperties.SetAutomationId(review,"VideoReviewEachShot");
        review.Checked += (_,_) => dirty = true;
        review.Unchecked += (_,_) => dirty = true;
        body.Children.Add(review);
        body.Children.Add(cards);
        VideoStoryboardDraft? pending = null;
        VideoStoryboardDraft Edited() => originalDraft with { Shots = shots.ToArray(), ReviewEachShot = review.IsChecked == true };
        void Summary()
        {
            var total = shots.Sum(s => s.Seconds);
            status.Text = UiLanguage.Pick($"{shots.Count} 镜，共 {total} 秒。拖动镜号或用箭头调序，只修改草稿。",
                $"{shots.Count} shots, {total} s. Drag the shot number or use the arrows. Draft only.");
        }
        void Update(int i, VideoStoryboardShot shot)
        {
            if (i >= shots.Count || shots[i] == shot) return;
            shots[i] = shot;
            dirty = true;
            Summary();
        }
        void Move(int from, int to)
        {
            if (from == to || from < 0 || from >= shots.Count || to < 0 || to >= shots.Count) return;
            var shot = shots[from];
            shots.RemoveAt(from);
            shots.Insert(to, shot);
            Rebuild(to);
        }
        void Rebuild(int focus = -1)
        {
            if (focus >= 0) dirty = true;
            Summary();
            cards.Children.Clear();
            var preview = Edited().Normalize(caps)?.ToStory(caps, UiLanguage.IsEnglish);
            if (preview is { Error: VideoEditReason.None })
                preview = preview.ForLocationChanges(WorkflowIdentity().FrameOnly, PictureInputs(ReadMediaInputs(), preview.Finish).Mode);
            for (var index = 0; index < shots.Count; index++)
            {
                var i = index;
                var record = shots[i];
                var number = i + 1;
                string Id(string element) => $"VideoStoryboard{element}_{number}";
                var handle = new Button
                {
                    Content = UiLanguage.Pick($"⠿ 第 {number} 镜", $"⠿ Shot {number}"),
                    Style = (Style)Application.Current.Resources["QuietToolbarButtonStyle"],
                    Padding = new Thickness(4, 2, 4, 2)
                };
                AutomationProperties.SetAutomationId(handle, Id("Shot"));
                ToolTipService.SetToolTip(handle, UiLanguage.Pick("拖动调序，单击编辑动作", "Drag to reorder or click to edit the action"));
                ItemReorder.Attach(handle, group, i.ToString(), false, (from, to) => Move(int.Parse(from), int.Parse(to)));
                var seconds = new NumberBox
                {
                    Minimum = caps.MinimumDurationSeconds, Maximum = caps.MaximumDurationSeconds,
                    Value = record.Seconds, SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Compact, Width = 78
                };
                ReadingTypography.SetInterfaceSize(seconds, 14);
                NumberBoxEditDisplay.SetEnabled(seconds, true);
                AutomationProperties.SetName(seconds, UiLanguage.Pick($"第 {number} 镜秒数", $"Shot {number} duration in seconds"));
                AutomationProperties.SetAutomationId(seconds, Id("Seconds"));
                seconds.ValueChanged += (_, _) =>
                {
                    if (!seconds.IsLoaded || !double.IsFinite(seconds.Value)) return;
                    var value = (int)Math.Round(seconds.Value);
                    if (seconds.Value != value) seconds.Value = value;
                    Update(i, shots[i] with { Seconds = value });
                };
                var action = new TextBox
                {
                    Text = record.Action, TextWrapping = TextWrapping.Wrap, AcceptsReturn = true, MaxHeight = 108,
                    PlaceholderText = UiLanguage.Pick("描述本镜的动作", "Describe this shot")
                };
                AutomationProperties.SetName(action, UiLanguage.Pick($"第 {number} 镜动作", $"Action for shot {number}"));
                AutomationProperties.SetAutomationId(action, Id("Action"));
                action.TextChanged += (_, _) =>
                {
                    if (action.IsLoaded && i < shots.Count) Update(i, shots[i] with { Action = action.Text });
                };
                handle.Click += (_, _) => action.Focus(FocusState.Programmatic);
                Button Command(string key, string glyph, string name, Action run, bool enabled = true)
                {
                    var button = new Button { Content = new FontIcon { Glyph = glyph, FontSize = 13 },
                        MinWidth = 32, MinHeight = 32, Padding = new Thickness(4), IsEnabled = enabled,
                        Style = (Style)Application.Current.Resources["QuietToolbarButtonStyle"] };
                    AutomationProperties.SetAutomationId(button, Id(key));
                    AutomationProperties.SetName(button, name);
                    ToolTipService.SetToolTip(button, name);
                    button.Click += (_, _) => run();
                    return button;
                }
                var row = new ChipWrapPanel();
                row.Children.Add(handle);
                row.Children.Add(seconds);
                row.Children.Add(new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = UiLanguage.Pick("秒", "s"), Margin = new Thickness(3,0,8,0), VerticalAlignment = VerticalAlignment.Center });
                row.Children.Add(Command("MoveUp", "\uE74A", UiLanguage.Pick("上移", "Move up"), () => Move(i, i - 1), i > 0));
                row.Children.Add(Command("MoveDown", "\uE74B", UiLanguage.Pick("下移", "Move down"), () => Move(i, i + 1), i < shots.Count - 1));
                row.Children.Add(Command("Copy", "\uE8C8", UiLanguage.Pick("复制本镜", "Duplicate shot"),
                    () => { shots.Insert(i + 1, shots[i]); Rebuild(i + 1); }, shots.Count < 1000));
                row.Children.Add(Command("Delete", "\uE74D", UiLanguage.Pick("移除此镜", "Remove shot"),
                    () => { shots.RemoveAt(i); Rebuild(Math.Min(i, shots.Count - 1)); }, shots.Count > 2));
                var options = new StackPanel { Spacing = 4 };
                void Field(string key, string label, string? value, Func<VideoStoryboardShot,string,VideoStoryboardShot> change)
                {
                    var box = new TextBox { Text = value ?? "", PlaceholderText = label, TextWrapping = TextWrapping.Wrap };
                    AutomationProperties.SetName(box, label);
                    AutomationProperties.SetAutomationId(box, Id(key));
                    box.TextChanged += (_, _) =>
                    {
                        if (box.IsLoaded && i < shots.Count) Update(i, change(shots[i], box.Text));
                    };
                    options.Children.Add(box);
                }
                Field("Camera", UiLanguage.Pick("运镜，如缓慢推近", "Camera, e.g. slow push in"), record.Camera,
                    (shot, text) => shot with { Camera = text });
                Field("Transition", UiLanguage.Pick("与上一镜的衔接", "Transition from the previous shot"), record.Transition,
                    (shot, text) => shot with { Transition = text });
                Field("Reference", UiLanguage.Pick("参考提示，如 <Picture 1>，沿用已选素材", "Reference cue, e.g. <Picture 1> from selected files"),
                    record.Reference, (shot, text) => shot with { Reference = text });
                var scene = preview?.Scenes.ElementAtOrDefault(i);
                var opening = scene is { OpeningFrame: not null } ? OpeningFrameLabel(scene) : "";
                var route = scene is null ? UiLanguage.Pick("待检查", "Check shot")
                    : opening.Length > 0 ? UiLanguage.Pick($"指定首帧：{opening}", $"Selected opening: {opening}")
                    : scene.FreshLocation ? UiLanguage.Pick("重新取景", "New location")
                    : scene.SubjectReference ? UiLanguage.Pick("沿用主体参考", "Subject reference")
                    : i == 0 ? UiLanguage.Pick("起拍", "Opening")
                    : VideoMediaCapabilities.IsReferenceFamily(_conditioningMode) ? UiLanguage.Pick("沿用参考", "Keep references")
                    : UiLanguage.Pick("接上一镜末帧", "Continue from previous frame");
                var details = new Expander
                {
                    Header = new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"],
                        Text = UiLanguage.Pick($"{route}，运镜、衔接与参考", $"{route}, camera, transition and reference") },
                    Content = options, HorizontalAlignment = HorizontalAlignment.Stretch,
                    HorizontalContentAlignment = HorizontalAlignment.Stretch
                };
                AutomationProperties.SetAutomationId(details, Id("Details"));
                var card = new StackPanel { Spacing = 4, Children = { row, action, details } };
                cards.Children.Add(card);
                if (i == focus) DispatcherQueue.TryEnqueue(() =>
                {
                    if (card.IsLoaded) { action.Focus(FocusState.Programmatic); card.StartBringIntoView(); }
                });
            }
        }
        Rebuild();
        var add = new Button { Style = (Style)Application.Current.Resources["ToolbarButtonStyle"], Content = UiLanguage.Pick("＋ 添加一镜", "＋ Add shot") };
        AutomationProperties.SetAutomationId(add, "VideoStoryboardAddShot");
        add.Click += (_, _) =>
        {
            if (shots.Count >= 1000) return;
            shots.Add(new("", caps.MinimumDurationSeconds));
            Rebuild(shots.Count - 1);
        };
        body.Children.Add(add);
        var source = new TextBox
        {
            Text = original, IsReadOnly = true, TextWrapping = TextWrapping.Wrap, MaxHeight = 140,
            Header = UiLanguage.Pick("修改前的拍摄稿", "Original draft")
        };
        AutomationProperties.SetAutomationId(source, "VideoStoryboardDraftEditor");
        body.Children.Add(source);
        body.Children.Add(new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = view.Files, TextWrapping = TextWrapping.Wrap });
        var dialog = new ContentDialog
        {
            Tag = new FloatingPanel.Purpose("storyboard"),
            XamlRoot = XamlRoot, RequestedTheme = ActualTheme, Title = UiLanguage.Pick("编辑分镜", "Edit storyboard"),
            Content = new ScrollViewer
            {
                Style = (Style)Application.Current.Resources["FormScrollViewerStyle"],
                Content = body,
                MaxHeight = Math.Clamp(ActualHeight - 170, 180, 590),
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto
            },
            PrimaryButtonText = UiLanguage.Pick("应用拍摄稿", "Apply draft"), CloseButtonText = UiLanguage.Pick("取消", "Cancel")
        };
        dialog.PrimaryButtonClick += (_, args) =>
        {
            if (!dirty) return;
            var draft = Edited().Normalize(caps);
            var parsed = draft?.ToStory(caps, UiLanguage.IsEnglish);
            if (parsed is not { Error: VideoEditReason.None } || parsed.Scenes.Length != shots.Count)
            {
                args.Cancel = true;
                status.Text = UiLanguage.Pick("请补全每镜动作，并检查时长和分镜编号。", "Complete each action and check durations and numbering.");
                status.StartBringIntoView();
                return;
            }
            pending = draft;
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || pending is null || _detaching) return;
        if (owner != ActiveSession.Id || original != VideoPromptInput.Text)
        {
            ShowWorkspaceNotice(UiLanguage.Pick("当前拍摄稿已变化，未覆盖。", "The current draft changed and was left untouched."));
            return;
        }
        VideoPromptInput.Text = pending.ToPrompt(UiLanguage.IsEnglish);
        _storyboardDraft = pending;
        // Board cards follow their shot when the user reorders the storyboard.  Ordinary
        // legacy drafts have no cards and retain their existing media choice unchanged.
        if (pending.TryUpdateOpening(originalDraft, _conditioningMode, _firstFramePath, out var opening))
        {
            _firstFramePath = opening;
            _conditioningMode = string.IsNullOrWhiteSpace(_firstFramePath)
                ? VideoConditioningMode.Text : VideoConditioningMode.FirstFrame;
            UpdateMediaPathLabels();
        }
        FlushActiveDraft();
        RefreshShotPreview();
        VideoPromptInput.Focus(FocusState.Programmatic);
    }
}
