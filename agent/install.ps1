# Installs the Pehrio connector on Windows 10/11. Start it by double-clicking install.cmd.
param([string]$Server, [string]$Key, [switch]$NoPair)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$who = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $who.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Start install.cmd instead: it asks Windows for permission."
}

function Run([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe $($Arguments[0]) failed with code $LASTEXITCODE" }
}

# The AI runtime has no build for the very newest Python yet, so only versions known to work are taken.
$check = "import sys; print(sys.executable if (3, 11) <= sys.version_info[:2] <= (3, 13) else '')"

function Find-Python {
    $tries = @(@("py", "-3.13"), @("py", "-3.12"), @("py", "-3.11"), @("python"), @("$env:ProgramFiles\Python312\python.exe"))
    foreach ($try in $tries) {
        if (-not (Get-Command $try[0] -ErrorAction SilentlyContinue)) { continue }
        $options = @($try | Select-Object -Skip 1) + @("-c", $check)
        # A version that is not installed writes to the error stream, which must not end the script.
        $ErrorActionPreference = "SilentlyContinue"
        $path = & $try[0] @options 2>$null
        $ErrorActionPreference = "Stop"
        if ($path) { return "$path".Trim() }
    }
    return $null
}

$python = Find-Python
if (-not $python) {
    Write-Host "Installing Python 3.12..."
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Install Python 3.12 from https://www.python.org/downloads/ for all users, then start this again."
    }
    winget install --id Python.Python.3.12 --exact --scope machine --silent --accept-package-agreements --accept-source-agreements
    $python = Find-Python
    if (-not $python) { throw "Python was installed. Restart the computer, then start this again." }
}

$data = Join-Path $env:ProgramData "Pehrio"
$app = Join-Path $data "app"
$env:PEHRIO_HOME = $data
New-Item -ItemType Directory -Force -Path $data | Out-Null
# Camera passwords are kept here: only Windows itself and administrators may read them.
Run "icacls" @($data, "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F", "/Q")

$task = "Pehrio connector"
Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Stop-ScheduledTask

Write-Host "Installing (this downloads about 400 MB the first time)..."
Run $python @("-m", "venv", $app)
$venv = Join-Path $app "Scripts\python.exe"
Run $venv @("-m", "pip", "install", "--quiet", "--upgrade", "pip")
Run $venv @("-m", "pip", "install", "--quiet", $PSScriptRoot)
Run $venv @("-m", "pehrio_agent", "models")

if (-not $NoPair) {
    $pair = @("-m", "pehrio_agent", "pair")
    if ($Server) { $pair += @("--server", $Server) }
    if ($Key) { $pair += @("--key", $Key) }
    if ($Key -or -not (Test-Path (Join-Path $data "credentials.json"))) { Run $venv $pair }
}

$action = New-ScheduledTaskAction -Execute $venv -Argument "-m pehrio_agent run" -WorkingDirectory $data
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings -User "SYSTEM" -RunLevel Highest -Force | Out-Null
if (-not $NoPair) { Start-ScheduledTask -TaskName $task }

Write-Host ""
if ($NoPair) { Write-Host "Installed, but not paired yet." } else { Write-Host "Done. The connector is running and starts with this computer." -ForegroundColor Green }
Write-Host "Set the computer to never sleep: Settings > System > Power."
Write-Host "Log: $data\connector.log"
