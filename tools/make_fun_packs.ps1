# Draws the Fun & Games packs (web/torii_msn_web/assets/fun): osu!-flavoured display pictures (96x96) and
# emoticons (19x19), our own drawings, and zips each pack. Windows PowerShell 5.1:
#   powershell -ExecutionPolicy Bypass -File tools\make_fun_packs.ps1
Add-Type -AssemblyName System.Drawing
$ErrorActionPreference = 'Stop'
$out = Join-Path $PSScriptRoot '..\web\torii_msn_web\assets\fun'
$dpDir = Join-Path $out 'dp'; $emoDir = Join-Path $out 'emoticons'
foreach ($d in $dpDir, $emoDir) { if (Test-Path $d) { Remove-Item $d -Recurse -Force }; New-Item -ItemType Directory $d | Out-Null }

function C($hex) { [System.Drawing.ColorTranslator]::FromHtml($hex) }
function Draw($path, $size, [scriptblock]$body) {
	$bmp = New-Object System.Drawing.Bitmap $size, $size
	$g = [System.Drawing.Graphics]::FromImage($bmp)
	$g.SmoothingMode = 'AntiAlias'; $g.TextRenderingHint = 'AntiAliasGridFit'; $g.Clear([System.Drawing.Color]::Transparent)
	& $body $g $size
	$g.Dispose(); $bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
}
function Text($g, $s, $font, $brush, $rect) {
	$f = New-Object System.Drawing.StringFormat; $f.Alignment = 'Center'; $f.LineAlignment = 'Center'
	$g.DrawString($s, $font, $brush, $rect, $f)
}
function Outlined($g, $s, $family, $px, $fill, $outline, $width, $rect) {
	$path = New-Object System.Drawing.Drawing2D.GraphicsPath
	$f = New-Object System.Drawing.StringFormat; $f.Alignment = 'Center'; $f.LineAlignment = 'Center'; $f.FormatFlags = 'NoWrap'
	$path.AddString($s, (New-Object System.Drawing.FontFamily $family), [int][System.Drawing.FontStyle]::Bold, $px, $rect, $f)
	$pen = New-Object System.Drawing.Pen $outline, $width; $pen.LineJoin = 'Round'
	$g.DrawPath($pen, $path); $g.FillPath((New-Object System.Drawing.SolidBrush $fill), $path)
}
function Backdrop($g, $size, $top, $bottom) {
	$rect = New-Object System.Drawing.Rectangle 0, 0, $size, $size
	$g.FillRectangle((New-Object System.Drawing.Drawing2D.LinearGradientBrush $rect, $top, $bottom, 90), $rect)
	# A few faint circles, osu!-like.
	$pen = New-Object System.Drawing.Pen ([System.Drawing.Color]::FromArgb(40, 255, 255, 255)), 3
	$g.DrawEllipse($pen, -20, 50, 70, 70); $g.DrawEllipse($pen, 60, -25, 60, 60)
}

# Display pictures, 96x96
$grades = @(
	@('ss', 'SS', '#ffe066', '#c58a00'), @('s', 'S', '#ffd23f', '#b07d00'), @('a', 'A', '#9be26f', '#3f8a1a'),
	@('b', 'B', '#7ab8ff', '#1f5cb5'), @('c', 'C', '#e09cff', '#7b2fa8'), @('d', 'D', '#ff7a6b', '#a82a1c')
)
foreach ($g0 in $grades) {
	Draw (Join-Path $dpDir ('grade-' + $g0[0] + '.png')) 96 {
		param($g, $n)
		Backdrop $g $n (C '#2a2f4a') (C '#141726')
		$rect = New-Object System.Drawing.RectangleF 0, 4, $n, $n
		Outlined $g $g0[1] 'Arial Black' ($(if ($g0[1].Length -gt 1) { 50 } else { 64 })) (C $g0[2]) (C $g0[3]) 5 $rect
	}
}
Draw (Join-Path $dpDir 'hitcircle.png') 96 {
	param($g, $n)
	Backdrop $g $n (C '#3b2a4f') (C '#1a1426')
	$g.FillEllipse((New-Object System.Drawing.SolidBrush (C '#ff66aa')), 14, 14, 68, 68)
	$g.DrawEllipse((New-Object System.Drawing.Pen ([System.Drawing.Color]::White), 6), 14, 14, 68, 68)
	$g.DrawEllipse((New-Object System.Drawing.Pen ([System.Drawing.Color]::FromArgb(160, 255, 255, 255)), 2), 4, 4, 88, 88)
	Outlined $g '1' 'Arial Black' 40 ([System.Drawing.Color]::White) (C '#b03a78') 3 (New-Object System.Drawing.RectangleF 0, 2, $n, $n)
}
$mods = @(@('hd', 'HD', '#ffcc33', '#7a5a00'), @('hr', 'HR', '#ff5a5a', '#7a1010'), @('dt', 'DT', '#b67bff', '#4a1a8a'),
	@('fl', 'FL', '#3a3a3a', '#000000'), @('ez', 'EZ', '#7ee07e', '#1e6e1e'), @('nf', 'NF', '#7ab8ff', '#1f4f9e'))
