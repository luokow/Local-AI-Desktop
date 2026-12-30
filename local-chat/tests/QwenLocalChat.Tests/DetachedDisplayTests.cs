using QwenLocalChat.Core;

internal static class DetachedDisplayTests
{
    public static void RestoreAfterDisconnect()
    {
        var errors = new List<string>();
        void Check(string label, WindowPlacementPreferences expected, WindowPlacementPreferences actual)
        {
            if (actual != expected) errors.Add($"{label}: expected {expected}, got {actual}");
        }

        // The normal restore rectangle is no longer usable. The presenter choice still is.
        // Hand-calculated physical pixels, including work-area offsets and clipped defaults.
        (WindowWorkArea Area, uint Dpi, int Width, int Height, int X, int Y, int FitWidth, int FitHeight)[] displays =
        [
            (new(0, 0, 1920, 1040), 96, 960, 740, 480, 150, 960, 740),
            (new(40, 0, 2520, 1440), 120, 1200, 925, 700, 257, 1200, 925),
            (new(0, 40, 1920, 1040), 144, 1440, 1110, 240, 40, 1440, 1040),
            (new(-2560, -180, 2560, 1400), 168, 1680, 1295, -2120, -128, 1680, 1295),
            (new(0, 0, 1600, 900), 192, 1920, 1480, 0, 0, 1600, 900),
        ];
        foreach (var d in displays)
        {
            var a = d.Area;
            (string Name, int X, int Y)[] oldPositions =
            [
                ("right", a.X + a.Width + 80, a.Y + 40),
                ("left", a.X - 1520, a.Y + 40),
                ("above", a.X + 80, a.Y - 1000),
                ("below", a.X + 80, a.Y + a.Height + 40),
                ("11px of caption", a.X + 80, a.Y - 37),
            ];
            foreach (var old in oldPositions)
            foreach (var maximized in new[] { false, true })
            {
                var saved = new WindowPlacementPreferences
                {
                    X = old.X, Y = old.Y, Width = 1440, Height = 960, Dpi = 144, IsMaximized = maximized,
                };
                var expected = new WindowPlacementPreferences
                {
                    X = d.X, Y = d.Y, Width = d.FitWidth, Height = d.FitHeight, Dpi = d.Dpi, IsMaximized = maximized,
                };
                var moved = WindowPlacementPolicy.ResolveUnscaled(saved, [a], a, d.Width, d.Height, d.Dpi);
                var result = WindowPlacementPolicy.ScaleAndFit(moved, [a], a, d.Dpi);
                Check($"{d.Dpi} DPI, {old.Name}, maximized={maximized}", expected, result);
            }
        }

        var primary = new WindowWorkArea(0, 0, 1920, 1040);
        var left = new WindowWorkArea(-1920, 0, 1920, 1040);
        var original = new WindowPlacementPreferences
        {
            X = -1520, Y = 40, Width = 1440, Height = 960, Dpi = 144, IsMaximized = true,
        };
        var present = WindowPlacementPolicy.ResolveUnscaled(original, [primary, left], primary, 960, 740, 96);
        Check("still attached, negative X", original, present);
        Check("mixed DPI after moving to the selected display", original with { Width = 960, Height = 640, Dpi = 96 },
            WindowPlacementPolicy.ScaleAndFit(present, [primary, left], primary, 96));
        var spanning = original with { X = -560, IsMaximized = false };
        Check("intentional span", spanning,
            WindowPlacementPolicy.ResolveUnscaled(spanning, [left, primary], primary, 960, 740, 96));
        var partial = original with { X = 1760, Y = -36 };
        Check("160 x 12 pixels of caption still reachable", partial,
            WindowPlacementPolicy.ResolveUnscaled(partial, [primary], primary, 960, 740, 96));
        var centered = new WindowPlacementPreferences { X = 480, Y = 150, Width = 960, Height = 740, Dpi = 96 };
        Check("159 pixels of caption are insufficient", centered with { IsMaximized = true },
            WindowPlacementPolicy.ResolveUnscaled(partial with { X = 1761 }, [primary], primary, 960, 740, 96));
        WindowPlacementPreferences?[] invalid =
        [
            null, original with { Width = 319 }, original with { Height = 239 },
            original with { Width = 16_385 }, original with { Dpi = 95 }, original with { Dpi = 961 },
        ];
        foreach (var data in invalid)
            Check($"missing or invalid: {data}", centered,
                WindowPlacementPolicy.ResolveUnscaled(data, [primary], primary, 960, 740, 96));

        if (errors.Count > 0)
            throw new InvalidOperationException($"{errors.Count} placement mismatch(es). " + string.Join(" | ", errors.Take(3)));
    }
}
