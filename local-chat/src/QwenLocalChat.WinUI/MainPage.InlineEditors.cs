using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private void ConnectInlineEditors()
    {
        ChatInstructionFlyout.Closed += (_, _) =>
        {
            if (!_disposed && _initialized && _sessions.Sessions.Count > 0) RebuildChatAttachmentChips();
        };
        ChatIntroduction.ConnectHomeEditor(() => OpenHomeEditor(ChatIntroduction, "chat"),
            async () => await EditHomeShortcutAsync(null));

        AttachPromptFields(MoreButton, StarterWorkspace.Chat);
        AttachPromptFields(VideoSessionMenuButton, StarterWorkspace.Video);
        if (MoreButton.Flyout is MenuFlyout actions)
        {
            var reading = Identify(new MenuFlyoutItem
            {
                Text = UiLanguage.Pick("调整阅读与排版…", "Adjust reading layout…")
            }, "EditReadingHere");
            reading.Click += (_, _) => DispatcherQueue.TryEnqueue(() => ShowReadingTools(MoreButton));
            actions.Items.Add(reading);
            ConnectVoiceCommands(actions);
        }
    }

    private Flyout WorkspaceTools(StackPanel tools, string title, string key)
    {
        tools.RequestedTheme = ActualTheme;
        tools.Width = Math.Clamp(ActualWidth - 128, 212, 330);
        return new Flyout
        {
            Placement = FlyoutPlacementMode.BottomEdgeAlignedLeft,
            Content = FloatingPanel.WithHeader(new ScrollViewer
            {
                Style = (Style)Application.Current.Resources["FormScrollViewerStyle"],
                MaxHeight = Math.Clamp(ActualHeight - 260, 196, 420), Content = tools,
                HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto
            }, title, key)
        };
    }

    private void OpenHomeEditor(WorkspaceIntroduction intro, string workspace)
    {
        if (_disposed || CurrentWorkspaceKey != workspace) return;
        var original = AppearanceController.Current;
        var initial = UiWorkspaceText.For(original, workspace);
        var current = original.ConfiguredArtworkFor(workspace);
        var defaults = UiWorkspaceText.For(original.WithPageText(workspace, null), workspace);
        var title = ChatField("HomeTitle", UiLanguage.Pick("标题", "Title"), initial.Heading);
        var caption = ChatField("HomeDescription", UiLanguage.Pick("说明", "Description"), initial.Description);
        var section = ChatField("HomeSection", UiLanguage.Pick("栏目名", "Section"), initial.Section);
        var idle = ChatField("HomeIdle", UiLanguage.Pick("空闲提示", "Idle message"), initial.Idle);

        var images = new List<(string, string)>
        {
            ("follow", UiLanguage.Pick("跟随全局", "Follow global artwork")),
            ("none", UiLanguage.Pick("不显示图片", "No artwork"))
        };
        images.AddRange(AppearanceCatalog.Artworks.Select(x => (x.Id, UiStyleNames.Artwork(x.Id, x.Name))));
        images.AddRange(original.Library.Select(x => (x.Id, x.Name)));
        var artwork = ChatChoice(UiLanguage.Pick("本页图片", "Page artwork"), "HomeArtwork", images,
            original.WorkspaceArtworkOverrides.ContainsKey(workspace) ? current.ArtworkId : "follow");
        var placement = ChatChoice(UiLanguage.Pick("显示位置", "Placement"), "HomeImagePlacement",
            [("header", UiLanguage.Pick("首页题图", "Page header")), ("background", UiLanguage.Pick("背景", "Background"))], current.Placement);
        var opacity = Identify(new Slider { Minimum = 2, Maximum = 60, StepFrequency = 1, Value = current.Opacity * 100 },
            "HomeOpacity");

        var save = MaterialAction(UiLanguage.Pick("应用到本页", "Apply to page"), "ApplyWorkspaceHome");
        save.Style = (Style)Application.Current.Resources["PrimaryButtonStyle"];
        var cancel = MaterialAction(UiLanguage.Pick("取消", "Cancel"), "CancelWorkspaceHome");
        var reset = MaterialAction(UiLanguage.Pick("恢复默认文字", "Default text"), "HomeDefaultText");
        var extra = new Expander
        {
            Header = UiLanguage.Pick("栏目和空闲提示", "Section and idle text"),
            HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Content = new StackPanel { Spacing = 6, Children = { section, idle, reset } }
        };
        var notice = ChatNote("");
        notice.Visibility = Visibility.Collapsed;
        var buttons = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8, Children = { save, cancel } };
        var tools = new StackPanel { Spacing = 9, Children = { buttons, notice, title, caption, artwork, placement, opacity, extra } };
        var popup = WorkspaceTools(tools, UiLanguage.Pick("编辑本页首页", "Edit this home page"), "home");
        var preview = original;
        bool valid = true;
        bool resetting = false;
        bool defaultSelected = false;
        void Fail(Exception e)
        {
            notice.Text = e.Message;
            notice.Visibility = Visibility.Visible;
            notice.StartBringIntoView();
            valid = false;
        }
        void Update()
        {
            if (resetting || _disposed || CurrentWorkspaceKey != workspace) return;
            try
            {
                var copy = new WorkspacePageText(section.Text, title.Text, caption.Text, idle.Text).Normalize();
                preview = defaultSelected && copy == defaults.Normalize()
                    ? original.WithPageText(workspace, null)
                    : copy == initial.Normalize() ? original : original.WithPageText(workspace, copy);
                var id = ChoiceKey(artwork);
                var role = ChoiceKey(placement);
                placement.Visibility = id is "follow" or "none" ? Visibility.Collapsed : Visibility.Visible;
                opacity.Visibility = placement.Visibility == Visibility.Visible && role == "background"
                    ? Visibility.Visible : Visibility.Collapsed;
                opacity.Header = UiLanguage.Pick($"背景浓淡  {opacity.Value:0}%", $"Opacity  {opacity.Value:0}%");
                if (id == "follow")
                {
                    if (original.WorkspaceArtworkOverrides.ContainsKey(workspace))
                        preview = preview.ClearWorkspaceArtwork(workspace);
                }
                else
                {
                    preview = preview.SetWorkspaceArtwork(workspace, id, role, opacity.Value / 100d);
                }
                valid = true;
                notice.Visibility = Visibility.Collapsed;
                RenderArtwork(preview);
            }
            catch (Exception e) { Fail(e); }
        }

        foreach (var field in new[] { title, caption, section, idle }) field.TextChanged += (_, _) => Update();
        artwork.SelectionChanged += (_, _) => Update();
        placement.SelectionChanged += (_, _) => Update();
        opacity.ValueChanged += (_, _) => Update();
        reset.Click += (_, _) =>
        {
            resetting = defaultSelected = true;
            title.Text = defaults.Heading;
            caption.Text = defaults.Description;
            section.Text = defaults.Section;
            idle.Text = defaults.Idle;
            resetting = false;
            Update();
        };
        cancel.Click += (_, _) => popup.Hide();
        save.Click += (_, _) =>
        {
            if (_disposed || CurrentWorkspaceKey != workspace) { popup.Hide(); return; }
            Update();
            if (!valid) return;
            try
            {
                if (!ReferenceEquals(original, preview)) AppearanceController.SaveWorkspaceHome(original, preview);
                popup.Hide();
            }
            catch (Exception e) { Fail(e); }
        };
        popup.Closed += (_, _) => { if (!_disposed) ApplyArtwork(); };
        Update();
        popup.ShowAt(intro);
    }

    private void ShowReadingTools(FrameworkElement owner)
    {
        var opening = _reading;
        var tools = new StackPanel { Spacing = 7 };
        var popup = WorkspaceTools(tools, UiLanguage.Pick("阅读与排版", "Reading layout"), "reading");
        popup.Placement = FlyoutPlacementMode.TopEdgeAlignedRight;
        Slider Scale(string id, string label, int lo, int hi, int value, string suffix = "")
        {
            var slider = Identify(new Slider { Minimum = lo, Maximum = hi, StepFrequency = 1, Value = value }, id);
            void Label() => slider.Header = $"{label}  {slider.Value:0}{suffix}";
            Label();
            slider.ValueChanged += (_, _) => Label();
            tools.Children.Add(slider);
            return slider;
        }
        var font = Scale("InlineBodySize", UiLanguage.Pick("正文字号", "Text size"),
            ReadingLayoutPreferences.MinimumBodyFontSize, ReadingLayoutPreferences.MaximumBodyFontSize, opening.BodyFontSize);
        var spacing = Scale("InlineLineSpacing", UiLanguage.Pick("正文行距", "Line spacing"), 85, 135, opening.LineSpacingPercent, "%");
        var input = Scale("InlineInputSize", UiLanguage.Pick("输入字号", "Input size"),
            ReadingLayoutPreferences.MinimumInputFontSize, ReadingLayoutPreferences.MaximumInputFontSize, opening.InputFontSize);
        var width = ChatChoice(UiLanguage.Pick("聊天阅读宽度", "Reading width"), "InlineReadingWidth",
            [("720", "720"), ("1040", "1040"), ("0", UiLanguage.Pick("自适应", "Automatic"))], opening.ChatReadingWidth.ToString());
        tools.Children.Add(width);
        var done = MaterialAction(UiLanguage.Pick("完成", "Done"), "FinishInlineReading");
        var undo = MaterialAction(UiLanguage.Pick("撤销本次调整", "Undo adjustments"), "UndoInlineReading");
        tools.Children.Add(new StackPanel { Spacing = 8, Orientation = Orientation.Horizontal, Children = { done, undo } });
        bool restoring = false;
        void Restore(ReadingLayoutPreferences saved)
        {
            // Change reads the whole flyout, so reset every field before the next edit.
            restoring = true;
            try
            {
                font.Value = saved.BodyFontSize;
                input.Value = saved.InputFontSize;
                spacing.Value = saved.LineSpacingPercent;
                width.SelectedItem = width.Items.OfType<ComboBoxItem>()
                    .First(item => Equals(item.Tag, saved.ChatReadingWidth.ToString()));
            }
            finally { restoring = false; }
        }
        void Change()
        {
            if (_disposed || restoring || !int.TryParse(ChoiceKey(width), out int readingWidth)) return;
            var next = _reading with
            {
                BodyFontSize = (int)font.Value, InputFontSize = (int)input.Value,
                LineSpacingPercent = (int)spacing.Value, ChatReadingWidth = readingWidth
            };
            if (_reading == next) return;
            // Preview in the current conversation. Coalesce disk writes while dragging.
            ((ReadingTypography)Application.Current.Resources["ReadingTypeScale"]).Apply(next);
            RememberRatio(next);
            UpdateChatLandingLayout();
            UpdateChatComposerLayout();
        }
        foreach (var slider in new[] { font, spacing, input }) slider.ValueChanged += (_, _) => Change();
        width.SelectionChanged += (_, _) => Change();
        undo.Click += (_, _) =>
        {
            ReadingLayoutChanged(_reading with
            {
                BodyFontSize = opening.BodyFontSize, InputFontSize = opening.InputFontSize,
                LineSpacingPercent = opening.LineSpacingPercent, ChatReadingWidth = opening.ChatReadingWidth
            });
            popup.Hide();
        };
        done.Click += (_, _) => popup.Hide();
        popup.Opened += (_, _) => ReadingPreviewRejected += Restore;
        popup.Closed += (_, _) =>
        {
            ReadingPreviewRejected -= Restore;
            if (!_disposed) FlushLayoutSave();
        };
        popup.ShowAt(owner);
    }
}

