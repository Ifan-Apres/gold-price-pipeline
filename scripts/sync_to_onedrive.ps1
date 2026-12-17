param(
    [string]$RepoPath = "d:\MagangHUB\Harga emas",
    [string]$OneDrivePath = "C:\Users\acer\OneDrive\Gold-Price-Pipeline",
    [string]$LogPath = "d:\MagangHUB\Harga emas\data\sync_onedrive.log"
)

$ErrorActionPreference = "Stop"

$logDir = Split-Path -Parent $LogPath
if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
}

function Write-SyncLog {
    param([string]$Message)
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$ts] $Message"
    Add-Content -Path $LogPath -Value $line -Encoding UTF8
    Write-Host $line
}

Write-SyncLog "=== Starting GitHub -> OneDrive sync ==="

Push-Location $RepoPath
try {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"

    $dirty = (git status --porcelain 2>&1) | Out-String
    if ([string]::IsNullOrWhiteSpace($dirty)) {
        $pullOut = (git -c http.sslBackend=openssl pull --rebase origin main 2>&1) | Out-String
        $pullRc = $LASTEXITCODE
        Write-SyncLog ("git pull exit=$pullRc | " + ($pullOut.Trim() -replace "\r?\n", " ; "))
        if ($pullRc -ne 0) {
            $ErrorActionPreference = $prevEap
            Write-SyncLog "ERROR: git pull failed with exit code $pullRc"
            exit $pullRc
        }
    } else {
        Write-SyncLog "WARNING: Working tree has uncommitted changes; skipping git pull to preserve local edits."
    }

    if (-not (Test-Path $OneDrivePath)) {
        New-Item -ItemType Directory -Force -Path $OneDrivePath | Out-Null
    }

    $roboOut = (robocopy $RepoPath $OneDrivePath /MIR /XD .git __pycache__ .pytest_cache .venv venv /XF *.pyc *.pyo .env *.tmp *.log /NFL /NDL /NP /R:3 /W:5 2>&1) | Out-String
    $roboRc = $LASTEXITCODE
    $ErrorActionPreference = $prevEap

    Write-SyncLog "OK robocopy_exit=$roboRc target='$OneDrivePath'"
    if ($roboRc -ge 8) {
        Write-SyncLog ("ERROR: robocopy failed (exit=$roboRc): " + ($roboOut.Trim() -replace "\r?\n", " ; "))
        exit $roboRc
    }
} finally {
    Pop-Location
}

Write-SyncLog "=== Sync completed successfully ==="
exit 0
