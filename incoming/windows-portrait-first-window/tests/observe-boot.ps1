# Start this observer in Windows PowerShell before starting one test instance
# from the given installation with "modavd start <index> --window". Leave
# the window untouched and the guest on the launcher during the observation.
param(
    [Parameter(Mandatory)][string]$Root,
    [Parameter(Mandatory)][ValidateSet('portrait', 'landscape')][string]$Orientation,
    [ValidateRange(1, 300)][int]$Seconds = 30
)

$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath (Join-Path $Root 'sdk\emulator\qemu\windows-x86_64\qemu-system-x86_64.exe')).Path
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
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
Write-Output "First frame $first"
$checkedBar = $false
do {
    $frame = $window.Current.BoundingRectangle
    if ($frame.IsEmpty -or $frame.Width -eq $frame.Height -or
        ($frame.Width -lt $frame.Height) -ne ($Orientation -eq 'portrait')) {
        throw "Unexpected shape at $($timer.Elapsed) - $frame"
    }
    if ($frame.Size -ne $first.Size) {
        throw "Frame resized at $($timer.Elapsed) - $frame"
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
            $checkedBar = $true
        }
    }
    Start-Sleep -Milliseconds 25
} while ($timer.Elapsed.TotalSeconds -lt $Seconds)
if (!$checkedBar) { throw 'Title bar not found' }
Write-Output "Last frame $frame"
