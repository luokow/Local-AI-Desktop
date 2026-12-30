using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using Windows.Foundation;

namespace QwenLocalChat_WinUI;

internal static class ComposerTextBoxLayout
{
    public static bool CanRecall(TextBox input, bool returningFromPreview = false)
    {
        // A recalled entry can itself wrap. At its very end, Down returns to the draft.
        if (returningFromPreview && input.SelectionLength == 0 && input.SelectionStart == input.Text.Length)
            return true;
        // Soft wrapping has no newline in Text. Let the TextBox handle normal
        // selection and vertical navigation on every visually multiline draft.
        var text = input.Text;
        if (input.SelectionLength > 0 || text.Contains('\r') || text.Contains('\n')) return false;
        if (text.Length == 0) return true;
        if (input.SelectionStart != text.Length || input.ActualWidth <= 0) return false;
        var first = input.GetRectFromCharacterIndex(0, false);
        var last = input.GetRectFromCharacterIndex(text.Length - 1, true);
        return first.Height > 0 && last.Height > 0 && Math.Abs(first.Y - last.Y) < 1;
    }

    public static void Apply(TextBox input, double viewportHeight, bool auxiliarySectionExpanded = false)
    {
        var availableTextWidth = input.ActualWidth - input.Padding.Left - input.Padding.Right;
        var minimumHeight = double.IsFinite(input.MinHeight) && input.MinHeight > 0
            ? input.MinHeight
            : ComposerHeightPolicy.MinimumHeight;
        var desiredHeight = minimumHeight;
        if (double.IsFinite(availableTextWidth) && availableTextWidth > 0)
        {
            var probe = new TextBlock
            {
                Text = string.IsNullOrEmpty(input.Text) ? " " : input.Text,
                FontFamily = input.FontFamily,
                FontSize = input.FontSize,
                FontStyle = input.FontStyle,
                FontWeight = input.FontWeight,
                CharacterSpacing = input.CharacterSpacing,
                TextWrapping = TextWrapping.Wrap,
            };
            probe.Measure(new Size(availableTextWidth, double.PositiveInfinity));
            desiredHeight = Math.Ceiling(
                probe.DesiredSize.Height + input.Padding.Top + input.Padding.Bottom + 8);
        }

        var resolved = ComposerHeightPolicy.Resolve(
            viewportHeight,
            desiredHeight,
            auxiliarySectionExpanded,
            minimumHeight);
        input.Height = resolved.AppliedHeight;
        ScrollViewer.SetVerticalScrollBarVisibility(
            input,
            resolved.UsesInternalScroll ? ScrollBarVisibility.Auto : ScrollBarVisibility.Hidden);
    }
}
