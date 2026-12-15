<#
.SYNOPSIS
  One-click demo video: installs what is needed, starts the terminal, records demo.mp4, stops the terminal.

.DESCRIPTION
  Double-click scripts\demo\RECORD_DEMO.bat (Windows), or run:
      powershell -ExecutionPolicy Bypass -File scripts\demo\record_demo.ps1
  The video, subtitles and narration log are written to demo-output\ in the repository folder.

.EXAMPLE
  .\scripts\demo\record_demo.ps1 -WalletClip C:\Users\me\Videos\phantom.mp4
.EXAMPLE
  .\scripts\demo\record_demo.ps1 -Url https://your-app.vercel.app -Rate +15%
#>
param(
    [string]$WalletClip = "",          # your own screen recording of the Phantom signing (optional)
    [string]$Url = "",                 # record a deployed app instead of starting one locally
    [int]$Port = 8000,
    [string]$Rate = "+10%",            # speech rate; raise it if the video runs over 3:00
    [string]$Voice = "en-US-AndrewNeural",
    [string]$Order = "trading",
    [string]$BrowserPath = "",         # defaults to your installed Chrome or Edge
    [switch]$Headed,                   # watch the browser while it records
    [switch]$SkipInstall,              # skip pip / ffmpeg checks on later runs
    [switch]$Silent                    # dry run without a voice
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Root
$OnWindows = ($env:OS -eq "Windows_NT")
$OutDir = Join-Path $Root "demo-output"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

function Step($msg) { Write-Host ""; Write-Host "==> $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host ""; Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

# ---------------------------------------------------------------- 1. Python 3.10+
Step "Checking Python"
$py = $null; $pyArgs = @(); $ver = $null
foreach ($cand in @("py -3", "python", "python3")) {
    $parts = $cand -split " "
    $exe = $parts[0]
    $extra = @(); if ($parts.Count -gt 1) { $extra = $parts[1..($parts.Count - 1)] }
    if (Get-Command $exe -ErrorAction SilentlyContinue) {
        $v = & $exe @extra -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and $v -and ([version]$v -ge [version]"3.10")) { $py = $exe; $pyArgs = $extra; $ver = $v; break }
    }
}
if (-not $py) { Fail "Python 3.10 or newer is required. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH') and run this again." }
Write-Host "Python $ver"

$venvPy = if ($OnWindows) { Join-Path $Root ".venv\Scripts\python.exe" } else { Join-Path $Root ".venv/bin/python" }
if (-not (Test-Path $venvPy)) {
    Step "Creating virtual environment .venv"
    & $py @pyArgs -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create .venv" }
}

# ---------------------------------------------------------------- 2. Python packages
if (-not $SkipInstall) {
    Step "Installing Python packages (app + recorder)"
    & $venvPy -m pip install --disable-pip-version-check -q -r requirements.txt -r scripts/demo/requirements-demo.txt
    if ($LASTEXITCODE -ne 0) { Fail "pip install failed (check your internet connection)" }
}

# ---------------------------------------------------------------- 3. Browser
if (-not $BrowserPath) {
    $candidates = @(
        "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
        "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
        "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe",
        "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
        "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"
    )
    foreach ($c in $candidates) { if ($c -and (Test-Path $c)) { $BrowserPath = $c; break } }
}
if ($BrowserPath) {
    Write-Host "Browser: $BrowserPath"
    if (-not $SkipInstall) {
        # Playwright records video with its own small ffmpeg build, even when it drives your Chrome.
        & $venvPy -m playwright install ffmpeg
        if ($LASTEXITCODE -ne 0) { Write-Host "Warning: 'playwright install ffmpeg' failed; recording may not start." -ForegroundColor Yellow }
    }
} elseif (-not $SkipInstall) {
    Step "No Chrome or Edge found: downloading Playwright's Chromium (about 150 MB)"
    & $venvPy -m playwright install chromium
    if ($LASTEXITCODE -ne 0) { Fail "playwright install chromium failed" }
}

# ---------------------------------------------------------------- 4. ffmpeg
function Refresh-Path {
    if ($OnWindows) {
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    }
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or -not (Get-Command ffprobe -ErrorAction SilentlyContinue)) {
    if ($OnWindows -and (Get-Command winget -ErrorAction SilentlyContinue) -and -not $SkipInstall) {
        Step "Installing ffmpeg with winget (Gyan.FFmpeg)"
        winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
        Refresh-Path
    }
    if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
        Fail "ffmpeg is not on PATH. Windows: winget install Gyan.FFmpeg, then open a NEW terminal and run this again. macOS: brew install ffmpeg."
    }
}
Write-Host "ffmpeg: $((Get-Command ffmpeg).Source)"

