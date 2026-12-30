using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Documents;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static IEnumerable<RichTextBlock> StudioRichBlocks(DependencyObject node)
    {
        if (node is RichTextBlock text && text.IsTextSelectionEnabled) yield return text;
        for (var i=0;i<VisualTreeHelper.GetChildrenCount(node);i++)
            foreach (var nested in StudioRichBlocks(VisualTreeHelper.GetChild(node,i))) yield return nested;
    }

    private void RevealStudioExcerpt(CreativePiece source)
    {
        if (source.Passage is not { } saved || source.FirstPassageRange() is not { } range ||
            range.Block<0 || range.Start<0 || range.End<=range.Start) return;
        var entry=ChatSourceEntry(saved);
        if (entry==null) return;
        var revision=_transcriptRevision;
        void Reveal(int remaining)
        {
            if (_disposed || _sessions.Active.Id!=saved.SessionId || revision!=_transcriptRevision ||
                SelectedWorkspace!=ChatModeItem) return;
            TranscriptList.UpdateLayout();
            if (TranscriptList.ContainerFromItem(entry) is FrameworkElement row &&
                StudioRichBlocks(row).Where(b=>b.DataContext==entry).ElementAtOrDefault(range.Block) is { } text &&
                text.ActualHeight>0)
            {
                var start=text.ContentStart.GetPositionAtOffset(range.Start-text.ContentStart.Offset,LogicalDirection.Forward);
                var end=text.ContentStart.GetPositionAtOffset(range.End-text.ContentStart.Offset,LogicalDirection.Backward);
                if (start!=null && end!=null)
                {
                    text.Select(start,end);
                    if (text.SelectedText==saved.Excerpt)
                    {
                        if (_transcriptViewport is { } viewport)
                        {
                            var rect=text.TransformToVisual(viewport).TransformBounds(start.GetCharacterRect(LogicalDirection.Forward));
                            if (rect.Top<0 || rect.Bottom>viewport.ViewportHeight)
                                viewport.ChangeView(null,Math.Clamp(viewport.VerticalOffset+rect.Top-viewport.ViewportHeight/3,
                                    0,viewport.ScrollableHeight),null,true);
                        }
                        return;
                    }
                    text.Select(start,start);
                }
            }
            if (remaining>0)
                DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low,()=>Reveal(remaining-1));
            else ShowBriefNotice(ArtText("已回到消息，原选段为 ","Opened the message. Saved excerpt  ")+StudioExcerpt(saved.Excerpt));
        }
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low,()=>Reveal(2));
    }
}
