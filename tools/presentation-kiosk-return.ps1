param(
    [Parameter(Mandatory = $true)]
    [string]$Url,
    [Parameter(Mandatory = $true)]
    [long]$SlideShowHwnd,
    [string]$ChromePath = "${env:ProgramFiles}\Google\Chrome\Application\chrome.exe"
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class KioskReturnNative {
    [DllImport("user32.dll")] public static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr handle);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr handle);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr handle, out uint processId);
    [DllImport("user32.dll", SetLastError = true)] public static extern bool PostMessage(IntPtr handle, uint message, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr handle);
}
'@

$mutex = $null
$ownsMutex = $false
try {
    $uri = $null
    if (-not [Uri]::TryCreate($Url, [UriKind]::Absolute, [ref]$uri) -or $uri.Scheme -ne 'https') {
        throw 'Use an absolute HTTPS audience link.'
    }
    if (-not (Test-Path -LiteralPath $ChromePath -PathType Leaf)) {
        throw "Chrome was not found at $ChromePath."
    }
    $slide = [IntPtr]$SlideShowHwnd
    if (-not [KioskReturnNative]::IsWindow($slide)) {
        throw 'The PowerPoint slideshow window was not found. Start the slideshow before launching the video.'
    }
    [uint32]$slideProcessId = 0
    [void][KioskReturnNative]::GetWindowThreadProcessId($slide, [ref]$slideProcessId)
    if ((Get-Process -Id $slideProcessId).ProcessName -ne 'POWERPNT') {
        throw 'The active window is not a PowerPoint slideshow. Activate the slideshow and try again.'
    }
    $mutex = New-Object System.Threading.Mutex($false, 'Local\PerformanceStudioKioskReturn')
    $ownsMutex = $mutex.WaitOne(0)
    if (-not $ownsMutex) { throw 'A Performance Studio kiosk is already running on this computer.' }
    $profile = Join-Path $env:LOCALAPPDATA 'PerformanceStudioKioskProfile'
    $arguments = '--user-data-dir="{0}" --no-first-run --disable-background-mode --new-window --kiosk "{1}"' -f $profile, $uri.AbsoluteUri
    $chrome = Start-Process -FilePath $ChromePath -ArgumentList $arguments -PassThru
    $deadline = [DateTime]::UtcNow.AddSeconds(20)
    $window = [IntPtr]::Zero
    while ([DateTime]::UtcNow -lt $deadline) {
        $chrome.Refresh()
        if ($chrome.HasExited) { throw 'The dedicated Chrome process exited before its kiosk window opened. Close any existing window using the kiosk profile and try again.' }
        if ($chrome.MainWindowHandle -ne [IntPtr]::Zero -and [KioskReturnNative]::IsWindowVisible($chrome.MainWindowHandle)) {
            $window = $chrome.MainWindowHandle
            break
        }
        Start-Sleep -Milliseconds 100
    }
    if ($window -eq [IntPtr]::Zero) { throw 'The Chrome kiosk window did not appear within 20 seconds. Close it manually if it opens later.' }

    $released = $false
    while ([KioskReturnNative]::IsWindow($window)) {
        $down = ([KioskReturnNative]::GetAsyncKeyState(0x28) -band 0x8000) -ne 0
        if (-not $down) { $released = $true }
        if ($released -and $down -and [KioskReturnNative]::GetForegroundWindow() -eq $window) {
            do {
                Start-Sleep -Milliseconds 25
                $down = ([KioskReturnNative]::GetAsyncKeyState(0x28) -band 0x8000) -ne 0
            } while ($down -and [KioskReturnNative]::IsWindow($window))
            if ([KioskReturnNative]::IsWindow($window) -and [KioskReturnNative]::GetForegroundWindow() -eq $window) {
                if (-not [KioskReturnNative]::PostMessage($window, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)) {
                    throw 'Could not close the kiosk window. Close it manually and return to PowerPoint.'
                }
                $deadline = [DateTime]::UtcNow.AddSeconds(5)
                while ([KioskReturnNative]::IsWindow($window) -and [DateTime]::UtcNow -lt $deadline) {
                    Start-Sleep -Milliseconds 50
                }
                if ([KioskReturnNative]::IsWindow($window)) { throw 'The kiosk did not close. Close it manually and return to PowerPoint.' }
                [uint32]$currentSlideProcessId = 0
                [void][KioskReturnNative]::GetWindowThreadProcessId($slide, [ref]$currentSlideProcessId)
                if (-not [KioskReturnNative]::IsWindow($slide) -or $currentSlideProcessId -ne $slideProcessId) {
                    throw 'The kiosk closed, but PowerPoint could not be brought to the front. Select the slideshow manually.'
                }
                if ([KioskReturnNative]::GetForegroundWindow() -ne $slide -and -not [KioskReturnNative]::SetForegroundWindow($slide)) {
                    throw 'The kiosk closed, but PowerPoint could not be brought to the front. Select the slideshow manually.'
                }
                break
            }
            $released = $false
        }
        Start-Sleep -Milliseconds 25
    }
} catch {
    [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, 'Presentation kiosk return', 'OK', 'Error') | Out-Null
    exit 1
} finally {
    if ($ownsMutex) { $mutex.ReleaseMutex() }
    if ($mutex) { $mutex.Dispose() }
}
