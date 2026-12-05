param([Parameter(Mandatory = $true)][string]$OutputDirectory)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

function Paint-Brand([int]$size, [string]$kind, [bool]$desktop) {
    $bitmap = [System.Drawing.Bitmap]::new($size, $size)
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $graphics.Clear([System.Drawing.Color]::Transparent)
    $margin = [Math]::Max(1, [int]($size * .07))
    $rect = [System.Drawing.Rectangle]::new($margin, $margin, $size - 2 * $margin, $size - 2 * $margin)
    $palette = switch ($kind) {
        'pine' { @('#F4F3E9','#193F36','#6B9D8D','#DC6F45') }
        'coast' { @('#EDF7FB','#174866','#4EA8C8','#F28B4B') }
        'apricot' { @('#FFF3E7','#6B413A','#E27B5F','#F6B36D') }
        default { @('#1B2039','#E4D9FF','#A681D5','#F2BC67') }
    }
    $toColor = { param($s) [System.Drawing.ColorTranslator]::FromHtml($s) }
    $back = & $toColor $palette[0]; $ink = & $toColor $palette[1]; $mid = & $toColor $palette[2]; $hot = & $toColor $palette[3]
    $radius = [int]($size*.22)
    $round = [System.Drawing.Drawing2D.GraphicsPath]::new()
    $round.AddArc($rect.X,$rect.Y,$radius*2,$radius*2,180,90)
    $round.AddArc($rect.Right-$radius*2,$rect.Y,$radius*2,$radius*2,270,90)
    $round.AddArc($rect.Right-$radius*2,$rect.Bottom-$radius*2,$radius*2,$radius*2,0,90)
    $round.AddArc($rect.X,$rect.Bottom-$radius*2,$radius*2,$radius*2,90,90)
    $round.CloseFigure()
    $graphics.FillPath([System.Drawing.SolidBrush]::new($back), $round)
    $round.Dispose()
    $scale = $size / 100.0
    $path = [System.Drawing.Drawing2D.GraphicsPath]::new()
    switch ($kind) {
        'pine' {
            $path.AddPolygon([System.Drawing.PointF[]]@([System.Drawing.PointF]::new(15*$scale,73*$scale),[System.Drawing.PointF]::new(46*$scale,31*$scale),[System.Drawing.PointF]::new(61*$scale,52*$scale),[System.Drawing.PointF]::new(78*$scale,25*$scale),[System.Drawing.PointF]::new(91*$scale,73*$scale)))
            $graphics.FillPath([System.Drawing.SolidBrush]::new($ink),$path)
            $path.Reset(); $path.AddPolygon([System.Drawing.PointF[]]@([System.Drawing.PointF]::new(47*$scale,72*$scale),[System.Drawing.PointF]::new(78*$scale,25*$scale),[System.Drawing.PointF]::new(83*$scale,72*$scale)))
            $graphics.FillPath([System.Drawing.SolidBrush]::new($mid),$path)
            $graphics.FillEllipse([System.Drawing.SolidBrush]::new($hot),69*$scale,17*$scale,11*$scale,11*$scale)
        }
        'coast' {
            $graphics.FillPie([System.Drawing.SolidBrush]::new($hot),59*$scale,16*$scale,18*$scale,18*$scale,0,360)
            $path.AddPolygon([System.Drawing.PointF[]]@([System.Drawing.PointF]::new(47*$scale,23*$scale),[System.Drawing.PointF]::new(47*$scale,68*$scale),[System.Drawing.PointF]::new(76*$scale,68*$scale)))
            $graphics.FillPath([System.Drawing.SolidBrush]::new($ink),$path); $path.Reset()
            $path.AddPolygon([System.Drawing.PointF[]]@([System.Drawing.PointF]::new(50*$scale,25*$scale),[System.Drawing.PointF]::new(50*$scale,65*$scale),[System.Drawing.PointF]::new(27*$scale,65*$scale)))
            $graphics.FillPath([System.Drawing.SolidBrush]::new($mid),$path)
            $pen=[System.Drawing.Pen]::new($ink,[Math]::Max(2,$size*.045)); $graphics.DrawArc($pen,18*$scale,57*$scale,68*$scale,22*$scale,192,150);$pen.Dispose()
        }
        'apricot' {
            # Water Lane at Sunset: a single-span stone bridge, warm parapet and reflection.
            $state = $graphics.Save()
            $graphics.ScaleTransform($scale, $scale)
            $stone = [System.Drawing.SolidBrush]::new($ink)
            $clay = [System.Drawing.SolidBrush]::new($mid)
            $sunlight = [System.Drawing.SolidBrush]::new($hot)
            try {
                $graphics.FillEllipse($sunlight, 59, 21, 13, 13)
                $path.AddBezier(16, 54, 28, 52, 37, 38, 50, 38)
                $path.AddBezier(50, 38, 63, 38, 72, 52, 84, 54)
                $path.AddLine(84, 54, 84, 65)
                $path.AddLine(84, 65, 65, 65)
                $path.AddBezier(65, 65, 64, 43, 36, 43, 35, 65)
                $path.AddLine(35, 65, 16, 65)
                $path.CloseFigure()
                $graphics.FillPath($stone, $path)
                $path.Reset()
                $path.AddBezier(16, 49, 28, 47, 37, 33, 50, 33)
                $path.AddBezier(50, 33, 63, 33, 72, 47, 84, 49)
                $path.AddLine(84, 49, 84, 55)
                $path.AddBezier(84, 55, 72, 53, 63, 39, 50, 39)
                $path.AddBezier(50, 39, 37, 39, 28, 53, 16, 55)
                $path.CloseFigure()
                $graphics.FillPath($clay, $path)
                $path.Reset()
                $path.AddBezier(30, 72, 42, 68, 57, 70, 72, 71)
                $path.AddBezier(72, 71, 61, 76, 45, 76, 30, 72)
                $path.CloseFigure()
                $graphics.FillPath($clay, $path)
            } finally {
                $stone.Dispose()
                $clay.Dispose()
                $sunlight.Dispose()
                $graphics.Restore($state)
            }
        }
        default {
            $graphics.FillEllipse([System.Drawing.SolidBrush]::new($mid),27*$scale,33*$scale,46*$scale,36*$scale)
            $pen=[System.Drawing.Pen]::new($hot,[Math]::Max(2,$size*.055));$graphics.DrawEllipse($pen,14*$scale,39*$scale,72*$scale,25*$scale);$pen.Dispose()
            $graphics.FillEllipse([System.Drawing.SolidBrush]::new($ink),48*$scale,34*$scale,27*$scale,32*$scale)
            $graphics.FillEllipse([System.Drawing.SolidBrush]::new($hot),77*$scale,24*$scale,5*$scale,5*$scale)
        }
    }
    $path.Dispose();$graphics.Dispose()
    return $bitmap
}

