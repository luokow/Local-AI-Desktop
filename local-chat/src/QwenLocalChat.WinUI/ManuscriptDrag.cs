using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Windows.Foundation;

namespace QwenLocalChat_WinUI;

// Keep touch, keyboard, double tap and the context menu on the native list.
// The mouse drop inside a modal dialog must not depend on a shell drag completing.
internal sealed class ManuscriptDrag
{
    internal sealed class Row(ManuscriptDrag drag) : ListViewItem
    {
        protected override void OnPointerPressed(PointerRoutedEventArgs e)
        {
            if (e.Pointer.PointerDeviceType == Microsoft.UI.Input.PointerDeviceType.Mouse
                && e.GetCurrentPoint(this).Properties.IsLeftButtonPressed && drag.Begin(this,e))
                e.Handled=true;
            else base.OnPointerPressed(e);
        }
    }

    private readonly ListView list;
    private readonly TranslateTransform position=new();
    private readonly DispatcherTimer edge=new() { Interval=TimeSpan.FromMilliseconds(190) };
    private readonly Border cue=new()
    {
        Height=2, HorizontalAlignment=HorizontalAlignment.Stretch, VerticalAlignment=VerticalAlignment.Top,
        Margin=new Thickness(8,0,8,0), IsHitTestVisible=false, Visibility=Visibility.Collapsed,
        Background=(Brush)Application.Current.Resources["AccentFillColorDefaultBrush"]
    };
    private Row? source;
    private Pointer? pointer;
    private Point origin, current;
    private bool dragging;
    internal Grid Host { get; }
    internal event Action<int,int>? Dropped;

    internal ManuscriptDrag(ListView cards)
    {
        list=cards;
        cue.RenderTransform=position;
        Host=new Grid { Children={list,cue} };
        list.AddHandler(UIElement.PointerMovedEvent,new PointerEventHandler(Move),true);
        list.AddHandler(UIElement.PointerReleasedEvent,new PointerEventHandler(Release),true);
        list.PointerCaptureLost+=Cancel;
        list.PointerCanceled+=Cancel;
        list.Unloaded+=(_,_)=>Reset();
        list.PreviewKeyDown+=(_,e)=>
        {
            if (pointer==null || e.Key!=Windows.System.VirtualKey.Escape) return;
            Reset();
            e.Handled=true;
        };
        edge.Tick+=(_,_)=>Target(scroll:true);
    }

    private bool Begin(Row row,PointerRoutedEventArgs e)
    {
        if (pointer!=null || !list.CapturePointer(e.Pointer)) return false;
        source=row;
        pointer=e.Pointer;
        current=origin=e.GetCurrentPoint(list).Position;
        row.Focus(FocusState.Pointer);
        return true;
    }

    private void Move(object sender,PointerRoutedEventArgs e)
    {
        if (pointer?.PointerId!=e.Pointer.PointerId) return;
        e.Handled=true;
        var point=e.GetCurrentPoint(list);
        if (!point.Properties.IsLeftButtonPressed) { Reset(); return; }
        current=point.Position;
        if (!dragging && Math.Abs(current.Y-origin.Y)<6) return;
        dragging=true;
        Target();
    }

    private int Target(bool scroll=false)
    {
        cue.Visibility=Visibility.Collapsed;
        if (source==null || current.X<0 || current.X>list.ActualWidth ||
            current.Y<0 || current.Y>list.ActualHeight) { edge.Stop(); return -1; }
        var from=list.Items.IndexOf(source);
        if (from<0) return -1;
        for (int i=0;i<list.Items.Count;i++)
        {
            if (list.Items[i] is not Row { IsLoaded:true } row) continue;
            var y=row.TransformToVisual(list).TransformPoint(new Point()).Y;
            if (current.Y<y || current.Y>y+row.ActualHeight) continue;
            var next=current.Y<12 ? i-1 : current.Y>list.ActualHeight-12 ? i+1 : -1;
            if (next>=0 && next<list.Items.Count)
            {
                if (!edge.IsEnabled) edge.Start();
                if (scroll) list.ScrollIntoView(list.Items[next]);
            }
            else edge.Stop();
            var after=current.Y>=y+row.ActualHeight/2;
            var gap=after ? i+1 : i;
            var to=gap>from ? gap-1 : gap;
            if (to!=from)
            {
                position.Y=Math.Clamp(y+(after ? row.ActualHeight : 0)-1,0,Math.Max(0,list.ActualHeight-2));
                cue.Visibility=Visibility.Visible;
            }
            return to;
        }
        edge.Stop();
        return -1;
    }

    private void Release(object sender,PointerRoutedEventArgs e)
    {
        if (pointer?.PointerId!=e.Pointer.PointerId || source==null) return;
        e.Handled=true;
        current=e.GetCurrentPoint(list).Position;
        var from=list.Items.IndexOf(source);
        var to=Target();
        var moving=dragging;
        var local=e.GetCurrentPoint(source).Position;
        var click=local.X>=0 && local.X<=source.ActualWidth && local.Y>=0 && local.Y<=source.ActualHeight;
        Reset();
        if (from<0) return;
        if (moving && to>=0 && to!=from) Dropped?.Invoke(from,to);
        else if (!moving && click) list.SelectedIndex=from;
    }

    private void Cancel(object sender,PointerRoutedEventArgs e)
    {
        if (pointer?.PointerId==e.Pointer.PointerId) Reset();
    }

    private void Reset()
    {
        var held=pointer;
        pointer=null;
        source=null;
        dragging=false;
        edge.Stop();
        cue.Visibility=Visibility.Collapsed;
        if (held!=null) list.ReleasePointerCapture(held);
    }
}
