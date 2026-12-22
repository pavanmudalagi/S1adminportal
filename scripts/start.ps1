# One-click launcher for the s1am web UI on Windows. Run it through scripts\start.bat (or "Start s1am.bat").
# Usage: scripts\start.bat [--port PORT] [--no-browser] [--features agents,churn|all]
#
# First run on a new PC: finds Python 3.11+ (the py launcher, python on PATH, or a per-user install), and if there is
# none offers to install Python 3.12 for this user with winget (no administrator rights needed). Then it creates
# .venv, installs the tested packages from requirements.lock and opens the browser. Later runs start straight away.
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo
$PassOn = $args

function Say($msg) { Write-Host "  $msg" }
function Fail($msg) { Write-Host ""; Write-Host "  $msg" -ForegroundColor Red; Write-Host ""; exit 1 }

$Check = "import ssl, sys; sys.exit(0 if sys.version_info >= (3, 11) and 'OpenSSL' in ssl.OPENSSL_VERSION else 1)"
function Test-Python([string[]]$cmd) {
    try {
        $exe = $cmd[0]; $rest = @($cmd | Select-Object -Skip 1)
        & $exe @rest -c $Check 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

function Find-Python {
    $cands = @()
    if (Get-Command py -ErrorAction SilentlyContinue) { $cands += ,@("py", "-3.13"); $cands += ,@("py", "-3.12"); $cands += ,@("py", "-3.11") }
    $onPath = Get-Command python -ErrorAction SilentlyContinue
    # The "python" in WindowsApps is only a shortcut to the Microsoft Store, not a real Python.
    if ($onPath -and $onPath.Source -notlike "*\WindowsApps\*") { $cands += ,@($onPath.Source) }
    foreach ($v in "313", "312", "311") {
        foreach ($root in "$env:LOCALAPPDATA\Programs\Python", "$env:ProgramFiles", "${env:ProgramFiles(x86)}") {
            $p = Join-Path $root "Python$v\python.exe"
            if ($root -and (Test-Path $p)) { $cands += ,@($p) }
        }
    }
    foreach ($c in $cands) { if (Test-Python $c) { return ,$c } }
    return $null
}

function Install-Python {
    Write-Host ""
    Say "s1am needs Python 3.11 or newer, and none was found on this PC."
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Say "It can install Python 3.12 for your user account with winget (Windows Package Manager)."
        Say "No administrator rights are needed. Source: the official Python.Python.3.12 package."
        $answer = Read-Host "  Install Python 3.12 now? [Y/n]"
        if ($answer -and $answer -notmatch '^[Yy]') { Fail "Not installed. Install Python 3.12 from https://www.python.org/downloads/windows/ and run start.bat again." }
        winget install --exact --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -ne 0) { Fail "winget could not install Python (code $LASTEXITCODE). Install it from https://www.python.org/downloads/windows/ and run start.bat again." }
        Say "Python 3.12 installed."
    } else {
        Say "Opening the python.org download page. Install Python 3.12 (64-bit), then run start.bat again."
        Start-Process "https://www.python.org/downloads/windows/"
        Fail "Waiting for Python to be installed."
    }
}

# -- Python --
$VPy = Join-Path $Repo ".venv\Scripts\python.exe"
if ((Test-Path $VPy) -and -not (Test-Python @($VPy))) {
    $old = ".venv-old-" + (Get-Date -Format "yyyyMMddHHmmss")
    Say "The existing .venv uses a Python that s1am cannot use; moving it to $old and building a new one."
    Rename-Item ".venv" $old
}
if (-not (Test-Path $VPy)) {
    $py = Find-Python
    if (-not $py) { Install-Python; $py = Find-Python }
    if (-not $py) { Fail "Python is still not found. Close this window, open a new one and run start.bat again." }
    Say "Creating .venv with $($py -join ' ') ..."
    $exe = $py[0]; $rest = @($py | Select-Object -Skip 1)
    & $exe @rest -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $VPy)) { Fail "Could not create .venv." }
}

# -- Python path (src layout) --
$env:PYTHONPATH = (Join-Path $Repo "src") + $(if ($env:PYTHONPATH) { ";" + $env:PYTHONPATH } else { "" })

# -- Dependencies --
& $VPy -c "import flask, requests, openpyxl, pptx, simple_salesforce, msal" 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Say "Installing the packages s1am uses (first run only, about a minute) ..."
    & $VPy -m pip install -q --disable-pip-version-check -r requirements.lock
    if ($LASTEXITCODE -ne 0) { & $VPy -m pip install -q --disable-pip-version-check -r requirements.txt }
    if ($LASTEXITCODE -ne 0) { Fail "Installing the packages failed. Check the internet connection (or proxy) and run start.bat again." }
}

# -- Launch --
Write-Host ""
Write-Host "  s1am  --  SentinelOne Account Manager"
Write-Host ""
& $VPy run_web.py @PassOn
exit $LASTEXITCODE
