# Start this observer in Windows PowerShell before starting one test instance
# from the given installation with "modavd start <index> --window". Leave the
# guest on the launcher. WorkArea is the expected monitor's x,y,width,height
# in UI Automation pixels. With -ScaleShortcuts, press Ctrl+Down then Ctrl+Up
# during the wide boot animation. Multiple steps down are fine.
param(
    [Parameter(Mandatory)][string]$Root,
    [Parameter(Mandatory)][ValidateSet('portrait', 'landscape')][string]$Orientation,
    [ValidateRange(1, 300)][int]$Seconds = 30,
    [string]$WorkArea,
    [switch]$ScaleShortcuts,
    [switch]$CheckBootFit
)

$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath (Join-Path $Root 'sdk\emulator\qemu\windows-x86_64\qemu-system-x86_64.exe')).Path
Add-Type -AssemblyName WindowsBase
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
if ($WorkArea) { $work = [Windows.Rect]::Parse($WorkArea) }
if ($CheckBootFit) {
    # Compare both Win32 rectangles in the same coordinate system. The
    # native Gfxstream window may be clipped by its parent on a small screen.
    Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class BootSurface {
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string cls, string name);
    [DllImport("user32.dll")]
    static extern bool GetWindowRect(IntPtr hwnd, out Rect rect);
    struct Rect { public int left, top, right, bottom; }
    public static bool Fits(IntPtr hwnd) {
        IntPtr child = FindWindowEx(hwnd, IntPtr.Zero, "subWin", null);
        Rect frame, image;
        if (child == IntPtr.Zero || !GetWindowRect(hwnd, out frame) ||
                !GetWindowRect(child, out image)) return false;
        int w = image.right - image.left, h = image.bottom - image.top;
        return w > h && h > 0 && image.left >= frame.left && image.right <= frame.right &&
               image.top >= frame.top && image.bottom <= frame.bottom;
    }
}
'@
}
$element = [Windows.Automation.AutomationElement]
$buttons = [Windows.Automation.PropertyCondition]::new(
    $element::ControlTypeProperty, [Windows.Automation.ControlType]::Button)

function Get-TestWindowProcess {
    Get-Process -Name qemu-system-x86_64 -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -eq $exe }
}

if (Get-TestWindowProcess) { throw 'Start with the test instance stopped' }
Write-Output 'Waiting for window'
$timer = [Diagnostics.Stopwatch]::StartNew()
do {
    if ($timer.Elapsed.TotalSeconds -gt 120) { throw 'No test window' }
    Start-Sleep -Milliseconds 20
    $process = Get-TestWindowProcess
} until ($process -and $process.MainWindowHandle -ne [IntPtr]::Zero)

$window = $element::FromHandle($process.MainWindowHandle)
$timer.Restart()
$first = $window.Current.BoundingRectangle
$expected = $first.Size
Write-Output "First frame $first"
$checkedBar = $false
$checkedFit = $false
$smaller = $null
$larger = $null
do {
    $frame = $window.Current.BoundingRectangle
    if ($frame.IsEmpty -or $frame.Width -eq $frame.Height -or
        ($frame.Width -lt $frame.Height) -ne ($Orientation -eq 'portrait')) {
        throw "Unexpected shape at $($timer.Elapsed) - $frame"
    }
    if ($WorkArea -and !$work.Contains($frame)) {
        throw "Frame outside expected work area $work - $frame"
    }
    if ($ScaleShortcuts -and $checkedBar) {
        $height = ($first.Height - $barHeight) * $frame.Width / $first.Width
        if ([Math]::Abs($frame.Height - $barHeight - $height) -gt 4) {
            throw "Window lost its aspect ratio during keyboard scaling - $frame"
        }
    }
    if ($ScaleShortcuts -and !$larger) {
        if ($frame.Width -lt $expected.Width -and $frame.Height -lt $expected.Height) {
            $smaller = $frame
            $expected = $smaller.Size
            Write-Output "After Ctrl+Down $frame"
        } elseif ($smaller -and $frame.Width -gt $smaller.Width -and $frame.Height -gt $smaller.Height) {
            $larger = $frame
            $expected = $larger.Size
            Write-Output "After Ctrl+Up $frame"
        }
    } elseif ($frame.Size -ne $expected) {
        throw "Frame resized at $($timer.Elapsed) - $frame"
    }
    if ($CheckBootFit -and !$checkedFit -and $timer.Elapsed.TotalSeconds -ge 2) {
        $checkedFit = [BootSurface]::Fits($process.MainWindowHandle)
    }
    if (!$checkedBar) {
        $row = @($window.FindAll([Windows.Automation.TreeScope]::Descendants, $buttons) |
            ForEach-Object { $_.Current.BoundingRectangle } |
            Where-Object { !$_.IsEmpty -and $_.Top -lt $frame.Top + 60 })
        # Windows can place the frame between querying it and the buttons.
        if ($row.Count -ge 3 -and $window.Current.BoundingRectangle -eq $frame) {
            foreach ($button in $row) {
                if (!$frame.Contains($button)) { throw "Button outside frame - $button" }
            }
            $barHeight = $row[0].Height
            $checkedBar = $true
        }
    }
    Start-Sleep -Milliseconds 25
} while ($timer.Elapsed.TotalSeconds -lt $Seconds)
if (!$checkedBar) { throw 'Title bar not found' }
if ($CheckBootFit -and !$checkedFit) { throw 'No wide boot surface fitting inside the window' }
if ($ScaleShortcuts -and !$larger) { throw 'Missing boot shortcut resize' }
Write-Output "Last frame $frame"
