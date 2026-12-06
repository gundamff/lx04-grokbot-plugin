<#
.SYNOPSIS
  Start the LX04 OneBot v11 -> Grok Bot webhook bridge on Windows (no hardcoded secrets).

.DESCRIPTION
  Runs python/onebot_grokbot_bridge.py on parallel ports (default OneBot WS :6201,
  local reply HTTP :6202) so an existing AstrBot reverse-WS (often :6200) is untouched.
  Reads secrets from gitignored config/secrets.local.json or environment variables:
    LX04_GROKBOT_WEBHOOK_URL
    LX04_GROKBOT_WEBHOOK_KEY
    LX04_ONEBOT_ACCESS_TOKEN (optional)
    LX04_BRIDGE_REPLY_TOKEN (optional)
    LX04_SPEAKER_APK_BASE_URL (optional)

.EXAMPLE
  .\scripts\start_bridge.ps1
  .\scripts\start_bridge.ps1 -Mode stub -VerboseLog
#>
[CmdletBinding()]
param(
    [string]$BindHost = "0.0.0.0",
    [int]$Port = 6201,
    [string]$ReplyHost = "127.0.0.1",
    [int]$ReplyPort = 6202,
    [ValidateSet("auto", "webhook", "stub")]
    [string]$Mode = "auto",
    [double]$Timeout = 90,
    [string]$SecretsPath = "",
    [switch]$VerboseLog
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
if (-not $SecretsPath) {
    $SecretsPath = Join-Path $RepoRoot "config\secrets.local.json"
}

$PythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PythonCmd) {
    $PythonCmd = Get-Command py -ErrorAction SilentlyContinue
}
if (-not $PythonCmd) {
    Write-Error "Python 3 not found in PATH. Install Python 3.11+ and retry."
    exit 1
}

if (-not (Test-Path $SecretsPath)) {
    Write-Host "[info] $SecretsPath not found." -ForegroundColor Yellow
    Write-Host "[info] Bridge will start in stub mode unless LX04_GROKBOT_WEBHOOK_URL & LX04_GROKBOT_WEBHOOK_KEY env vars are set." -ForegroundColor Yellow
    Write-Host "[info] Copy config\secrets.example.json -> config\secrets.local.json and fill your Grok Bot webhook URL/key." -ForegroundColor Yellow
}

$BridgeScript = Join-Path $RepoRoot "python\onebot_grokbot_bridge.py"
$ArgsList = @(
    $BridgeScript,
    "--host", $BindHost,
    "--port", "$Port",
    "--reply-host", $ReplyHost,
    "--reply-port", "$ReplyPort",
    "--mode", $Mode,
    "--timeout", "$Timeout",
    "--secrets", $SecretsPath,
    "--runtime-dir", (Join-Path $RepoRoot "runtime")
)
if ($VerboseLog) {
    $ArgsList += "-v"
}

Write-Host "[info] Starting LX04 Grok Bot OneBot bridge on ws://${BindHost}:${Port}/ws (reply HTTP http://${ReplyHost}:${ReplyPort}/v1/reply)" -ForegroundColor Cyan
Write-Host "[info] AstrBot default port 6200 is untouched. Press Ctrl+C to stop." -ForegroundColor Cyan

Push-Location $RepoRoot
try {
    & $PythonCmd.Source @ArgsList
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
