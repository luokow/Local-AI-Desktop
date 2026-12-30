using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private string? _displayedBrandIcon;
    private string _displayedChatIdle = string.Empty;
    private Dictionary<(string Id, int Width), ImageSource> _artworkImages = [];

    private void ApplyArtwork()
    {
        var preferences = AppearanceController.Current;
        RefreshEntryLabels(preferences);
        if (SendButton.ContentTemplate != null) SetSendLabel();
        if (ShowingImages && _images != null) UpdateImageAction();
        VideoPanel?.RefreshActionLabel();
        HanhuaPanel?.RefreshActionLabel();
        RenderArtwork(preferences);
    }

    private void RenderArtwork(AppearancePreferences prefs)
    {
        var nextImages = new Dictionary<(string Id, int Width), ImageSource>();
        ImageSource? Image(string id, int width)
        {
            var key = (id, width);
            if (nextImages.TryGetValue(key, out var image)) return image;
            if (!_artworkImages.TryGetValue(key, out image)) image = AppearanceController.ArtworkBitmap(id, width);
            if (image is not null) nextImages[key] = image;
            return image;
        }

        var canvas = ((SolidColorBrush)Application.Current.Resources["WindowBackgroundBrush"]).Color;
        var accent = ((SolidColorBrush)Application.Current.Resources["AccentBrush"]).Color;
        var dark = canvas.R + canvas.G + canvas.B < 380;
        // Keep dark paper neutral across the reading area. Only the far edge picks up the accent.
        PaperLight.Color = Windows.UI.Color.FromArgb((byte)(dark ? 0 : 132), 255, 255, 255);
        PaperMiddle.Color = Windows.UI.Color.FromArgb((byte)(dark ? 0 : 34), 255, 255, 255);
        PaperTint.Color = Windows.UI.Color.FromArgb((byte)(dark ? 4 : 8), accent.R, accent.G, accent.B);
        var selectedArtwork = prefs.ArtworkFor(CurrentWorkspaceKey ?? "chat");
        var backdrop = selectedArtwork.Placement == "background";
        WorkspaceBackdrop.Source = backdrop ? Image(selectedArtwork.ArtworkId, 1920) : null;
        WorkspaceBackdrop.Opacity = selectedArtwork.Opacity;

        if (!string.Equals(_displayedBrandIcon, prefs.IconId, StringComparison.Ordinal))
        {
            var icon = AppearanceController.IconBitmap(prefs.IconId, 96);
            BrandIconImage.Source = icon;
            foreach (var entry in TranscriptItems)
                entry.SetBrandIcon(icon);
            _displayedBrandIcon = prefs.IconId;
        }

        void ApplyIntroduction(WorkspaceIntroduction introduction, string workspace)
        {
            var copy = UiWorkspaceText.For(prefs, workspace);
            introduction.InterfaceMotion = _reading.InterfaceMotion;
            introduction.SimpleChatHome = (workspace is "chat" or "image") && !prefs.PageTextOverrides.ContainsKey(workspace);
            introduction.Section = copy.Section;
            introduction.Heading = copy.Heading;
            introduction.Description = copy.Description;
            if (workspace == "hanhua")
                HanhuaPanel.SetGameIntroduction(copy, prefs.PageTextOverrides.ContainsKey(workspace));
            var art = prefs.ArtworkFor(workspace);
            var header = art.Placement == "header" ? Image(art.ArtworkId, 960) : null;
            introduction.SetArtwork(header, art.ArtworkId);
            if (workspace is not ("chat" or "image"))
            {
                StudioIntro.InterfaceMotion = _reading.InterfaceMotion;
                StudioIntro.SimpleChatHome = !prefs.PageTextOverrides.ContainsKey(workspace);
                StudioIntro.Section = copy.Section;
                StudioIntro.Heading = copy.Heading;
                StudioIntro.Description = copy.Description;
                StudioIntro.SetArtwork(header, art.ArtworkId);
            }
            if (workspace == "video")
                VideoPanel.SetStudioArtwork(header, prefs.PageTextOverrides.ContainsKey(workspace));
        }
        // Mode selection calls ApplyArtwork again. Decode only the visible
        // workspace's header, especially when each page has a custom image.
        // ImageStudioOverlay is x:Load=false until the first visit. Selection can be
        // restored before its named children exist; PrepareImageWorkspace applies again
        // immediately after FindName.
        if (SelectedWorkspace == ImageDockButton && ImageStudioOverlay is not null) ApplyIntroduction(ImageIntroduction, "image");
        else if (SelectedWorkspace == VideoModeItem) ApplyIntroduction(VideoPanel.Introduction, "video");
        else if (SelectedWorkspace == HanhuaModeItem) ApplyIntroduction(HanhuaPanel.Introduction, "hanhua");
        else ApplyIntroduction(ChatIntroduction, "chat");
        ApplyWorkspaceIdleStatus(prefs);
        UpdateRailLandscape();
        RefreshModelSignal();
        _artworkImages = nextImages;
        UpdateChatLandingLayout();
    }

    private void ApplyWorkspaceIdleStatus(AppearancePreferences prefs)
    {
        var chatIdle = UiWorkspaceText.For(prefs, "chat").Idle;
        var previousStartupNotice = StartupModelPlan.ChatNoticeForTextServiceAvailability(false);
        if (_shared.Generations.Count == 0
            && (string.IsNullOrWhiteSpace(NoticeText.Text)
                || string.Equals(NoticeText.Text, previousStartupNotice, StringComparison.Ordinal)
                || string.Equals(NoticeText.Text, _displayedChatIdle, StringComparison.Ordinal)
                || string.Equals(NoticeText.Text, UiLanguage.Pick("等待开始", "Waiting to start"), StringComparison.Ordinal)))
        {
            NoticeText.Text = chatIdle;
            UpdateChatNoticeVisibility();
            NoticeText.Foreground = MutedText;
        }
        _displayedChatIdle = chatIdle;

        if (IsImageHome && _imageShowsIdle) ShowImageIdle();
        VideoPanel?.SetIdleStatusText(UiWorkspaceText.For(prefs, "video").Idle);
        HanhuaPanel?.SetIdleStatusText(UiWorkspaceText.For(prefs, "hanhua").Idle);
    }
}
