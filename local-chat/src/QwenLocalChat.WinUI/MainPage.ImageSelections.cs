using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.UI.Xaml.Shapes;
using QwenLocalChat.Core;
using System.Security.Cryptography;
using Windows.Foundation;
using Windows.Graphics.Imaging;
using Windows.Storage.Streams;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // A bounded, SHA-checked preview raster used only for the explicit marker
    // action. It never becomes an image reference or is persisted.
    private static async Task<ImageSelectionAssist?> LoadPixelAssistAsync(string path, string expected)
    {
        using var file = File.OpenRead(path);
        if (!ImageSessionStore.Matches(path,expected)) throw new InvalidDataException(ArtText("原图已变化，请重新选择。","Original changed. Select it again."));
        using var input = file.AsRandomAccessStream();
        var decoder=await BitmapDecoder.CreateAsync(input);
        var scale=Math.Min(1,Math.Min(512d/decoder.PixelWidth,512d/decoder.PixelHeight));
        var transform=new BitmapTransform { ScaledWidth=(uint)Math.Max(1,Math.Round(decoder.PixelWidth*scale)), ScaledHeight=(uint)Math.Max(1,Math.Round(decoder.PixelHeight*scale)) };
        var pixels = await decoder.GetPixelDataAsync(BitmapPixelFormat.Bgra8,BitmapAlphaMode.Ignore,transform,
            ExifOrientationMode.IgnoreExifOrientation,ColorManagementMode.DoNotColorManage);
        return new((int)transform.ScaledWidth,(int)transform.ScaledHeight,pixels.DetachPixelData());
    }
    private sealed record ArtSelection(StackPanel View, List<ImagePoint[]> Areas, List<ImagePoint[]> Excluded,
        List<ImageMaskStroke> Strokes, Action<ImagePoint[],bool> Accept, Action<ContentDialog> BindCrop)
    {
        internal ImageArea Snapshot(bool protect = false, double? feather = null) =>
            new(Areas.ToArray(),protect,Excluded.Count == 0 ? null : Excluded.ToArray(),feather,Strokes.ToArray());

        internal ImageBox? Box => Areas.LastOrDefault() is { } poly ? new(
            poly.Min(p => p.X), poly.Min(p => p.Y), poly.Max(p => p.X), poly.Max(p => p.Y)) : null;
    }

    // The canvas and the image are scaled as one surface. Normalized positions
    // never include letterboxing, even after resizing or reopening a dialog.
    private static ArtSelection SelectionView(BitmapImage picture, bool local, ImagePoint[][]? saved = null,
        ImagePoint[][]? excludedSaved = null, ImageMaskStroke[]? savedStrokes = null, ImageSelectionAssist? markerAssist = null,
        bool localRaster = false, bool markSubject = false)
    {
        var w = 440d;
        var h = w * picture.PixelHeight / Math.Max(1,picture.PixelWidth);
        var areas = saved?.ToList() ?? new List<ImagePoint[]>();
        var excluded = excludedSaved?.ToList() ?? new List<ImagePoint[]>();
        var strokes = savedStrokes?.ToList() ?? areas.Select(p => new ImageMaskStroke(p,false))
            .Concat(excluded.Select(p => new ImageMaskStroke(p,true))).ToList();
        var layer = Identify(new Canvas { Width = w, Height = h, Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent),
            ManipulationMode = Microsoft.UI.Xaml.Input.ManipulationModes.None }, "ArtSelectionCanvas");
        AutomationProperties.SetName(layer, local ? ArtText("拖动圈选，可添加多处", "Draw one or more regions") :
            ArtText("拖动框选素材", "Drag to crop"));
        var surface = new Grid { Width = w, Height = h, Children = { new Image { Source = picture, Stretch = Stretch.Fill }, layer } };
        var zoom = new ScaleTransform { ScaleX = 1, ScaleY = 1 };
        var pan = new TranslateTransform();
        surface.RenderTransform = new TransformGroup { Children = { zoom,pan } };
        surface.RenderTransformOrigin = new Point(.5,.5);
        var view = new Viewbox { Child = surface, Stretch = Stretch.Uniform, MaxHeight = local ? 332 : 236 };
        // Transform rendering is clipped to the artwork viewport, never over
        // the dialog controls below it on a narrow window.
        var viewportHeight = local ? 332d : 236d;
        var viewport = new Grid { Height = viewportHeight, MaxWidth = w, Clip = new RectangleGeometry { Rect = new Rect(0,0,w,viewportHeight) }, Children = { view } };
        viewport.SizeChanged += (_,_) => viewport.Clip = new RectangleGeometry { Rect = new Rect(0,0,viewport.ActualWidth,viewport.ActualHeight) };
        var hint = ArtNote("", "ArtSelectionSummary");
        var coordinates = ImageField("ArtSelectionCoordinates", ArtText("像素坐标", "Pixel coordinates"));
        coordinates.PlaceholderText = ArtText("左,上,宽,高  或  点选 x,y  或  多边形 x,y x,y x,y …", "left,top,width,height or x,y x,y x,y …");
        var undo = ArtCommand("ArtSelectionUndo", ArtText("撤回一处", "Undo"));
        var clear = ArtCommand("ArtSelectionReset", ArtText("清除选区", "Clear"));
        var add = ArtCommand("ArtSelectionAdd", ArtText("应用坐标", "Apply coordinates"));
        var accent = (Brush)Application.Current.Resources["AccentBrush"];
        var erase = ChatCheck("ArtSelectionSubtract",ArtText("橡皮 · 扣除", "Eraser · subtract"),false);
        var stroke = new SolidColorBrush(Microsoft.UI.Colors.White);
        void Draw(ImagePoint[] points, bool subtract = false)
        {
            // Each WinUI shape owns its dependency objects, including its points.
            PointCollection Contour()
            {
                var contour = new PointCollection();
                foreach (var p in points) contour.Add(new Point(p.X*w,p.Y*h));
                return contour;
            }
            layer.Children.Add(new Polygon { Points = Contour(), Fill = subtract ? stroke : accent, Opacity = subtract ? .23 : .32, IsHitTestVisible = false });
            layer.Children.Add(new Polygon { Points = Contour(), Stroke = subtract ? new SolidColorBrush(Microsoft.UI.Colors.OrangeRed) : stroke, StrokeThickness = 2, IsHitTestVisible = false });
            layer.Children.Add(new Polygon { Points = Contour(), Stroke = accent, StrokeThickness = 1, IsHitTestVisible = false });
        }
        var emptyCropHint = markSubject
            ? ArtText("拖动框选人物。留空保存会移除位置标记。","Drag to mark the person. Saving an empty selection removes the mark.")
            : ArtText("拖动框选素材，留空使用整张。","Drag to crop or leave empty to use the whole picture.");
        ContentDialog? cropDialog = null;
        string? cropError = null;
        void Show(ImagePoint[]? pending = null)
        {
            layer.Children.Clear();
            foreach (var action in strokes) Draw(action.Polygon,action.Subtract);
            if (pending != null) Draw(pending,erase.IsChecked == true);
            undo.IsEnabled = strokes.Count != 0;
            clear.IsEnabled = strokes.Count != 0 || cropError != null;
            if (cropDialog != null) cropDialog.IsPrimaryButtonEnabled = cropError == null;
            hint.Text = cropError ?? (areas.Count == 0 ? local ? ArtText("在图上圈出一处或多处", "Draw one or more closed outlines")
                : emptyCropHint
                : ArtText($"选入 {areas.Count} 处，扣除 {excluded.Count} 处", $"{areas.Count} selected, {excluded.Count} subtracted")) + $"   ·   {picture.PixelWidth} × {picture.PixelHeight}";
        }
        void Reject(string reason)
        {
            // A missing crop normally means "use the entire image". A rejected
            // crop must not silently fall back to that or to the previous box.
            if (!local) cropError = reason + " " + emptyCropHint;
            Show();
            if (local) hint.Text = reason;
        }
        static ImagePoint[] Rectangle(ImagePoint p, ImagePoint q) => [p,new(q.X,p.Y),q,new(p.X,q.Y)];
        void Accept(ImagePoint[] polygon, bool subtract) => AddStroke(new(polygon,subtract));
        void AddStroke(ImageMaskStroke action)
        {
            var (polygon,subtract) = action;
            var target = subtract ? excluded : areas;
            if (polygon.Length < 3 || polygon.Length > 4096 || target.Count >= 128 ||
                polygon.Any(p => !(p.X >= 0 && p.X <= 1 && p.Y >= 0 && p.Y <= 1)) ||
                polygon.Max(p=>p.X) <= polygon.Min(p=>p.X) || polygon.Max(p=>p.Y) <= polygon.Min(p=>p.Y))
            {
                Reject(ArtText("请在图内重新圈选。", "Choose an area within the image."));
                return;
            }
            if (!local) { cropError = null; areas.Clear(); strokes.Clear(); }
            target.Add(polygon);
            strokes.Add(action);
            Show();
        }
        List<ImagePoint>? path = null;
        var brush = ChatCheck("ArtSelectionBrush",ArtText("手绘画笔", "Freehand brush"),false);
        var marker = ChatCheck("ArtSelectionMarker",ArtText("点选人物/衣服 · 同色连通辅助", "Person/outfit · connected-color helper"),false);
        var zoomText = ArtNote(ArtText("滚轮缩放，右键拖动平移", "Zoom with the wheel, pan with right-drag"),"ArtSelectionZoomHint");
        var thickness = Identify(new Slider { Header = ArtText("笔刷直径（像素）","Brush diameter in pixels"), Minimum = 2,
            Maximum = 96, Value = 28, StepFrequency = 2, Visibility = Visibility.Collapsed },"ArtBrushSize");
        brush.Checked += (_,_) => { marker.IsChecked = false; thickness.Visibility = Visibility.Visible; };
        brush.Unchecked += (_,_) => thickness.Visibility = Visibility.Collapsed;
        marker.Checked += (_,_) => brush.IsChecked = false;
        erase.Checked += (_,_) => { if (marker.IsChecked != true) brush.IsChecked = true; };
        void Mark(ImagePoint point)
        {
            if (markerAssist?.ConnectedStroke(point,erase.IsChecked == true) is { } action) AddStroke(action);
            else hint.Text = ArtText("无法准确圈选这片颜色，请换个点或用画笔手动圈选。","Cannot outline this color accurately. Try another point or use the brush.");
        }
        Point? panning = null;
        void Pan(double x,double y)
        {
            double dx = w*(zoom.ScaleX-1)/2, dy = h*(zoom.ScaleY-1)/2;
            pan.X = Math.Clamp(x,-dx,dx);
            pan.Y = Math.Clamp(y,-dy,dy);
        }
        void SetZoom(double next,Point anchor)
        {
            next = Math.Clamp(next,1,6);
            double delta = next-zoom.ScaleX;
            zoom.ScaleX = zoom.ScaleY = next;
            Pan(pan.X - (anchor.X-w/2)*delta,pan.Y - (anchor.Y-h/2)*delta);
            zoomText.Text = ArtText($"{next:P0} · 滚轮缩放，右键平移", $"{next:P0} · wheel to zoom, right-drag to pan");
        }
        var resetZoom = ArtCommand("ArtResetZoom",ArtText("适合窗口","Fit"),()=>SetZoom(1,new Point(w/2,h/2)));
        ImagePoint[] BrushPath(IReadOnlyList<ImagePoint> points)
        {
            double radius = thickness.Value/2, px = picture.PixelWidth, py = picture.PixelHeight;
            if (points.Count == 1)
                return Enumerable.Range(0,24).Select(i => new ImagePoint(
                    Math.Clamp(points[0].X+radius*Math.Cos(Math.PI*i/12)/px,0,1),
                    Math.Clamp(points[0].Y+radius*Math.Sin(Math.PI*i/12)/py,0,1))).ToArray();
            var left = new List<ImagePoint>(); var right = new List<ImagePoint>();
            for (var i=0;i<points.Count;i++)
            {
                var a = points[Math.Max(0,i-1)]; var b = points[Math.Min(points.Count-1,i+1)];
                var dx=(b.X-a.X)*px; var dy=(b.Y-a.Y)*py; var length=Math.Max(.00001,Math.Sqrt(dx*dx+dy*dy));
                var x=dy/length*radius/px; var y=-dx/length*radius/py;
                left.Add(new(Math.Clamp(points[i].X+x,0,1),Math.Clamp(points[i].Y+y,0,1)));
                right.Add(new(Math.Clamp(points[i].X-x,0,1),Math.Clamp(points[i].Y-y,0,1)));
            }
            left.AddRange(right.AsEnumerable().Reverse()); return left.ToArray();
        }
        ImagePoint Unit(Point p) => new(Math.Clamp(p.X/w,0,1),Math.Clamp(p.Y/h,0,1));
        layer.PointerPressed += (_,e) =>
        {
            var current = e.GetCurrentPoint(layer);
            if (current.Properties.IsRightButtonPressed && layer.CapturePointer(e.Pointer)) { panning = e.GetCurrentPoint(null).Position; e.Handled = true; return; }
            if (path != null || !current.Properties.IsLeftButtonPressed || !layer.CapturePointer(e.Pointer)) return;
            var point = Unit(current.Position);
            if (local && marker.IsChecked == true) { layer.ReleasePointerCapture(e.Pointer); Mark(point); e.Handled = true; return; }
            path = [point];
            e.Handled = true;
        };
        layer.PointerMoved += (_,e) =>
        {
            var current = e.GetCurrentPoint(layer);
            if (panning is { } before && current.Properties.IsRightButtonPressed)
            {
                var screen = e.GetCurrentPoint(null).Position;
                double factor = Math.Max(.01,Math.Min(view.ActualWidth/w,view.ActualHeight/h));
                Pan(pan.X+(screen.X-before.X)/factor,pan.Y+(screen.Y-before.Y)/factor);
                panning = screen;
                e.Handled = true;
                return;
            }
            if (path == null) return;
            var point = Unit(current.Position);
            if (local && brush.IsChecked == true)
            {
                if (path.Count < 2047 && Math.Abs(point.X-path[^1].X)*w + Math.Abs(point.Y-path[^1].Y)*h >= 1) path.Add(point);
                Show(BrushPath(path));
                e.Handled = true;
                return;
            }
            if (local && path.Count < 4095 && (Math.Abs(point.X-path[^1].X)*w + Math.Abs(point.Y-path[^1].Y)*h >= 1))
                path.Add(point);
            Show(local && path.Count > 2 ? path.ToArray() : Rectangle(path[0],point));
            e.Handled = true;
        };
        layer.PointerReleased += (_,e) =>
        {
            if (panning != null) { panning=null; layer.ReleasePointerCapture(e.Pointer); e.Handled=true; return; }
            if (path == null) return;
            var point = Unit(e.GetCurrentPoint(layer).Position);
            if (local && brush.IsChecked == true) { if (point != path[^1]) path.Add(point); Accept(BrushPath(path),erase.IsChecked == true); path=null; layer.ReleasePointerCapture(e.Pointer); e.Handled=true; return; }
            var result = local && path.Count > 2 ? path.Append(point).ToArray() : Rectangle(path[0],point);
            path = null;
            layer.ReleasePointerCapture(e.Pointer);
            Accept(result,local && erase.IsChecked == true);
            e.Handled = true;
        };
        layer.PointerCaptureLost += (_,_) => { path = null; panning = null; Show(); };
        layer.PointerWheelChanged += (_,e) =>
        {
            var pointer = e.GetCurrentPoint(layer);
            SetZoom(zoom.ScaleX*Math.Pow(1.2,pointer.Properties.MouseWheelDelta/120d),pointer.Position);
            e.Handled = true;
        };
        void RebuildLegacyLists()
        {
            cropError = null;
            areas.Clear(); excluded.Clear();
            foreach (var action in strokes) (action.Subtract ? excluded : areas).Add(action.Polygon);
        }
        undo.Click += (_,_) => { if (strokes.Count != 0) { strokes.RemoveAt(strokes.Count-1); RebuildLegacyLists(); } Show(); };
        clear.Click += (_,_) =>
        {
            if (cropError != null) coordinates.Text = "";
            strokes.Clear();
            RebuildLegacyLists();
            Show();
        };
        add.Click += (_,_) =>
        {
            try
            {
                var values = coordinates.Text.Split(new[] { ',', '，',' ', '\r','\n' },StringSplitOptions.RemoveEmptyEntries)
                    .Select(int.Parse).ToArray();
                ImagePoint From(int x, int y) => new(x / (double)Math.Max(1,picture.PixelWidth - 1),y / (double)Math.Max(1,picture.PixelHeight - 1));
                if (values.Length == 2 && local && values[0] >= 0 && values[0] < picture.PixelWidth &&
                    values[1] >= 0 && values[1] < picture.PixelHeight && (marker.IsChecked == true || brush.IsChecked == true))
                {
                    var center = new ImagePoint((values[0]+.5)/picture.PixelWidth,(values[1]+.5)/picture.PixelHeight);
                    if (marker.IsChecked == true) Mark(center);
                    else Accept(BrushPath([localRaster ? center : From(values[0],values[1])]),erase.IsChecked == true);
                }
                else if (values.Length == 4 && values[2] > 1 && values[3] > 1)
                {
                    // WIC crop and saved repair polygons use inclusive pixel indices.
                    // Local compositing tests pixel centres against the outer edges.
                    ImagePoint Edge(int x, int y) => new(x/(double)picture.PixelWidth,y/(double)picture.PixelHeight);
                    int right = checked(values[0]+values[2]), bottom = checked(values[1]+values[3]);
                    if (values[0] < 0 || values[1] < 0 || right > picture.PixelWidth || bottom > picture.PixelHeight)
                    {
                        Reject(ArtText("请在图内重新圈选。", "Choose an area within the image."));
                        return;
                    }
                    var box = localRaster ? Rectangle(Edge(values[0],values[1]),Edge(right,bottom))
                        : Rectangle(From(values[0],values[1]),From(right-1,bottom-1));
                    Accept(box,local && erase.IsChecked == true);
                }
                else if (local && values.Length >= 6 && values.Length % 2 == 0)
                    Accept(values.Chunk(2).Select(p => From(p[0],p[1])).ToArray(),erase.IsChecked == true);
                else throw new FormatException();
                coordinates.Text = "";
            }
            catch (Exception error) when (error is FormatException or OverflowException)
            { Reject(ArtText("请输入左、上、宽、高四个整数。", "Use integer left, top, width and height.")); }
        };
        if (!local) coordinates.PlaceholderText = ArtText("左,上,宽,高", "left,top,width,height");
        var exact = Identify(new Expander { Header = ArtText("精确选区", "Precise selection"), HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Stretch, Content = new StackPanel { Spacing = 6, Children = { coordinates,add } } }, "ArtPrecision");
        Show();
        var controls = new StackPanel { Spacing = 6, Children = { viewport } };
        if (local)
        {
            controls.Children.Add(ArtPair(zoomText,resetZoom));
            controls.Children.Add(hint);
            controls.Children.Add(ArtPair(brush,erase));
            controls.Children.Add(thickness);
            controls.Children.Add(marker);
        }
        else controls.Children.Add(hint);
        controls.Children.Add(ArtPair(undo,clear));
        controls.Children.Add(exact);
        return new(controls,areas,excluded,strokes,Accept,dialog => cropDialog = dialog);
    }

    private static string RepairOriginalChanged => ArtText("原图已变化或无法读取，请恢复原图或重新选择。",
        "The original changed or cannot be read. Restore it or select it again.");

    // Deleting a history row keeps its PNG. Check the bytes and pixel grid on
    // the same handle, independently of the draft's requested output size.
    private async Task<ImageSession> RepairSourceAsync(ImageBase canvas)
    {
        var path = _imageStore!.Output(canvas.Id);
        try
        {
            using var file = File.OpenRead(path);
            var digest = Convert.ToHexStringLower(await SHA256.HashDataAsync(file));
            if (!string.Equals(digest,canvas.Sha256,StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException(RepairOriginalChanged);
            file.Position = 0;
            using var input = file.AsRandomAccessStream();
            var decoder = await BitmapDecoder.CreateAsync(BitmapDecoder.PngDecoderId,input);
            var size = new ImageGenerationSettings(checked((int)decoder.PixelWidth),checked((int)decoder.PixelHeight));
            if (_images!.Sessions.FirstOrDefault(s => s.Id == canvas.Id) is { } source)
            {
                if (source.Settings.Width != size.Width || source.Settings.Height != size.Height ||
                    source.PictureHash is { } hash && !string.Equals(hash,digest,StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException(RepairOriginalChanged);
                return source;
            }

            // File-only input to the existing fit dialog. Never put this view
            // into history or borrow the current editor's identity as its ID.
            return new ImageSession
            {
                Id = canvas.Id, Settings = size, State = ImageState.Completed,
                Prompt = ArtText("保留的原画","Retained original"),
                Local = new(ImageOrigin.Selected,digest,file.Length,0)
            };
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            throw new InvalidDataException(RepairOriginalChanged,error);
        }
    }

    private async Task RepairAreaAsync(ImageSession task, bool create)
    {
        var origin = create ? new ImageBase(task.Id,task.PictureHash!) : task.DraftPlan.Canvas!;
        var plan = create ? task.Plan : task.DraftPlan;
        var previous = create ? null : plan.Area;
        var geometry = previous;
        var source = create ? task : await RepairSourceAsync(origin);
        if (!OwnsImage(task) || !create && task.DraftPlan != plan) return;
        if (!create && !(task.ApiScopeId != null ? source.Settings.IsApiValid : source.Settings.IsValid))
        {
            if (source.Local == null) throw new InvalidDataException(RepairOriginalChanged);
            if (await FitForRepairAsync(source,task) is not { } fitted || !OwnsImage(fitted)) return;
            task = fitted;
            origin = task.DraftPlan.Canvas!;
            plan = plan with { Canvas = origin };
            geometry = null;
        }
        var path = _imageStore!.Output(origin.Id);
        var image = await ReadArtAsync(path, origin.Sha256, 0);
        if (!OwnsImage(task)) return;
        var pixels = await LoadPixelAssistAsync(path,origin.Sha256);
        if (!OwnsImage(task)) return;
        var selection = SelectionView(image,true,geometry?.Polygons,geometry?.ExcludedPolygons,geometry?.Strokes,pixels);
        var markedPeople = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
        var subjects = _images!.Sessions.FirstOrDefault(s => s.Id == origin.Id)?.Subjects ?? [];
        foreach (var person in plan.Materials.Where(m => m.Kind == MaterialKind.Person && subjects.ContainsKey(m.Id)))
        {
            var box = subjects[person.Id];
            var command=ArtCommand("RepairMarked"+person.Id,ArtText("选 " + person.Name,"Select " + person.Name),()=>
            {
                // A reviewed person mark is a precise, immediately visible starting range;
                // user may still add/subtract with the brush before submitting.
                selection.Accept([new(box.Left,box.Top),new(box.Right,box.Top),new(box.Right,box.Bottom),new(box.Left,box.Bottom)],false);
            });
            markedPeople.Children.Add(command);
        }
        var marked = Identify(new Expander { Header = ArtText("已标人物范围", "Reviewed person ranges"), Content = markedPeople,
            Visibility = markedPeople.Children.Count == 0 ? Visibility.Collapsed : Visibility.Visible },"RepairMarkedPeople");
        // A one-off outfit may have no library entry. Offer the displaced
        // outfit for this wearer without reselecting it or changing later shots.
        IEnumerable<ImageMaterial> priorOutfits = create ? [] :
            (task.PreviousMaterials?.Materials ?? []).Concat(plan.Following ?? []).Where(old =>
                old.Kind == MaterialKind.Outfit && old.PersonId != null &&
                plan.Materials.Any(m => m.Kind == MaterialKind.Outfit && m.PersonId == old.PersonId));
        var availableMaterials = plan.Materials.Concat(_images!.Library).Concat(priorOutfits).DistinctBy(m => m.Id).ToArray();
        string Caption(ImageMaterial m)
        {
            var owner = availableMaterials.FirstOrDefault(p => p.Kind == MaterialKind.Person && p.Id == m.PersonId);
            return (owner == null ? "" : UniqueMaterialName(owner,availableMaterials)+" · ") +
                MaterialLabel(m.Kind)+" · "+UniqueMaterialName(m,availableMaterials);
        }
        var candidates = availableMaterials.Select(m => (m.Id,Caption(m))).ToList();
        const string onlyOriginal = "canvas", missing = "missing";
        candidates.Insert(0,("",ArtText("原画和全部已选素材", "Original and all selected materials")));
        candidates.Insert(0,(onlyOriginal,ArtText("仅用原画 · 适合试穿新衣", "Original only · Try on a new outfit")));
        var key = create || previous == null || plan.CanvasOnly ? onlyOriginal : plan.FocusId ?? "";
        if (!create && plan.FocusId != null && !plan.Materials.Any(m => m.Id == plan.FocusId))
        {
            candidates.Insert(0,(missing,ArtText("原参考已移除，请重选","Choose a replacement")));
            key = missing;
        }
        var focus = ImageChoice(ArtText("本次参考 · 始终保留原画", "Use the original with"),"RepairReference",candidates,key);
        var referenceThumbs = new StackPanel { Spacing = 6 };
        var buttons = new List<Button>();
        var broken = new HashSet<string>();
        foreach (var material in availableMaterials.Where(m => !m.TextOnly))
        {
            var thumb = new Image { Width = 62, Height = 54, Stretch = Stretch.Uniform };
            try { thumb.Source = await ReadArtAsync(_imageStore!.AssetPath(material.Sha256),material.Sha256,124); }
            catch (Exception) { broken.Add(material.Id); }
            var button = ArtCommand("RepairThumb"+buttons.Count,Caption(material),() =>
                focus.SelectedIndex = candidates.FindIndex(c => c.Item1 == material.Id));
            button.IsEnabled = thumb.Source != null;
            var name = ArtNote(Caption(material));
            name.MaxLines = 2;
            name.TextTrimming = TextTrimming.CharacterEllipsis;
            name.IsHitTestVisible = false;
            button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
            button.Content = new StackPanel { Children = { thumb,name } };
            buttons.Add(button);
        }
        foreach (var pair in buttons.Chunk(2)) referenceThumbs.Children.Add(ArtPair(pair[0],pair.Length==2 ? pair[1] : new Grid()));
        var references = Identify(new Expander { Header = ArtText("本次参考与衣橱", "References and wardrobe"),
            HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Content = referenceThumbs, Visibility = buttons.Count > 0 ? Visibility.Visible : Visibility.Collapsed },"RepairReferenceThumbs");
        var protect = ChatCheck("RepairProtect",ArtText("反选 · 保留圈内，修改外面", "Keep inside, edit outside"),previous?.Protect == true);
        int shorter = Math.Min(image.PixelWidth,image.PixelHeight);
        var feather = new Slider { Minimum = 0, Maximum = Math.Floor(shorter*.1), Value = previous?.Feather is double ratio ? Math.Round(ratio*shorter) : 2,
            StepFrequency = 1, Header = ArtText("边缘羽化（像素）", "Edge feather in pixels") };
        AutomationProperties.SetAutomationId(feather,"RepairFeather");
        var instruction = ImageField("RepairPrompt", ArtText("要改哪里", "Describe the correction"));
        instruction.PlaceholderText = ArtText("让领跑者换回定妆图里的棕色短靴", "Restore the runner’s brown boots");
        instruction.Text = create && task.Local == null ? "" : task.Draft;
        instruction.TextWrapping = TextWrapping.Wrap;
        var status = ArtNote(ArtText("试穿新衣可选「仅用原画」，圈住衣服，避开脸、手和道具。只合成允许修改的区域，原画和原造型保留。",
            "For a try-on, choose Original only and outline the clothes. Avoid faces, hands and props. Only the allowed area changes."),"RepairStatus");
        var body = new StackPanel { Spacing = 9, Children = { selection.View,marked,protect,feather,focus,references,instruction,status } };
        var dialog = ArtDialog("Repair",ArtText("圈选修正", "Local edit"),body, ArtText("准备修正版", "Prepare revision"));
        if (!create) dialog.SecondaryButtonText = ArtText("改为整图重画", "Redraw whole image");
        dialog.PrimaryButtonClick += (_,e) =>
        {
            if (ChoiceKey(focus) != "" && ChoiceKey(focus) != onlyOriginal && !availableMaterials.Any(m => m.Id == ChoiceKey(focus)))
            {
                status.Text = ArtText("请选择要参考的对象，或明确改用全部素材。","Choose a reference or select all materials.");
                e.Cancel = true;
                return;
            }
            if (broken.Contains(ChoiceKey(focus)) || plan.Materials.Any(m => broken.Contains(m.Id) &&
                (ChoiceKey(focus) == "" || m.PersonId == ChoiceKey(focus))))
            {
                status.Text = ArtText("所选参考不完整，请恢复原件或换一项。","Restore the missing reference or select another.");
                e.Cancel = true;
                return;
            }
            if (selection.Areas.Count > 0) return;
            status.Text = ArtText("请先在原画上圈选。", "Draw a selection first.");
            e.Cancel = true;
        };
        // Commit while the live editor can still veto closing. Only rebind and
        // focus the composer once the dialog has released focus.
        ImageSession? saved = null;
        dialog.Closing += (_,e) =>
        {
            if (e.Result == ContentDialogResult.None || !OwnsImage(task) || task == _runningImage) return;
            if (e.Result == ContentDialogResult.Primary && !ImageSessionStore.Matches(path,origin.Sha256))
            {
                e.Cancel = true;
                status.Text = RepairOriginalChanged;
                status.StartBringIntoView();
                return;
            }
            var area = e.Result == ContentDialogResult.Primary ? selection.Snapshot(protect.IsChecked == true,feather.Value / shorter) : null;
            var selector = ChoiceKey(focus);
            var selectedReference = area == null ? null : availableMaterials.FirstOrDefault(m => m.Id == selector);
            ImagePlan Edit(ImagePlan p) => p with
            {
                Materials = selectedReference == null || p.Materials.Any(m => m.Id == selectedReference.Id) ? p.Materials : ImagePlan.AddTo(p.Materials,[selectedReference]),
                Following = selectedReference != null && !p.Materials.Any(m => m.Id == selectedReference.Id) ? p.Carry : p.Following,
                Area = area, CanvasOnly = area != null && selector == onlyOriginal,
                FocusId = area == null || selector is "" or onlyOriginal ? null : selector, MissingOutfitOwner = null, Direction = null
            };
            saved = create ? StartImageFrom(task, ImageDestination.Revise,configure:Edit,prompt:instruction.Text,show:false)
                : UpdatePlan(task, Edit(plan), instruction.Text,show:false);
            if (saved != null) return;
            e.Cancel = true;
            status.Text = ImageStatus.Text + ArtText("\n选区和修改已保留，检查后可以再试。","\nYour selection and edits are still here. Please check and try again.");
            status.StartBringIntoView();
        };
        if (!OwnsImage(task)) return;
        await dialog.ShowAsync();
        if (saved != null && OwnsImage(saved)) ShowSavedImageDraft();
    }
}
