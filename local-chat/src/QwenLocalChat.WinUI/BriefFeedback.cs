using Microsoft.UI.Xaml.Controls;

namespace QwenLocalChat_WinUI;

/// <summary>Transient success copy only. A later warning or edit always wins.</summary>
internal sealed class BriefFeedback
{
    private long _revision;

    internal async void Update(TextBlock label, string? confirmation, string? warning)
    {
        var revision = ++_revision;
        label.Text = confirmation ?? warning ?? string.Empty;
        if (string.IsNullOrEmpty(confirmation)) return;
        await Task.Delay(TimeSpan.FromSeconds(2.5));
        if (revision == _revision && label.Text == confirmation)
            label.Text = warning ?? string.Empty;
    }
}
