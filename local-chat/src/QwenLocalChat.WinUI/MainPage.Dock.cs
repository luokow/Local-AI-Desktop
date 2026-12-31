using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Hosting;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using Windows.Foundation;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private bool? _acrossLayout;
    private ListViewItem? _positionedMode;
    private readonly TranslateTransform _indicatorPosition = new();
    private bool MotionEnabled => _reading.InterfaceMotion && new Windows.UI.ViewManagement.UISettings().AnimationsEnabled;

    // The same command objects, session list and keyboard accelerators survive every move.
    private double ArrangeDock()
    {
        bool across = Across, right = _reading.NavigationDock == "right", bottom = _reading.NavigationDock == "bottom";
        bool mini = ActualWidth < 760;
        bool symbols = across ? ActualWidth < (UiLanguage.IsEnglish ? 1000 : 862) + 20 * Math.Max(0, _reading.UiFontSize - 14) : mini;
        bool full = across && ActualWidth >= (UiLanguage.IsEnglish ? 1060 : 908) + 20 * Math.Max(0, _reading.UiFontSize - 14);
        var star = new GridLength(1, GridUnitType.Star);
        double side = mini ? 64 : ActualWidth >= 1120 ? 220 : UiLanguage.IsEnglish && _reading.UiFontSize >= 20 ? 204 : 188;
        var space = across ? PinnedDock ? 224 : 0 : side;
        RailColumn.Width = right ? star : new GridLength(space);
        RightColumn.Width = right ? new GridLength(space) : star;
        Grid.SetColumn(WorkspaceRail, right ? 1 : 0);
        Grid.SetColumnSpan(WorkspaceRail, across ? 2 : 1);
        Grid.SetRow(WorkspaceRail, bottom ? 3 : 0);
        Grid.SetRowSpan(WorkspaceRail, across ? 1 : 4);
        Grid.SetColumn(WorkspaceLayoutHost, right ? 0 : 1);
        Grid.SetColumn(WorkspaceBackdrop, right ? 0 : 1);
        Grid.SetRow(WorkspaceLayoutHost, across ? 1 : 0);
        Grid.SetRowSpan(WorkspaceLayoutHost, across ? 1 : 4);

        if (_acrossLayout != across)
        {
            _acrossLayout = across;
            _positionedMode = null;
            DockSelection.RenderTransform = _indicatorPosition;
            RailLayout.ColumnDefinitions.Clear();
            RailLayout.RowDefinitions.Clear();
            if (across)
            {
                for (int i = 0; i < 10; ++i)
                    RailLayout.ColumnDefinitions.Add(new ColumnDefinition { Width = i is 3 or 5 ? star : GridLength.Auto });
            }
            else
            {
                for (int i = 0; i < 9; ++i)
                    RailLayout.RowDefinitions.Add(new RowDefinition { Height = i == 4 ? star : GridLength.Auto });
            }
            void Place(FrameworkElement child, int column, int row)
            {
                Grid.SetColumn(child, across ? column : 0);
                Grid.SetRow(child, across ? 0 : row);
                child.VerticalAlignment = across ? VerticalAlignment.Center : VerticalAlignment.Stretch;
            }
            Place(WorkspaceIdentityRow, 0, 0);
            Place(CompactHistoryButton, 1, 4);
            Place(SearchDockButton, 2, 2);
            Place(RailModes, 4, 3);
            PlaceNewCommand();
            NewSessionButton.VerticalAlignment = across ? VerticalAlignment.Center : VerticalAlignment.Stretch;
            Place(ReturnRunningButton, 6, 5);
            Place(TasksDockButton, 8, 7);
            Place(SettingsRailHost, 9, 8);
            Grid.SetRow(RailLandscape, across ? 0 : 4);
            if (RailHistory.Parent is Panel parent && parent != (across ? DockHistoryHost : RailLayout))
            {
                parent.Children.Remove(RailHistory);
                (across ? DockHistoryHost : RailLayout).Children.Add(RailHistory);
            }
            Grid.SetRow(RailHistory, across ? 0 : 4);
            RailHistory.Margin = new Thickness(0, across ? 0 : 14, 0, 0);
            RailHistory.Padding = new Thickness(0, 12, 0, 0);
            RailHistory.BorderThickness = new Thickness(0, across ? 0 : 1, 0, 0);
            OrientModes();
        }

        var text = (Brush)Application.Current.Resources[across ? "TextPrimaryBrush" : "RailTextBrush"];
        WorkspaceRail.Background = (Brush)Application.Current.Resources[across ? "TransparentBrush" : "RailBrush"];
        SideMaterial.Visibility = DockSubtitle.Visibility = across ? Visibility.Collapsed : Visibility.Visible;
        DockWordmark.Foreground = SettingsButton.Foreground = CompactHistoryButton.Foreground =
            SearchDockButton.Foreground = ReturnRunningButton.Foreground = TasksDockButton.Foreground = text;
        var returnLabel = across ? ActualWidth >= (UiLanguage.IsEnglish ? 1160 : 1040) + 18 * Math.Max(0, _reading.UiFontSize - 14) : !mini;
        ReturnRunningLabel.Visibility = returnLabel ? Visibility.Visible : Visibility.Collapsed;
        ReturnRunningButton.Width = across && !returnLabel ? 36 : double.NaN;
        RailLayout.ColumnSpacing = across ? mini ? 2 : 7 : 0;
        var inset = mini ? 6 : ActualWidth >= 900 ? 32 : 16;
        RailLayout.Margin = across ? new Thickness(inset, bottom ? 6 : WorkspaceLayoutMetrics.CaptionHeight + 3, inset, bottom ? 14 : 4)
            : new Thickness(mini ? 6 : 13, WorkspaceLayoutMetrics.CaptionHeight, mini ? 6 : 13, 12);
        WorkspaceIdentityRow.Margin = across ? new Thickness(0,0,mini ? 0 : 12,0) : new Thickness(5,0,0,16);
        WorkspaceIdentityRow.Visibility = across && ActualWidth < 480 ? Visibility.Collapsed : Visibility.Visible;
        BrandIconSurface.Width = BrandIconSurface.Height = across ? 32 : 38;
        RailWordmark.Visibility = mini ? Visibility.Collapsed : Visibility.Visible;
        RailGroupLabel.Visibility = !CompactRail && SelectedWorkspace is not null ? Visibility.Visible : Visibility.Collapsed;
        var clips = UiLanguage.Pick("本对话的临时摘录，退出后清空", "Temporary clips in this chat  Cleared on exit");
        AutomationProperties.SetName(OpenClipsButton, clips);
        ToolTipService.SetToolTip(OpenClipsButton, clips);
        SearchDockLabel.Text = UiLanguage.Pick("搜索   Ctrl+K", "Search   Ctrl+K");
        TasksDockLabel.Text = UiLanguage.Pick("任务", "Tasks");
        SearchDockLabel.Visibility = SettingsRailLabel.Visibility = CompactRail ? Visibility.Collapsed : Visibility.Visible;
        TasksDockLabel.Visibility = NewChatRailLabel.Visibility = !CompactRail || full ? Visibility.Visible : Visibility.Collapsed;
        foreach (var (button, title) in new[] { (SearchDockButton, UiLanguage.Pick("搜索会话和任务   Ctrl+K", "Search sessions and tasks   Ctrl+K")), (TasksDockButton, UiLanguage.Pick("任务中心", "Tasks")) })
        {
            AutomationProperties.SetName(button, title);
            ToolTipService.SetToolTip(button, title);
        }
        SettingsRailHost.Padding = across ? new Thickness(0) : new Thickness(0,6,0,0);
        SettingsRailHost.BorderThickness = new Thickness(0,across ? 0 : 1,0,0);
        CompactHistoryButton.Margin = across ? new Thickness(0) : new Thickness(0,10,0,0);
        CompactHistoryButton.VerticalAlignment = across ? VerticalAlignment.Center : VerticalAlignment.Top;
        SearchDockButton.Width = SettingsRailHost.Width = across ? 40 : double.NaN;
        NewSessionButton.Width = across
            ? full ? (UiLanguage.IsEnglish ? 160 : 112) + Math.Max(0, _reading.UiFontSize - 14) * (UiLanguage.IsEnglish ? 5 : 4) : 38
            : double.NaN;
        NewSessionButton.Background = (Brush)Application.Current.Resources[across ? "InputMaterial" : "RailCommandBrush"];
        NewSessionButton.Foreground = text;
        NewSessionButton.BorderBrush = (Brush)Application.Current.Resources[across ? "ComposerEdgeBrush" : "RailCommandEdgeBrush"];
        TasksDockButton.Width = across ? full ? 84 : 38 : double.NaN;
        // Equalise the total width to either side so the dock does not move
        // as the active document or the status chip changes.
        RailModes.Margin = across && ActualWidth >= (UiLanguage.IsEnglish ? 1130 : 990)
            ? new Thickness(0, 0, full ? 91 : 137, 0) : new Thickness(0, across ? 0 : 10, 0, 0);
        ChatRailLabel.Visibility = VideoRailLabel.Visibility = HanhuaRailLabel.Visibility = ImageDockLabel.Visibility = symbols ? Visibility.Collapsed : Visibility.Visible;
        foreach (var row in ModeSelector.Items.OfType<ListViewItem>().Select(item => item.Content)
            .Append(SettingsButton.Content).OfType<Grid>())
        {
            // A Grid reserves column spacing even for a collapsed label.
            // In the icon-only settings cell that used to clip the gear.
            row.ColumnSpacing = ReferenceEquals(row, SettingsButton.Content)
                ? (CompactRail ? 0 : RailRowSpacing)
                : (symbols ? 0 : RailRowSpacing);
            row.HorizontalAlignment = across || symbols ? HorizontalAlignment.Center : HorizontalAlignment.Stretch;
        }
        foreach (var item in ModeSelector.Items.OfType<ListViewItem>())
        {
            item.Width = !across ? double.NaN : symbols ? ActualWidth < 520 ? 40 : 54
                : (UiLanguage.IsEnglish ? 136 : 108) + 4 * Math.Max(0, _reading.UiFontSize - 14);
            item.MinHeight = across ? 36 : 40;
            item.Padding = new Thickness(0,across ? 4 : 7,0,across ? 4 : 7);
            ApplyRailSelection(item, item == SelectedWorkspace);
        }
        ModePill.Padding = new Thickness(4);
        QueueDockSelection();
        return space;
    }

    private bool HasLandingDraft()
    {
        if (IsImageHome) return HasImageWork(_images!.Active);
        if (SelectedWorkspace == VideoModeItem) return !string.IsNullOrWhiteSpace(VideoPanel?.HomePrompt);
        if (SelectedWorkspace != ChatModeItem) return false;
        if (!string.IsNullOrWhiteSpace(InputBox.Text) || _attachmentPaths.Count != 0) return true;
        return _sessions.Sessions.Count > 0 && (_sessions.Active.DraftReference != null
            || _sessions.Active.Manuscript is { HasWork: true } || _sessions.Active.TaskProgress is { IsEmpty: false });
    }

    private void PlaceNewCommand()
    {
        var slot = !Across ? RailLayout :
            WorkspaceSessionBar.Visibility != Visibility.Visible && HasLandingDraft() ? DraftNewSlot : SessionNewSlot;
        // A collapsed session bar may never have been loaded. Its child is
        // still in Children even when Parent and the visual parent are null.
        if (slot.Children.Contains(NewSessionButton)) return;
        var old = SessionNewSlot.Children.Contains(NewSessionButton) ? SessionNewSlot :
            DraftNewSlot.Children.Contains(NewSessionButton) ? DraftNewSlot : RailLayout;
        old.Children.Remove(NewSessionButton);
        Grid.SetRow(NewSessionButton, slot == RailLayout ? 1 : 0);
        Grid.SetColumn(NewSessionButton, slot == DraftNewSlot ? 1 : 0);
        slot.Children.Add(NewSessionButton);
    }

    private void ComposerModel_Click(object sender, RoutedEventArgs e)
    {
        if (CurrentApiArea is { } area && CurrentApiScope(area) != null) OpenWorkspaceApi(area);
        else if (SelectedWorkspace == ImageDockButton) OpenSettings(SettingsSectionKind.Image);
        else OpenSettings(SettingsSectionKind.ForWorkspace(SelectedWorkspace == VideoModeItem, SelectedWorkspace == HanhuaModeItem), showChatApi: ShowingChatApi);
    }

    private void OrientModes()
    {
        if (ModeSelector.ItemsPanelRoot is StackPanel items)
            items.Orientation = Across ? Orientation.Horizontal : Orientation.Vertical;
    }

    private void DockModes_Loaded(object sender, RoutedEventArgs args)
    {
        OrientModes();
        QueueDockSelection();
    }

    private void DockModes_SizeChanged(object sender, SizeChangedEventArgs args) => QueueDockSelection();

    private void QueueDockSelection()
    {
        if (!ModeSelector.IsLoaded) return;
        DispatcherQueue.TryEnqueue(() =>
        {
            if (!ModeSelector.IsLoaded || SelectedWorkspace is not { } item || item.ActualWidth <= 0)
            {
                _positionedMode = null;
                DockSelection.Visibility = Visibility.Collapsed;
                return;
            }
            Point position = item.TransformToVisual(ModeSelector).TransformPoint(new Point());
            var x = _indicatorPosition.X - position.X;
            var y = _indicatorPosition.Y - position.Y;
            DockSelection.Visibility = Visibility.Visible;
            DockSelection.Width = item.ActualWidth;
            DockSelection.Height = item.ActualHeight;
            _indicatorPosition.X = position.X;
            _indicatorPosition.Y = position.Y;
            // Layout and selection can both queue positioning in the same turn.
            // Only the first callback observing a different item owns the slide.
            if (_positionedMode is not null && _positionedMode != item && (x != 0 || y != 0) && MotionEnabled)
                SlideIn(DockSelection, x, y);
            _positionedMode = item;
        });
    }

    private void SlideIn(UIElement element, double x, double y)
    {
        // Asking for the backing Visual of an elevated XAML card can apply its
        // layout offset twice to hit testing. Animate the UIElement itself and
        // preserve the Z translation used by its ThemeShadow.
        var compositor = ElementCompositionPreview.GetElementVisual(this).Compositor;
        var move = compositor.CreateVector3KeyFrameAnimation();
        move.Target = nameof(UIElement.Translation);
        float z = element.Translation.Z;
        move.InsertKeyFrame(0, new((float)x, (float)y, z));
        move.InsertKeyFrame(1, new(0, 0, z),
            compositor.CreateCubicBezierEasingFunction(new(0.2f, 0.75f), new(0.2f, 1)));
        move.Duration = TimeSpan.FromMilliseconds(235);
        element.StartAnimation(move);
    }
}

