# Points an installed MSN Messenger / Windows Live Messenger at msn.shikkesora.com.
#
# Does what Escargot's msn-patcher (gitlab.com/escargot-chat/msn-patcher, peimp.py) does to a client:
#   1. adds an import of escargot.dll!ImportMe to the exe (a new ".scrgt" section holding a copy of the
#      import table plus the new entry), so Windows loads the switcher when Messenger starts;
#   2. copies escargot.dll (Escargot's switcher, built from gitlab.com/escargot-chat/msn-switcher) next to it;
#   3. writes <exe>-escargot.ini, which tells the switcher which server to send Microsoft's hostnames to.
# The original exe is kept as <exe>.orig; run with -Restore to put it back.
#
# Usage (PowerShell as administrator, since Messenger is in Program Files):
#   powershell -ExecutionPolicy Bypass -File patch-msn.ps1 "C:\Program Files (x86)\MSN Messenger\msnmsgr.exe"
# WLM 2009: run it on both Windows Live\Messenger\msnmsgr.exe and Windows Live\Contacts\wlcomm.exe.

param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [string]$Server = 'msn.shikkesora.com',
    [switch]$Restore
)

$ErrorActionPreference = 'Stop'
$Exe = (Resolve-Path $Exe).Path
$dir = Split-Path $Exe
$orig = "$Exe.orig"

if ($Restore) {
    if (-not (Test-Path $orig)) { throw "No backup at $orig" }
    Copy-Item $orig $Exe -Force
    Remove-Item "$Exe-escargot.ini" -ErrorAction SilentlyContinue
    Write-Host "Restored $Exe"
    return
}

function U16([byte[]]$b, [int]$o) { [BitConverter]::ToUInt16($b, $o) }
function U32([byte[]]$b, [int]$o) { [BitConverter]::ToUInt32($b, $o) }
function Put([byte[]]$b, [int]$o, [byte[]]$v) { [Array]::Copy($v, 0, $b, $o, $v.Length) }
function B32([uint32]$v) { [BitConverter]::GetBytes($v) }
function B16([uint16]$v) { [BitConverter]::GetBytes($v) }

