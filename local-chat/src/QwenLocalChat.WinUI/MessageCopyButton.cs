using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using Windows.ApplicationModel.DataTransfer;

namespace QwenLocalChat_WinUI;

public sealed class MessageCopyButton : Button
{
    public static readonly DependencyProperty CopyTextProperty = DependencyProperty.Register(
        nameof(CopyText), typeof(string), typeof(MessageCopyButton),
        new PropertyMetadata(string.Empty, (sender, _) => ((MessageCopyButton)sender).Reset()));

    private string _label = UiLanguage.Pick("复制", "Copy");
    private string _automationLabel = UiLanguage.Pick("复制", "Copy");
    private int _revision;
    private static long _latestRequest;
    private bool _attached;

    public MessageCopyButton()
    {
        Style = (Style)Application.Current.Resources["QuietToolbarButtonStyle"];
        HorizontalAlignment = HorizontalAlignment.Left;
        UseSystemFocusVisuals = true;
        Reset();
    }

    protected override void OnApplyTemplate()
    {
        base.OnApplyTemplate();
        // XAML activation can fail in the native add_Click call during construction.
        // Wait until the peer is ready and subscribe only once across theme changes.
        if (_attached) return;
        Click += CopyClicked;
        Unloaded += (_, _) => Reset();
        _attached = true;
    }

    public string CopyText
    {
        get => (string)GetValue(CopyTextProperty);
        set => SetValue(CopyTextProperty, value);
    }

    public string Label
    {
        get => _label;
        set
        {
            if (string.Equals(_label, value, StringComparison.Ordinal)) return;
            _label = value;
            Reset();
        }
    }

    /// <summary>Lets an icon keep a short tooltip while exposing its target to assistive technology.</summary>
    public string AutomationLabel
    {
        get => _automationLabel;
        set
        {
            if (string.Equals(_automationLabel, value, StringComparison.Ordinal)) return;
            _automationLabel = value;
            Reset();
        }
    }

    public string CopiedLabel { get; set; } = UiLanguage.Pick("已复制", "Copied");
    /// <summary>Shows the compact icon affordance while keeping its label in the tooltip and UIA name.</summary>
    private bool _iconOnly;
    public bool IconOnly
    {
        get => _iconOnly;
        set
        {
            if (_iconOnly == value) return;
            _iconOnly = value;
            Reset();
        }
    }
    public bool AsPlainText { get; set; }
    /// <summary>Obtains a still-streaming message when the user actually clicks.</summary>
    public Func<string>? CopyTextProvider { get; set; }
    private string? _iconGlyph;
    public string? IconGlyph
    {
        get => _iconGlyph;
        set { _iconGlyph = value; Reset(); }
    }
    public string CopiedIconGlyph { get; set; } = "\uE73E";
    public string FailedIconGlyph { get; set; } = "\uE783";

    internal static Action<string> WriteText { get; set; } = text =>
    {
        var package = new DataPackage();
        package.SetText(text);
        Clipboard.SetContent(package);
        Clipboard.Flush();
    };

    private void Reset()
    {
        ++_revision;
        IsEnabled = CopyTextProvider is not null || !string.IsNullOrEmpty(CopyText);
        ShowStatus(Label);
    }

    private void ShowStatus(string label)
    {
        var glyph = label == CopiedLabel
            ? CopiedIconGlyph
            : label == Label ? IconGlyph : FailedIconGlyph;
        var content = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 5 };
        if (!string.IsNullOrEmpty(glyph))
            content.Children.Add(new FontIcon { Glyph = glyph, FontSize = 14, VerticalAlignment = VerticalAlignment.Center });
        if (!IconOnly)
        {
            var visibleLabel = UiLanguage.IsEnglish
                ? label switch { "Clipboard busy" => "Busy", "Copy failed" => "Failed", _ => label }
                : label;
            content.Children.Add(new TextBlock { Text = visibleLabel, VerticalAlignment = VerticalAlignment.Center });
        }
        Content = content;
        ToolTipService.SetToolTip(this, label);
        AutomationProperties.SetName(this, label == Label ? AutomationLabel : label);
    }

    private async void CopyClicked(object sender, RoutedEventArgs e)
    {
        var text = CopyTextProvider?.Invoke() ?? CopyText;
        if (string.IsNullOrEmpty(text)) return;
        var revision = ++_revision;
        var request = ++_latestRequest;
        string feedback;
        try
        {
            if (AsPlainText)
            {
                var readable = MarkdownPresentation.ToPlainText(text);
                if (readable.Length > 0) text = readable;
            }
            var copied = await ClipboardWritePolicy.TryWriteAsync(() =>
            {
                // A delayed clipboard retry must not overwrite a newer copy.
                if (request == _latestRequest) WriteText(text);
            });
            feedback = copied ? CopiedLabel : UiLanguage.Pick("剪贴板忙", "Clipboard busy");
        }
        catch (Exception)
        {
            feedback = UiLanguage.Pick("复制失败", "Copy failed");
        }
        if (revision != _revision || request != _latestRequest) return;
        ShowStatus(feedback);
        FrameworkElementAutomationPeer.FromElement(this)?.RaiseNotificationEvent(
            AutomationNotificationKind.ActionCompleted, AutomationNotificationProcessing.MostRecent, feedback, "Copy");
        await Task.Delay(TimeSpan.FromSeconds(2));
        if (revision == _revision) ShowStatus(Label);
    }
}