# ---------------------------------------------------------------- 5. .env (optional key)
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }
$envText = Get-Content ".env" -Raw
if ($envText -notmatch "(?m)^\s*COINGECKO_API_KEY\s*=\s*\S+") {
    Write-Host ""
    Write-Host "Tip: no COINGECKO_API_KEY in .env. The recording works without one, but the free tier can rate-limit" -ForegroundColor Yellow
    Write-Host "     the predictor and history scenes. Paste your CoinGecko Analyst/Demo key into .env for a clean run." -ForegroundColor Yellow
}

# ---------------------------------------------------------------- 6. Start the terminal
$server = $null
function Test-Health($base) {
    try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 "$base/api/health"; return $r.StatusCode -eq 200 } catch { return $false }
}

if ($Url) {
    $base = $Url.TrimEnd("/")
    Step "Recording the deployed app at $base"
    if (-not (Test-Health $base)) { Fail "$base/api/health did not answer" }
} else {
    $base = "http://127.0.0.1:$Port"
    if (Test-Health $base) {
        Step "A terminal is already running at $base, using it"
    } else {
        Step "Starting the terminal at $base"
        $log = Join-Path $OutDir "server.log"
        $server = Start-Process -FilePath $venvPy -ArgumentList @("-m", "uvicorn", "api.index:app", "--host", "127.0.0.1", "--port", "$Port") `
            -WorkingDirectory $Root -RedirectStandardOutput $log -RedirectStandardError "$log.err" -PassThru -WindowStyle Hidden
        $ok = $false
        for ($i = 0; $i -lt 60; $i++) { Start-Sleep -Seconds 1; if (Test-Health $base) { $ok = $true; break } }
        if (-not $ok) { Fail "The terminal did not start. See $log.err" }
    }
}

try {
    # Warm the caches so every scene has data when the camera arrives.
    Step "Loading live data (spreads, edges, predictor); this can take a minute"
    foreach ($path in @("/api/spreads", "/api/priority-fees", "/api/arbitrage?usdc=2500&hedge_cost_bps=10", "/api/predictor")) {
        try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 120 "$base$path" | Out-Null; Write-Host "  ok $path" }
        catch { Write-Host "  slow or failed: $path (the recorder waits again)" -ForegroundColor Yellow }
    }

    # ------------------------------------------------------------ 7. Record
    Step "Recording (about 5-7 minutes; do not use the browser window)"
    $recArgs = @("scripts/demo/record_demo.py", "--url", $base, "--out", $OutDir, "--rate", $Rate, "--voice", $Voice, "--order", $Order)
    if ($BrowserPath) { $recArgs += @("--browser-path", $BrowserPath) }
    if ($WalletClip) {
        if (-not (Test-Path $WalletClip)) { Fail "Wallet clip not found: $WalletClip" }
        $recArgs += @("--wallet-clip", (Resolve-Path $WalletClip).Path)
    }
    if ($Headed) { $recArgs += "--headed" }
    if ($Silent) { $recArgs += @("--tts", "silent") }
    & $venvPy @recArgs
    if ($LASTEXITCODE -ne 0) { Fail "The recorder stopped with an error (see the messages above)." }
}
finally {
    if ($server -and -not $server.HasExited) {
        Write-Host ""
        Write-Host "Stopping the terminal"
        Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
    }
}

$video = Join-Path $OutDir "demo.mp4"
Write-Host ""
Write-Host "Done: $video" -ForegroundColor Green
Write-Host "      subtitles: $(Join-Path $OutDir 'demo.srt')   numbers read: $(Join-Path $OutDir 'narration.json')"
if ($OnWindows -and (Test-Path $video)) { Start-Process explorer.exe "/select,`"$video`"" }
