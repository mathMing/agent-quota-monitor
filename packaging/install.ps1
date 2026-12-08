$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir
$InstallHome = Join-Path $env:LOCALAPPDATA "AgentQuotaMonitor"
$VenvDir = Join-Path $InstallHome "venv"

New-Item -ItemType Directory -Force -Path $InstallHome | Out-Null

Write-Host "[1/3] Creating isolated Python environment in $VenvDir ..."
if (Get-Command uv -ErrorAction SilentlyContinue) {
    uv venv --clear $VenvDir
    try {
        uv pip install --python (Join-Path $VenvDir "Scripts\python.exe") "${ProjectDir}[desktop]"
    } catch {
        uv pip install --python (Join-Path $VenvDir "Scripts\python.exe") $ProjectDir
    }
} else {
    python -m venv --clear $VenvDir
    $PipExe = Join-Path $VenvDir "Scripts\pip.exe"
    & $PipExe install --upgrade pip
    try {
        & $PipExe install "${ProjectDir}[desktop]"
    } catch {
        & $PipExe install $ProjectDir
    }
}

Write-Host "[2/3] Adding Scripts folder to User PATH and creating Start Menu shortcut ..."
$ScriptsDir = Join-Path $VenvDir "Scripts"
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($UserPath -notlike "*$ScriptsDir*") {
    [Environment]::SetEnvironmentVariable("Path", "$UserPath;$ScriptsDir", "User")
}

$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$ShortcutPath = Join-Path $StartMenu "Agent Quota Monitor.lnk"
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$DesktopExe = Join-Path $ScriptsDir "agent-quota-monitor-desktop.exe"
if (Test-Path $DesktopExe) {
    $Shortcut.TargetPath = $DesktopExe
} else {
    $Shortcut.TargetPath = Join-Path $ScriptsDir "agent-quota-monitor.exe"
}
$Shortcut.IconLocation = Join-Path $ProjectDir "assets\icon.ico"
$Shortcut.Save()

Write-Host "[3/3] Installed! Launch from Start Menu or run: agent-quota-monitor"