function Paint-Desktop([int]$size) {
    $bitmap = [System.Drawing.Bitmap]::new($size, $size)
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $graphics.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $graphics.Clear([System.Drawing.Color]::Transparent)
    $scale = $size / 100.0
    # The shell uses the 16/20/24/32/48 frames directly. Those frames need a
    # nearly full tile and a larger inner mark, otherwise the same brand mark
    # reads smaller than neighbouring taskbar and desktop icons.
    $small = $size -le 48
    $inset = if ($small) { [Math]::Max(0, [int][Math]::Round($size*.025)) } else { [Math]::Max(1, [int]($size*.06)) }
    $radius = [Math]::Max(2, [int]($size * $(if($small){.18}else{.22})))
    $tile = [System.Drawing.Rectangle]::new($inset, $inset, $size - 2*$inset, $size - 2*$inset)
    $tilePath = [System.Drawing.Drawing2D.GraphicsPath]::new()
    $tilePath.AddArc($tile.X,$tile.Y,$radius*2,$radius*2,180,90); $tilePath.AddArc($tile.Right-$radius*2,$tile.Y,$radius*2,$radius*2,270,90)
    $tilePath.AddArc($tile.Right-$radius*2,$tile.Bottom-$radius*2,$radius*2,$radius*2,0,90); $tilePath.AddArc($tile.X,$tile.Bottom-$radius*2,$radius*2,$radius*2,90,90); $tilePath.CloseFigure()
    $indigo=[System.Drawing.SolidBrush]::new([System.Drawing.ColorTranslator]::FromHtml('#242546')); $graphics.FillPath($indigo,$tilePath); $indigo.Dispose(); $tilePath.Dispose()
    # Keep each filled shape separate. At 16px the tail therefore cannot be eaten by
    # an intersecting path winding rule, and the dark L keeps a clear negative silhouette.
    $paper=[System.Drawing.SolidBrush]::new([System.Drawing.Color]::White)
    $left = if($small){14}else{20}; $top = if($small){17}else{22}; $right = if($small){86}else{80}; $bottom = if($small){74}else{71}; $corner = if($small){17}else{14}
    $bubble=[System.Drawing.Drawing2D.GraphicsPath]::new(); $bubble.AddArc($left*$scale,$top*$scale,$corner*$scale,$corner*$scale,180,90); $bubble.AddArc(($right-$corner)*$scale,$top*$scale,$corner*$scale,$corner*$scale,270,90); $bubble.AddArc(($right-$corner)*$scale,($bottom-$corner)*$scale,$corner*$scale,$corner*$scale,0,90); $bubble.AddArc($left*$scale,($bottom-$corner)*$scale,$corner*$scale,$corner*$scale,90,90); $bubble.CloseFigure()
    $graphics.FillPath($paper,$bubble); $bubble.Dispose()
    $tail=[System.Drawing.PointF[]]@([System.Drawing.PointF]::new($(if($small){35}else{36})*$scale,$bottom*$scale),[System.Drawing.PointF]::new($(if($small){30}else{32})*$scale,$(if($small){86}else{82})*$scale),[System.Drawing.PointF]::new($(if($small){54}else{50})*$scale,$bottom*$scale)); $graphics.FillPolygon($paper,$tail)
    $paper.Dispose()
    # A folded corner gives the bubble a paper-like mark without relying on a hairline.
    $fold=[System.Drawing.SolidBrush]::new([System.Drawing.ColorTranslator]::FromHtml('#E2E2E2'))
    $graphics.FillPolygon($fold,[System.Drawing.PointF[]]@([System.Drawing.PointF]::new($(if($small){67}else{61})*$scale,$top*$scale),[System.Drawing.PointF]::new($right*$scale,$top*$scale),[System.Drawing.PointF]::new($right*$scale,$(if($small){40}else{42})*$scale)))
    $fold.Dispose()
    $letter=[System.Drawing.Drawing2D.GraphicsPath]::new(); $letter.AddPolygon([System.Drawing.PointF[]]@([System.Drawing.PointF]::new($(if($small){35}else{39})*$scale,$(if($small){29}else{32})*$scale),[System.Drawing.PointF]::new($(if($small){46}else{48})*$scale,$(if($small){29}else{32})*$scale),[System.Drawing.PointF]::new($(if($small){46}else{48})*$scale,$(if($small){55}else{51})*$scale),[System.Drawing.PointF]::new($(if($small){65}else{62})*$scale,$(if($small){55}else{51})*$scale),[System.Drawing.PointF]::new($(if($small){65}else{62})*$scale,$(if($small){66}else{60})*$scale),[System.Drawing.PointF]::new($(if($small){35}else{39})*$scale,$(if($small){66}else{60})*$scale)))
    $negative=[System.Drawing.SolidBrush]::new([System.Drawing.ColorTranslator]::FromHtml('#30325E')); $graphics.FillPath($negative,$letter); $negative.Dispose(); $letter.Dispose()
    $amber=[System.Drawing.SolidBrush]::new([System.Drawing.ColorTranslator]::FromHtml('#F2B85B')); $graphics.FillEllipse($amber,$(if($small){73}else{67})*$scale,$(if($small){23}else{27})*$scale,$(if($small){8}else{7})*$scale,$(if($small){8}else{7})*$scale); $amber.Dispose(); $graphics.Dispose()
    return $bitmap
}