foreach ($m in $mods) {
	Draw (Join-Path $dpDir ('mod-' + $m[0] + '.png')) 96 {
		param($g, $n)
		Backdrop $g $n (C '#2a2f4a') (C '#141726')
		$path = New-Object System.Drawing.Drawing2D.GraphicsPath
		$path.AddArc(12, 22, 18, 18, 180, 90); $path.AddArc(66, 22, 18, 18, 270, 90); $path.AddArc(66, 56, 18, 18, 0, 90); $path.AddArc(12, 56, 18, 18, 90, 90); $path.CloseFigure()
		$g.FillPath((New-Object System.Drawing.SolidBrush (C $m[2])), $path)
		$g.DrawPath((New-Object System.Drawing.Pen (C $m[3]), 3), $path)
		$white = $(if ($m[0] -eq 'fl') { [System.Drawing.Color]::White } else { [System.Drawing.Color]::White })
		Outlined $g $m[1] 'Arial Black' 30 $white (C $m[3]) 3 (New-Object System.Drawing.RectangleF 0, 2, $n, $n)
	}
}
Draw (Join-Path $dpDir 'fc.png') 96 {
	param($g, $n)
	Backdrop $g $n (C '#1f5cb5') (C '#0c2a5c')
	Outlined $g 'FC' 'Arial Black' 46 ([System.Drawing.Color]::White) (C '#0c2a5c') 4 (New-Object System.Drawing.RectangleF 0, -6, $n, $n)
	Text $g 'FULL COMBO' (New-Object System.Drawing.Font 'Tahoma', 9, ([System.Drawing.FontStyle]::Bold)) ([System.Drawing.Brushes]::White) (New-Object System.Drawing.RectangleF 0, 62, $n, 20)
}
Draw (Join-Path $dpDir 'pp.png') 96 {
	param($g, $n)
	Backdrop $g $n (C '#e2580c') (C '#8a2a00')
	Outlined $g 'pp' 'Arial Black' 54 ([System.Drawing.Color]::White) (C '#6a1f00') 4 (New-Object System.Drawing.RectangleF 0, -4, $n, $n)
}

# Emoticons, 19x19 (Messenger's size), with the shortcut each one suggests.
function Emo($name, [scriptblock]$body) { Draw (Join-Path $emoDir ($name + '.png')) 19 $body }
function Score($name, $text, $fill, $edge) {
	Emo $name { param($g, $n) Outlined $g $text 'Arial' ($(if ($text.Length -gt 2) { 9 } else { 12 })) (C $fill) (C $edge) 1.6 (New-Object System.Drawing.RectangleF -4, 1, 27, 19) }
}
Score '300' '300' '#7ad0ff' '#0a3a6a'
Score '100' '100' '#8be06a' '#1f5a10'
Score '50' '50' '#ffc04d' '#7a4a00'
Score 'ss' 'SS' '#ffe066' '#7a5a00'
Score 'pp' 'pp' '#ffffff' '#e2580c'
Score 'fc' 'FC' '#ffffff' '#1f5cb5'
Emo 'miss' {
	param($g, $n)
	$pen = New-Object System.Drawing.Pen (C '#ff3b3b'), 3.2; $pen.StartCap = 'Round'; $pen.EndCap = 'Round'
	$edge = New-Object System.Drawing.Pen (C '#6a0000'), 5.2; $edge.StartCap = 'Round'; $edge.EndCap = 'Round'
	foreach ($p in $edge, $pen) { $g.DrawLine($p, 4, 4, 15, 15); $g.DrawLine($p, 15, 4, 4, 15) }
}
Emo 'circle' {
	param($g, $n)
	$g.FillEllipse((New-Object System.Drawing.SolidBrush (C '#ff66aa')), 2, 2, 15, 15)
	$g.DrawEllipse((New-Object System.Drawing.Pen ([System.Drawing.Color]::White), 2), 2, 2, 15, 15)
	$g.DrawEllipse((New-Object System.Drawing.Pen (C '#b03a78'), 1), 1, 1, 17, 17)
}

foreach ($pack in @(@('dp', 'torii-display-pictures.zip'), @('emoticons', 'torii-emoticons.zip'))) {
	$zip = Join-Path $out $pack[1]
	if (Test-Path $zip) { Remove-Item $zip }
	Compress-Archive -Path (Join-Path $out ($pack[0] + '\*.png')) -DestinationPath $zip
}
Get-ChildItem $out -Recurse -File | ForEach-Object { '{0,-40} {1,6}' -f $_.FullName.Substring($out.Length), $_.Length }
