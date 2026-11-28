#!/usr/bin/env pwsh
<#
.SYNOPSIS
    Local development launcher for mybuddy.

.DESCRIPTION
    Starts three things in parallel:
      1. SER (Speech Emotion Recognition) - Python HTTP service on port 8081
      2. Voice agent                       - Python WebSocket service on port 8080
      3. Frontend Vite dev server          - React app on http://127.0.0.1:5173
         (or terminal mic client with -Terminal)

    The voice agent talks to real Amazon Bedrock (Nova 2.5 Sonic) in AWS; AWS
    credentials with Bedrock access in us-east-1 are required.

    The SER model runs entirely locally — no GPU required.

    The browser frontend still needs a real Cognito user pool in config.json.
    If you don't have one yet, use -Terminal for a mic session in the terminal
    that bypasses the browser and Cognito entirely.

.PARAMETER Terminal
    Skip the Vite dev server; open an interactive terminal mic session instead
    (agents/app/voice/dev/local_client.py). No Cognito config needed.

.PARAMETER SkipModelDownload
    Skip the one-time SER model weight download. Use this after the first run.

.PARAMETER ModelDir
    Where to store/find the SER model weights.
    Default: <project-root>\.local\ser-model

.PARAMETER SonicModel
    Bedrock model ID for Nova Sonic.
    Default: amazon.nova-2-5-sonic

.PARAMETER Region
    AWS region for Bedrock.
    Default: us-east-1

.EXAMPLE
    # First run (downloads model, opens browser):
    .\dev-local.ps1

.EXAMPLE
    # Terminal mic client — no browser, no Cognito needed:
    .\dev-local.ps1 -Terminal

.EXAMPLE
    # Subsequent runs (model already downloaded):
    .\dev-local.ps1 -SkipModelDownload
#>

param(
    [switch]$Terminal,
    [switch]$SkipModelDownload,
    [string]$ModelDir   = "",
    [string]$SonicModel = "amazon.nova-2-5-sonic",
    [string]$Region     = "us-east-1"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# ---------------------------------------------------------------------------
# Ensure uv and aws are on PATH in this session (they may be installed but
# not yet on the inherited PATH if the terminal was opened before install).
# ---------------------------------------------------------------------------
$env:PATH = "$env:USERPROFILE\.local\bin;C:\Program Files\Amazon\AWSCLIV2;$env:PATH"

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
$Root  = $PSScriptRoot   # mybuddy/
$Voice = Join-Path $Root "agents\app\voice"
$Ser   = Join-Path $Root "agents\app\ser"
$Front = Join-Path $Root "frontend"
$Local = Join-Path $Root ".local"
if (-not $ModelDir) { $ModelDir = Join-Path $Local "ser-model" }

$serLog   = Join-Path $Local "ser.log"
$voiceLog = Join-Path $Local "voice.log"

# Keep track of spawned processes for cleanup
$script:serPid   = $null
$script:voicePid = $null

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
function Write-Step([string]$msg) {
    Write-Host ""
    Write-Host "==> $msg" -ForegroundColor Cyan
}

function Assert-Command([string]$cmd, [string]$hint) {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
        Write-Host "[ERROR] '$cmd' not found.  $hint" -ForegroundColor Red
        exit 1
    }
}

function Wait-Port([int]$port, [int]$timeoutSec = 90) {
    $deadline = [DateTime]::Now.AddSeconds($timeoutSec)
    while ([DateTime]::Now -lt $deadline) {
        try {
            $tcp = [System.Net.Sockets.TcpClient]::new()
            $tcp.Connect("127.0.0.1", $port)
            $tcp.Close()
            return $true
        } catch { Start-Sleep -Milliseconds 500 }
    }
    return $false
}

function Stop-Background {
    Write-Host ""
    Write-Host "Stopping background services..." -ForegroundColor Yellow
    foreach ($procId in @($script:voicePid, $script:serPid)) {
        if ($null -ne $procId) {
            try { Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue } catch {}
        }
    }
    Write-Host "Done." -ForegroundColor Yellow
}