function Add-Import([byte[]]$data, [string]$dllName, [string]$funcName) {
    if ($data[0] -ne 0x4D -or $data[1] -ne 0x5A) { throw 'Not an exe (no MZ header)' }
    $pe = [int](U32 $data 0x3C)
    if ((U32 $data $pe) -ne 0x00004550) { throw 'No PE header' }
    if ((U16 $data ($pe + 4)) -ne 0x014C) { throw 'Not a 32-bit exe' }
    $numSec = [int](U16 $data ($pe + 6))
    $secAlign = [int](U32 $data ($pe + 0x38))
    $sizeImg = U32 $data ($pe + 0x50)
    if ((U32 $data ($pe + 0x4C)) -ne 0 -or (U32 $data ($pe + 0x70)) -ne 0) { throw 'Unexpected optional header' }

    $dirs = $pe + 0x78
    $rvaImp = [int](U32 $data ($dirs + 8))
    $sizImp = [int](U32 $data ($dirs + 12))

    $secTable = $dirs + 16 * 8
    $firstRaw = [int]::MaxValue; $maxVirt = 0; $baseImp = -1
    for ($i = 0; $i -lt $numSec; $i++) {
        $s = $secTable + 40 * $i
        $name = [Text.Encoding]::ASCII.GetString($data, $s, 8).TrimEnd([char]0)
        if ($name -eq '.scrgt') { throw 'This exe is already patched' }
        $vsize = [int](U32 $data ($s + 8)); $vaddr = [int](U32 $data ($s + 12))
        $rsize = [int](U32 $data ($s + 16)); $raddr = [int](U32 $data ($s + 20))
        $maxVirt = [Math]::Max($maxVirt, $vsize + $vaddr)
        if ($raddr -lt $firstRaw) { $firstRaw = $raddr }
        if ($vaddr -le $rvaImp -and $rvaImp -lt $vaddr + $rsize) { $baseImp = $raddr + ($rvaImp - $vaddr) }
    }
    if ($baseImp -lt 0) { throw 'Import table not found' }

    $free = $secTable + 40 * $numSec
    if ($firstRaw - $free -lt 100) { throw 'No room for another section header' }
    for ($i = $free; $i -lt $firstRaw; $i++) { if ($data[$i] -ne 0) { throw 'Header gap is not empty' } }

    $maxVirt += ($secAlign - ($maxVirt % $secAlign)) % $secAlign
    $padLen = ($secAlign - ($data.Length % $secAlign)) % $secAlign
    $newRaw = $data.Length + $padLen

    $impData = New-Object byte[] $sizImp
    [Array]::Copy($data, $baseImp, $impData, 0, $sizImp)

    $nameBytes = [Text.Encoding]::ASCII.GetBytes($dllName)
    $funcBytes = [Text.Encoding]::ASCII.GetBytes($funcName)
    $base = [uint32]($maxVirt + $sizImp + 20)        # RVA of the DLL name, right after the new table
    $thunks = $base + $nameBytes.Length + 1           # lookup table, then the IAT 8 bytes on
    $hint = $thunks + 16                              # hint/name entry

    $sect = New-Object byte[] 0x1000
    # The old descriptors without their null terminator, the new one, then a new terminator.
    [Array]::Copy($impData, 0, $sect, 0, $sizImp - 20)
    $d = $sizImp - 20
    Put $sect $d (B32 $thunks); Put $sect ($d + 12) (B32 $base); Put $sect ($d + 16) (B32 ($thunks + 8))
    $o = $sizImp + 20
    Put $sect $o $nameBytes; $o += $nameBytes.Length + 1
    Put $sect $o (B32 $hint); $o += 8
    Put $sect $o (B32 $hint); $o += 8
    $o += 2
    Put $sect $o $funcBytes; $o += $funcBytes.Length + 1
    if ($o -gt 0x1000) { throw 'Import table too big' }

    $out = New-Object byte[] ($newRaw + 0x1000)
    [Array]::Copy($data, $out, $data.Length)
    Put $out ($pe + 6) (B16 ($numSec + 1))
    Put $out ($dirs + 8) (B32 $maxVirt)
    Put $out ($dirs + 12) (B32 ($sizImp + 20))
    Put $out ($pe + 0x50) (B32 ($sizeImg + 0x1000))
    $hdr = $free
    Put $out $hdr ([Text.Encoding]::ASCII.GetBytes('.scrgt'))
    Put $out ($hdr + 8) (B32 0x1000); Put $out ($hdr + 12) (B32 $maxVirt)
    Put $out ($hdr + 16) (B32 0x1000); Put $out ($hdr + 20) (B32 $newRaw)
    Put $out ($hdr + 36) ([byte[]](0x40, 0x00, 0x00, 0xC0))   # data, readable, writable (0xC0000040)
    [Array]::Copy($sect, 0, $out, $newRaw, 0x1000)
    return , $out
}

$dll = Join-Path $PSScriptRoot 'escargot.dll'
if (-not (Test-Path $dll)) { throw "escargot.dll must be next to this script ($PSScriptRoot)" }

$running = Get-Process | Where-Object { $_.Path -eq $Exe }
if ($running) { throw 'Close Messenger first (also from the tray icon)' }

$src = if (Test-Path $orig) { $orig } else { $Exe }
$patched = Add-Import ([IO.File]::ReadAllBytes($src)) 'escargot.dll' 'ImportMe'
if (-not (Test-Path $orig)) { Copy-Item $Exe $orig }
[IO.File]::WriteAllBytes($Exe, $patched)
Copy-Item $dll (Join-Path $dir 'escargot.dll') -Force
# configserver: where Messenger's config comes from (the switcher's default is Escargot's own site).
$ini = "[options]`r`ntype=msn`r`nserver=$Server`r`nconfigserver=$Server`r`n"
[IO.File]::WriteAllText("$Exe-escargot.ini", $ini, [Text.Encoding]::ASCII)

Write-Host "Patched $Exe -> $Server (original kept as $(Split-Path $orig -Leaf))"
