# Stop the s1am web UI started from this folder (Windows). Run it through scripts\stop.bat.
# Usage: scripts\stop.bat [--port PORT] [--force]
#   --port PORT  stop only the server listening on PORT
#   --force      stop even while a usage or churn sync is running (the sync runs again next time)
#
# On Windows .venv\Scripts\python.exe starts the real interpreter as a child process, and live reload adds another
# level, so this works on process trees: it finds the top run_web.py process of this folder and stops its whole tree.
$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Split-Path -Parent $PSScriptRoot)).Path
$Port = $null; $Force = $false
for ($i = 0; $i -lt $args.Count; $i++) {
    switch ($args[$i]) {
        "--port"  { $Port = [int]$args[$i + 1]; $i++ }
        "--force" { $Force = $true }
        default   { Write-Host "Unknown argument: $($args[$i])"; exit 2 }
    }
}

$procs = @(Get-CimInstance Win32_Process)
$byId = @{}; foreach ($p in $procs) { $byId[[int]$p.ProcessId] = $p }
$mine = @{}
foreach ($p in $procs) {
    if ($p.CommandLine -match "run_web\.py" -and $p.ExecutablePath -and $p.ExecutablePath.StartsWith($Repo, [StringComparison]::OrdinalIgnoreCase)) { $mine[[int]$p.ProcessId] = $true }
}
function Get-Root([int]$id) {
    # The highest run_web.py process of this folder above (or at) $id.
    $root = $null; $seen = @{}
    while ($byId.ContainsKey($id) -and -not $seen.ContainsKey($id)) {
        $seen[$id] = $true
        if ($mine.ContainsKey($id)) { $root = $id }
        $id = [int]$byId[$id].ParentProcessId
    }
    return $root
}
$roots = @($mine.Keys | ForEach-Object { Get-Root $_ } | Sort-Object -Unique)
if (-not $roots) { Write-Host "s1am web UI is not running from $Repo."; exit 0 }

# Which ports each tree listens on.
$listen = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue)
$portsOf = @{}
foreach ($c in $listen) {
    $r = Get-Root ([int]$c.OwningProcess)
    if ($r) { $portsOf[$r] = @($portsOf[$r]) + [int]$c.LocalPort | Where-Object { $_ } | Sort-Object -Unique }
}
if ($Port) {
    $roots = @($roots | Where-Object { $portsOf[$_] -contains $Port })
    if (-not $roots) { Write-Host "No s1am web UI from this folder is listening on port $Port."; exit 0 }
}
$ports = @($roots | ForEach-Object { $portsOf[$_] } | Where-Object { $_ } | Sort-Object -Unique)

if (-not $Force) {
    foreach ($p in $ports) {
        foreach ($kind in "usage", "churn") {
            try {
                $s = Invoke-RestMethod -Uri "http://127.0.0.1:$p/api/$kind/sync-status" -TimeoutSec 3
                if ($s.running) { Write-Host "A $kind sync is running. Wait for it to finish, or stop anyway with: scripts\stop.bat --force"; exit 1 }
            } catch {}
        }
    }
}
foreach ($p in $ports) { Write-Host "Stopping s1am web UI on http://127.0.0.1:$p" }
# /T stops the whole tree: the interpreter, the reloaded server and any command the UI started.
foreach ($id in $roots) { & taskkill /PID $id /T /F 2>$null | Out-Null }
Write-Host "Stopped."