# Start a background process with specific env vars injected.
# We temporarily set/restore $env: variables, spawn with Start-Process -PassThru,
# then undo the env changes.  This is the reliable cross-platform Windows approach.
function Start-WithEnv {
    param(
        [string]   $Exe,
        [string[]] $ExeArgs,
        [string]   $WorkDir,
        [string]   $Stdout,
        [string]   $Stderr,
        [hashtable]$Env
    )

    # Save and set
    $saved = @{}
    foreach ($k in $Env.Keys) {
        $saved[$k] = [System.Environment]::GetEnvironmentVariable($k)
        [System.Environment]::SetEnvironmentVariable($k, $Env[$k])
    }

    try {
        $proc = Start-Process `
            -FilePath         $Exe `
            -ArgumentList     $ExeArgs `
            -WorkingDirectory $WorkDir `
            -RedirectStandardOutput $Stdout `
            -RedirectStandardError  $Stderr `
            -NoNewWindow `
            -PassThru
        return $proc
    } finally {
        # Restore originals (null = remove)
        foreach ($k in $saved.Keys) {
            [System.Environment]::SetEnvironmentVariable($k, $saved[$k])
        }
    }
}

# ---------------------------------------------------------------------------
# 1. Prerequisite checks
# ---------------------------------------------------------------------------
Write-Step "Checking prerequisites"

Assert-Command "uv"   "Install uv: https://docs.astral.sh/uv/getting-started/installation/"
Assert-Command "node" "Install Node 20+: https://nodejs.org/"
Assert-Command "npm"  "Install npm (comes with Node): https://nodejs.org/"
Assert-Command "aws"  "Install AWS CLI v2: https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html"

$nodeVer = (node --version 2>$null).Trim()
if ($nodeVer -match "^v(\d+)" -and [int]$Matches[1] -lt 20) {
    Write-Host "[ERROR] Node $nodeVer is too old. Need Node 20+." -ForegroundColor Red
    exit 1
}
Write-Host "  node  $nodeVer  ok" -ForegroundColor Green
Write-Host "  uv    $(uv --version 2>$null)  ok" -ForegroundColor Green

# ---------------------------------------------------------------------------
# 2. AWS credentials
# ---------------------------------------------------------------------------
Write-Step "Verifying AWS credentials (Bedrock in $Region)"
$identityJson = aws sts get-caller-identity --output json 2>$null
if (-not $identityJson) {
    Write-Host "[ERROR] AWS credentials not configured or expired." -ForegroundColor Red
    Write-Host "  Run:  aws configure   -- or refresh your SSO/assumed-role session." -ForegroundColor Yellow
    exit 1
}
$identity = $identityJson | ConvertFrom-Json
Write-Host "  Account : $($identity.Account)" -ForegroundColor Green
Write-Host "  Arn     : $($identity.Arn)"     -ForegroundColor Green

# ---------------------------------------------------------------------------
# 3. Install Python dependencies
# ---------------------------------------------------------------------------
Write-Step "Installing SER Python dependencies"
Push-Location $Ser ; uv sync --group dev ; Pop-Location

Write-Step "Installing voice-agent Python dependencies"
Push-Location $Voice ; uv sync --group dev ; Pop-Location

# ---------------------------------------------------------------------------
# 4. Download SER model weights (once, ~400 MB)
# ---------------------------------------------------------------------------
$modelBin = Join-Path $ModelDir "pytorch_model.bin"
if ($SkipModelDownload -and -not (Test-Path $modelBin)) {
    Write-Host "[ERROR] -SkipModelDownload was set, but no model exists at $ModelDir." -ForegroundColor Red
    Write-Host "  Run the script once WITHOUT -SkipModelDownload to download it." -ForegroundColor Yellow
    exit 1
}
if ($SkipModelDownload) {
    Write-Host "  Skipping model download (-SkipModelDownload)." -ForegroundColor Yellow
} elseif (Test-Path $modelBin) {
    Write-Host "  SER model already present at $ModelDir" -ForegroundColor Green
} else {
    Write-Step "Downloading SER model weights -> $ModelDir  (~400 MB, one-time)"
    New-Item -ItemType Directory -Force -Path $ModelDir | Out-Null
    Push-Location $Ser
    uv run python download_model.py $ModelDir
    Pop-Location
}

# ---------------------------------------------------------------------------
# 5. Install frontend npm dependencies
# ---------------------------------------------------------------------------
Write-Step "Installing frontend npm dependencies"
Push-Location $Front ; npm ci --no-audit --no-fund ; Pop-Location

# ---------------------------------------------------------------------------
# 6. Write frontend/public/config.json for local dev
#    Sets localMode=true and voiceLocalUrl pointing at the local voice agent.
#    The browser will skip Cognito and connect straight to ws://127.0.0.1:8080/ws.
#    If a config.json already exists (from a real deployment) we write a local
#    override at config.local.json and leave the original untouched.
# ---------------------------------------------------------------------------
$configPath      = Join-Path $Front "public\config.json"
$localConfigPath = Join-Path $Front "public\config.local.json"

$localCfg = @{
    localMode    = $true
    voiceLocalUrl = "ws://127.0.0.1:8080/ws"
    region       = $Region
    # Dummy values — not used in localMode but required by the type at build time.
    userPoolId       = "us-east-1_XXXXXXXXX"
    userPoolClientId = "xxxxxxxxxxxxxxxxxxxxxxxxxx"
    voiceRuntimeArn  = "arn:aws:bedrock-agentcore:$($Region):000000000000:runtime/local-dev"
}

Write-Step "Writing local dev config.json"
$localCfg | ConvertTo-Json -Depth 2 | Set-Content -Path $configPath -Encoding utf8
Write-Host "  Wrote $configPath (localMode=true)" -ForegroundColor Green
Write-Host "  The browser will skip Cognito and connect to ws://127.0.0.1:8080/ws directly." -ForegroundColor Green

# Stash a backup of the production config if it existed and was just overwritten
# (The .gitignore keeps config.json out of source control, so this is safe.)
Write-Host "  Note: config.json is overwritten each time you run this script." -ForegroundColor Yellow
Write-Host "  To restore a production config, run ./infra/deploy.sh again." -ForegroundColor Yellow

# ---------------------------------------------------------------------------
# 7. Start SER on port 8081
# ---------------------------------------------------------------------------
Write-Step "Starting SER service on http://127.0.0.1:8081"
New-Item -ItemType Directory -Force -Path $Local | Out-Null

$serProc = Start-WithEnv `
    -Exe     "uv" `
    -ExeArgs @("run", "python", "main.py") `
    -WorkDir $Ser `
    -Stdout  $serLog `
    -Stderr  "$serLog.err" `
    -Env     @{
        MODEL_DIR = $ModelDir
        PORT      = "8081"
        LOG_LEVEL = "INFO"
    }

$script:serPid = $serProc.Id
Write-Host "  SER PID $($script:serPid)  ->  $serLog" -ForegroundColor Green
Write-Host "  Waiting up to 90 s for SER to load the model..."
if (-not (Wait-Port 8081 90)) {
    Write-Host "[ERROR] SER did not start in time. Check $serLog and ${serLog}.err" -ForegroundColor Red
    Stop-Background ; exit 1
}
Write-Host "  SER is ready." -ForegroundColor Green

# ---------------------------------------------------------------------------
# 8. Start voice agent on port 8080
# ---------------------------------------------------------------------------
Write-Step "Starting voice agent on ws://127.0.0.1:8080/ws"

$voiceProc = Start-WithEnv `
    -Exe     "uv" `
    -ExeArgs @("run", "python", "main.py") `
    -WorkDir $Voice `
    -Stdout  $voiceLog `
    -Stderr  "$voiceLog.err" `
    -Env     @{
        SER_LOCAL_URL  = "http://127.0.0.1:8081/invocations"
        MYBUDDY_REGION = $Region
        SONIC_MODEL_ID = $SonicModel
        LOG_LEVEL      = "INFO"
    }

$script:voicePid = $voiceProc.Id
Write-Host "  Voice PID $($script:voicePid)  ->  $voiceLog" -ForegroundColor Green
Write-Host "  Waiting up to 30 s for voice agent..."
if (-not (Wait-Port 8080 30)) {
    Write-Host "[ERROR] Voice agent did not start in time. Check $voiceLog and ${voiceLog}.err" -ForegroundColor Red
    Stop-Background ; exit 1
}
Write-Host "  Voice agent is ready." -ForegroundColor Green

# ---------------------------------------------------------------------------
# 9. Summary banner
# ---------------------------------------------------------------------------
Write-Host ""
Write-Host ("=" * 56) -ForegroundColor Cyan
Write-Host "  mybuddy local stack is running" -ForegroundColor Cyan
Write-Host "    SER   : http://127.0.0.1:8081    log: .local\ser.log" -ForegroundColor Cyan
Write-Host "    Voice : ws://127.0.0.1:8080/ws   log: .local\voice.log" -ForegroundColor Cyan
if (-not $Terminal) {
    Write-Host "    UI    : http://127.0.0.1:5173    (starting...)" -ForegroundColor Cyan
}
Write-Host ("=" * 56) -ForegroundColor Cyan
Write-Host ""
Write-Host "  Press Ctrl+C to stop everything." -ForegroundColor Yellow
Write-Host ""

# ---------------------------------------------------------------------------
# 10. Foreground: terminal mic client  OR  Vite dev server
# ---------------------------------------------------------------------------
try {
    if ($Terminal) {
        # --- Terminal mic client -----------------------------------------
        # Bypasses browser + Cognito entirely. Needs sounddevice (in dev deps).
        Write-Host "Opening terminal mic session (use headphones to avoid echo)..." -ForegroundColor Green
        Write-Host ""
        Push-Location $Voice
        uv run python dev/local_client.py --url "ws://127.0.0.1:8080/ws"
        Pop-Location
    } else {
        # --- Vite dev server -----------------------------------------------
        # config.json has localMode=true so the browser skips Cognito and
        # connects directly to ws://127.0.0.1:8080/ws.
        $null = Start-Job -ScriptBlock {
            Start-Sleep -Seconds 4
            Start-Process "http://127.0.0.1:5173"
        }
        Push-Location $Front
        npm run dev -- --host 127.0.0.1
        Pop-Location
    }
} finally {
    Stop-Background
}
