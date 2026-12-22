using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using QwenLocalChat.Core;
using Windows.Foundation;
using ShapePath = Microsoft.UI.Xaml.Shapes.Path;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private string? _landscapeId;

    private void UpdateRailLandscape()
    {
        if (RailDrawing is null) return;
        var preferences = AppearanceController.Current;
        var art = preferences.ArtworkFor(CurrentWorkspaceKey ?? "chat");
        // No decoration over history, a custom illustration, a wallpaper or a narrow rail.
        var show = !CompactRail && CurrentWorkspaceKey is not null && ActualHeight > 530
            && RailHistory.Visibility == Visibility.Collapsed && art.Placement == "header"
            && AppearanceCatalog.Presets.Any(p => p.Id == art.ArtworkId);
        RailLandscape.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        if (!show || _landscapeId == art.ArtworkId) return;
        _landscapeId = art.ArtworkId;
        RailDrawing.Children.Clear();
        var ink = (Brush)Application.Current.Resources["RailSecondaryTextBrush"];
        var light = (Brush)Application.Current.Resources["RailActionBrush"];

        void Line(double opacity, params double[] xy)
        {
            var line = new Polyline { Stroke = ink, StrokeThickness = 0.95, Opacity = opacity, StrokeLineJoin = PenLineJoin.Round };
            for (int i = 0; i + 1 < xy.Length; i += 2) line.Points.Add(new(xy[i], xy[i + 1]));
            RailDrawing.Children.Add(line);
        }

        void Oval(double x, double y, double rx, double ry, double opacity, bool solid = false, double angle = 0)
        {
            var e = new Ellipse { Width = rx * 2, Height = ry * 2, Opacity = opacity, StrokeThickness = 1,
                Stroke = solid ? null : ink, Fill = solid ? light : null,
                RenderTransform = new RotateTransform { Angle = angle, CenterX = rx, CenterY = ry } };
            Canvas.SetLeft(e, x - rx);
            Canvas.SetTop(e, y - ry);
            RailDrawing.Children.Add(e);
        }

        void Star(double x, double y, double size)
        {
            Line(0.78, x - size, y, x, y - 1, x + size, y, x, y + 1, x - size, y);
            Line(0.78, x, y - size * 1.4, x, y + size * 1.4);
        }

        void Curve(double opacity, params double[] xy)
        {
            System.Diagnostics.Debug.Assert(xy.Length >= 8 && (xy.Length - 2) % 6 == 0);
            var figure = new PathFigure { StartPoint = new Point(xy[0], xy[1]), IsClosed = false, IsFilled = false };
            for (var i = 2; i + 5 < xy.Length; i += 6)
                figure.Segments.Add(new BezierSegment
                {
                    Point1 = new Point(xy[i], xy[i + 1]),
                    Point2 = new Point(xy[i + 2], xy[i + 3]),
                    Point3 = new Point(xy[i + 4], xy[i + 5])
                });
            RailDrawing.Children.Add(new ShapePath
            {
                Data = new PathGeometry { Figures = { figure } },
                Stroke = ink, StrokeThickness = .95, Opacity = opacity,
                StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round,
                StrokeLineJoin = PenLineJoin.Round
            });
        }

        switch (art.ArtworkId)
        {
            case AppearanceCatalog.Signature:
                // Open pages, speech bubble, L and the small sun of the Local AI signature.
                for (int n = 0; n < 4; n++)
                {
                    int y = 69 + n * 7;
                    Curve(.52 - n * .10, 7, y, 41, y - 8, 61, y - 6, 95, y + 8, 123, y - 3, 156, y - 7, 183, y);
                }
                Line(.47, 95,77, 95,102);
                Curve(.64, 67,25, 67,22, 69,20, 73,20, 84,20, 107,20, 117,20, 122,20, 123,22, 123,26);
                Line(.64, 123,26, 123,53, 99,53, 86,63, 86,53, 67,53, 67,25);
                Line(.82, 90,29, 90,44, 102,44);
                Oval(148, 38, 8, 8, .84, true);
                break;
            case AppearanceCatalog.Ripple:
                // Two overlapping leaves above the rising carp, with room for the tail.
                Curve(.44, 64,43, 43,60, 6,48, 9,28, 12,6, 61,4, 70,24, 73,30, 72,32, 69,35);
                Line(.40, 64,43, 40,32, 69,35);
                Curve(.31, 40,32, 36,25, 30,19, 24,17);
                Curve(.31, 40,32, 28,29, 18,32, 11,35);
                Curve(.31, 40,32, 46,24, 53,20, 62,20);
                Oval(77,42,21,12,.31,angle:-14);
                Line(.27, 61,41, 76,43, 86,50);
                Curve(.62, 50,92, 73,89, 82,76, 100,64, 119,51, 143,49, 157,57,
                    147,78, 122,90, 94,89, 76,89, 64,97, 50,104);
                Curve(.57, 50,104, 42,110, 36,118, 33,124, 34,110, 38,102, 45,98);
                Curve(.56, 45,98, 34,98, 25,96, 16,89, 32,94, 42,93, 50,92);
                Curve(.55, 113,57, 111,67, 115,77, 128,82);
                Curve(.38, 128,55, 126,65, 132,71, 139,74);
                Curve(.46, 99,64, 92,55, 85,54, 76,57, 83,60, 84,66, 86,74);
                Curve(.51, 89,89, 86,95, 81,99, 77,103, 89,102, 97,97, 106,89);
                Oval(144,60,1.9,1.9,.86,true);
                Oval(55,22,2.4,2.4,.73,true);
                Curve(.31, 15,68, 0,76, 1,83, 16,87);
                Curve(.34, 149,85, 198,99, 150,111, 85,110);
                Curve(.24, 165,83, 219,98, 162,127, 63,121);
                Curve(.28, 141,36, 178,35, 193,43, 170,50);
                break;
            case "orbit":
                Oval(97, 78, 94, 30, 0.34, angle: -24);
                Oval(97, 82, 86, 14, 0.22, angle: -24);
                Oval(139, 59, 23, 23, 0.38);
                Oval(36, 72, 2.5, 2.5, 0.7, true);
                Oval(113, 26, 3, 3, 0.75, true);
                Star(53, 29, 6); Star(139, 59, 6); Star(83, 79, 3);
                break;
            case "lemon":
                Oval(102, 76, 48, 30, 0.43, angle: -25);
                Oval(102, 76, 42, 25, 0.18, angle: -25);
                Oval(64, 34, 27, 9, 0.42, angle: 21);
                Curve(.36, 41, 22, 70, 30, 94, 44, 106, 33);
                Line(.38, 102,76, 91,54);
                Line(.38, 102,76, 61,84);
                Line(.38, 102,76, 76,67);
                Line(.38, 102,76, 135,53);
                Line(.38, 102,76, 141,72);
                Line(.38, 102,76, 115,97);
                Line(.38, 102,76, 82,103);
                Oval(102,76,2.2,2.2,.48,true);
                break;
            case "coast":
                Oval(145, 32, 12, 12, .62, true);
                Curve(.5, 30,30, 34,29, 37,31, 39,34, 42,30, 45,29, 49,30);
                Curve(.4, 48,22, 52,21, 54,22, 56,25, 57,22, 60,20, 64,21);
                Line(.45, 0,54, 31,51, 53,63, 70,64, 82,78, 60,82, 29,80, 0,85);
                Line(.33, 28,52, 37,63, 28,80);
                Line(.29, 23,57, 11,76);
                Line(.32, 55,66, 50,80);
                Line(.34, 148,82, 171,65, 190,59);
                Line(.7, 112,44, 112,93, 113,89, 138,87, 115,48, 115,84);
                Line(.63, 108,53, 77,90, 108,85, 108,53);
                Line(.72, 64,95, 88,96, 146,91, 134,100, 81,102, 64,95);
                Curve(.41, 67,105, 92,108, 112,106, 141,103);
                for (int n = 0; n < 4; n++)
                {
                    int y = 108 + 6*n;
                    Curve(.38 - n*.067, 0,y, 21,y-7, 43,y-6, 65,y+1,
                        91,y+9, 116,y+7, 136,y+2, 160,y-4, 173,y-3, 190,y);
                }
                break;
            case "folio":
                for (var d = 0; d < 20; d += 5)
                    Curve(.44 - d * .015, 8, 55 + d, 41, 48 + d, 69, 55 + d, 95, 68 + d, 121, 55 + d, 149, 48 + d, 182, 55 + d);
                Line(0.4, 95, 68, 95, 100); Star(95, 27, 7);
                break;
            case "cinema":
                Oval(54, 62, 30, 30, 0.43);
                for (int n = 0; n < 5; n++)
                    Oval(54 + 18 * Math.Sin(n * 1.257), 62 - 18 * Math.Cos(n * 1.257), 6.7, 6.7, .30);
                Line(.43, 54, 96, 91, 96, 176, 50);
                Line(.28, 91, 57, 176, 20, 176, 101, 123, 91);
                break;
            case "gilt":
                Star(95, 15, 6);
                for (var n = 0; n < 4; n++)
                {
                    var half = 30 + 16 * n; var y = 31 + 22 * n;
                    Curve(.61 - n*.055, 95-half, y+5, 111-half,y+14, 82,y+6, 95,y-2,
                        108,y+6, 79+half,y+14, 95+half,y+5);
                    Curve(.43 - n*.048, 95-half,y+5, 99-half,y+17, 89+half,y+17, 95+half,y+5);
                    Line(0.31, 111 - half, y + 11, 111 - half, y + 21, 79 + half, y + 21, 79 + half, y + 11);
                }
                break;
            case "monotype":
                for (var n = 0; n < 6; n++) {
                    double x = 28 + n * 10, y = 16 + n * 8;
                    double turn = 26 - 3 * n;
                    Line(.52 - n * .06, x, 121, x, y + turn, x + turn, y, 190 - x - turn, y, 190 - x, y + turn, 190 - x, 121);
                }
                break;
            default:
                Oval(145, 38, 13, 13, 0.65, true);
                Line(.58, 3, 56, 27, 45, 34, 46, 73, 19, 95, 40, 104, 37, 137, 61);
                Line(.41, 73, 19, 63, 42, 52, 48, 44, 61);
                Line(.31, 83, 29, 81, 40, 95, 55);
                for (var n = 0; n < 7; n++)
                {
                    int y = 62 + 4 * n;
                    Curve(.38 - n * .037, 0,y, 26,y+7, 45,y-10, 65,y+2, 98,y+19, 135,y+12, 190,y-10);
                    y = 98 + 5 * n;
                    Curve(.48 - n * .052, 0,y, 26,y-8, 47,y-15, 66,y-7, 97,y+7, 134,y-5, 190,y-21);
                }
                break;
        }
    }
}
