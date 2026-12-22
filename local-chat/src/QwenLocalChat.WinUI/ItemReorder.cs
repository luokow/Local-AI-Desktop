using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Windows.ApplicationModel.DataTransfer;

namespace QwenLocalChat_WinUI;

// Keep the actual item key inside this window. The Windows drag package carries
// only an opaque format marker, never a title, chat identifier or document.
internal static class ItemReorder
{
    private const string Format = "LocalAI.ItemReorder";
    private static (Button Owner, string Group, string Id)? _drag;

    public static void Attach(Button button, string group, string id, bool horizontal, Action<string, string> move)
    {
        button.CanDrag = true;
        button.AllowDrop = true;
        // Button handles the initial press itself. Listen even when handled so
        // a mouse drag can enter the same WinUI drop path as a native drag.
        Windows.Foundation.Point? pressedAt = null;
        void ResetPress(object sender, PointerRoutedEventArgs e)
        {
            if (e.Pointer.PointerDeviceType == Microsoft.UI.Input.PointerDeviceType.Mouse)
                pressedAt = null;
        }
        button.AddHandler(UIElement.PointerPressedEvent, new PointerEventHandler((_, e) =>
        {
            if (e.Pointer.PointerDeviceType != Microsoft.UI.Input.PointerDeviceType.Mouse) return;
            var point = e.GetCurrentPoint(button);
            pressedAt = point.Properties.IsLeftButtonPressed ? point.Position : null;
        }), true);
        button.AddHandler(UIElement.PointerReleasedEvent, new PointerEventHandler(ResetPress), true);
        button.AddHandler(UIElement.PointerCanceledEvent, new PointerEventHandler(ResetPress), true);
        button.AddHandler(UIElement.PointerCaptureLostEvent, new PointerEventHandler(ResetPress), true);
        button.AddHandler(UIElement.PointerMovedEvent, new PointerEventHandler(async (_, e) =>
        {
            if (pressedAt is not { } origin || e.Pointer.PointerDeviceType != Microsoft.UI.Input.PointerDeviceType.Mouse) return;
            var point = e.GetCurrentPoint(button);
            if (!point.Properties.IsLeftButtonPressed)
            {
                pressedAt = null;
                return;
            }
            const double threshold = 6;
            if (Math.Abs(point.Position.X - origin.X) < threshold && Math.Abs(point.Position.Y - origin.Y) < threshold) return;
            pressedAt = null;
            if (_drag is not null || !button.IsLoaded) return;
            try { await button.StartDragAsync(e.GetCurrentPoint(null)); }
            catch (Exception error) when (error is OperationCanceledException or InvalidOperationException
                or System.Runtime.InteropServices.COMException)
            {
                // Window or pointer capture may be gone by the time WinUI starts.
                if (_drag?.Owner == button) _drag = null;
            }
        }), true);
        button.DragStarting += (_, args) =>
        {
            pressedAt = null;
            args.Data.SetData(Format, "move");
            args.Data.RequestedOperation = DataPackageOperation.Move;
            _drag = (button, group, id);
        };
        button.DropCompleted += (_, _) =>
        {
            if (_drag?.Owner == button) _drag = null;
        };

        string? Source(DragEventArgs args) =>
            _drag is { } drag && drag.Owner.IsLoaded && drag.Owner.XamlRoot == button.XamlRoot
                && drag.Group == group && drag.Id != id && args.DataView.Contains(Format) ? drag.Id : null;
        button.DragOver += (_, args) =>
        {
            if (Source(args) is null) return;
            args.AcceptedOperation = DataPackageOperation.Move;
            args.DragUIOverride.Caption = horizontal
                ? UiLanguage.Pick("移到这张卡片的位置", "Move to this card’s position")
                : UiLanguage.Pick("移到这一行", "Move to this row");
            args.DragUIOverride.IsCaptionVisible = true;
            args.Handled = true;
        };
        button.Drop += (_, args) =>
        {
            if (Source(args) is not { } source) return;
            args.AcceptedOperation = DataPackageOperation.Move;
            args.Handled = true;
            _drag = null;
            // Rebuilding the button collection inside a routed drop removes the target.
            button.DispatcherQueue.TryEnqueue(() => { if (button.IsLoaded) move(source, id); });
        };
    }
}
