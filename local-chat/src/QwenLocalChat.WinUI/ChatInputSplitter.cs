using Microsoft.UI.Input;
using Microsoft.UI.Xaml.Controls;

namespace QwenLocalChat_WinUI;

public sealed class ChatInputSplitter : Grid
{
    public ChatInputSplitter() => ProtectedCursor = InputSystemCursor.Create(InputSystemCursorShape.SizeNorthSouth);
}