function Write-Png([string]$file,[int]$size,[string]$kind,[bool]$desktop=$false) {
    $bitmap=Paint-Brand $size $kind $desktop
    $bitmap.Save($file,[System.Drawing.Imaging.ImageFormat]::Png);$bitmap.Dispose()
}

function Write-Ico([string]$file) {
    $sizes=@(16,20,24,32,48,64,128,256)
    $images=@()
    foreach($s in $sizes) {
        $b=Paint-Desktop $s
        $data=[byte[]]::new($s*$s*4)
        for($y=0;$y -lt $s;$y++){for($x=0;$x -lt $s;$x++){
            $c=$b.GetPixel($x,$s-1-$y);$i=($y*$s+$x)*4
            $data[$i]=$c.B;$data[$i+1]=$c.G;$data[$i+2]=$c.R;$data[$i+3]=$c.A
        }}
        $b.Dispose();$images+=,@($s,$data)
    }
    $stream=[IO.File]::Open($file,[IO.FileMode]::Create);$writer=[IO.BinaryWriter]::new($stream)
    $writer.Write([UInt16]0);$writer.Write([UInt16]1);$writer.Write([UInt16]$sizes.Count)
    $offset=6+16*$sizes.Count
    foreach($image in $images) {
        $s=$image[0];$pixels=$image[1];$bytes=40+$pixels.Length+[int]([Math]::Ceiling($s/32.0)*4)*$s
        $writer.Write([byte]($(if($s -ge 256){0}else{$s})));$writer.Write([byte]($(if($s -ge 256){0}else{$s})));$writer.Write([byte]0);$writer.Write([byte]0)
        $writer.Write([UInt16]1);$writer.Write([UInt16]32);$writer.Write([UInt32]$bytes);$writer.Write([UInt32]$offset);$offset+=$bytes
    }
    foreach($image in $images) {
        $s=$image[0];$pixels=$image[1];$writer.Write([UInt32]40);$writer.Write([Int32]$s);$writer.Write([Int32]($s*2));$writer.Write([UInt16]1);$writer.Write([UInt16]32)
        $writer.Write([UInt32]0);$writer.Write([UInt32]$pixels.Length);$writer.Write([Int32]0);$writer.Write([Int32]0);$writer.Write([UInt32]0);$writer.Write([UInt32]0)
        $writer.Write($pixels);$writer.Write([byte[]]::new([int]([Math]::Ceiling($s/32.0)*4)*$s))
    }
    $writer.Dispose();$stream.Dispose()
}

New-Item -ItemType Directory -Force $OutputDirectory | Out-Null
foreach($kind in 'pine','coast','apricot','orbit'){Write-Png (Join-Path $OutputDirectory ('Brand'+($kind.Substring(0,1).ToUpper()+$kind.Substring(1))+'.png')) 256 $kind}
foreach($pair in @(@('Square44x44Logo.scale-200.png',88),@('Square150x150Logo.scale-200.png',300),@('StoreLogo.png',50),@('Wide310x150Logo.scale-200.png',620),@('AppIconMark.png',64))) { $b=Paint-Desktop $pair[1]; $b.Save((Join-Path $OutputDirectory $pair[0]),[System.Drawing.Imaging.ImageFormat]::Png); $b.Dispose() }
Write-Ico (Join-Path $OutputDirectory 'AppIcon.ico')
