$ErrorActionPreference = "Stop"

Write-Host "=== PublicShare (localshare) Setup ===" -ForegroundColor Cyan

# 1. Check Python runtime (3.10+ required)
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Write-Error "Python was not found on PATH. Please install Python 3.10+ from https://www.python.org/downloads/ and re-run .\setup.ps1."
    exit 1
}

$pyVersionRaw = (& python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')") 2>$null
if (-not $pyVersionRaw) {
    Write-Error "Unable to determine Python version. Ensure Python 3.10+ is properly installed."
    exit 1
}

$pyVersion = [Version]$pyVersionRaw
if ($pyVersion.Major -lt 3 -or ($pyVersion.Major -eq 3 -and $pyVersion.Minor -lt 10)) {
    Write-Error "Python $pyVersionRaw detected, but Python 3.10+ is required."
    exit 1
}
Write-Host "[OK] Found Python $pyVersionRaw" -ForegroundColor Green

# 2. Create virtual environment if missing and install dependencies
$venvDir = Join-Path $PSScriptRoot ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    Write-Host "Creating virtual environment in .venv..." -ForegroundColor Yellow
    & python -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Failed to create virtual environment."
        exit 1
    }
}

Write-Host "Installing dependencies from requirements.txt..." -ForegroundColor Yellow
$reqFile = Join-Path $PSScriptRoot "requirements.txt"
& $venvPython -m pip install --upgrade pip --quiet
& $venvPython -m pip install -r $reqFile
if ($LASTEXITCODE -ne 0) {
    Write-Error "Failed to install Python dependencies."
    exit 1
}
Write-Host "[OK] Dependencies installed" -ForegroundColor Green

# 3. Add repository root ($PSScriptRoot) to User PATH cleanly (no Admin required)
$repoRoot = $PSScriptRoot.TrimEnd('\', '/')
$currentUserPath = [Environment]::GetEnvironmentVariable("Path", "User")

$pathEntries = @()
if (-not [string]::IsNullOrWhiteSpace($currentUserPath)) {
    $pathEntries = $currentUserPath -split ';' | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
}

$alreadyPresent = $false
foreach ($entry in $pathEntries) {
    if ($entry.Trim().TrimEnd('\', '/').Equals($repoRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        $alreadyPresent = $true
        break
    }
}

if ($alreadyPresent) {
    Write-Host "[OK] '$repoRoot' is already in your User PATH." -ForegroundColor Green
} else {
    $updatedEntries = @($pathEntries) + $repoRoot
    $newUserPath = $updatedEntries -join ';'
    [Environment]::SetEnvironmentVariable("Path", $newUserPath, "User")
    Write-Host "[OK] Added '$repoRoot' to your User PATH." -ForegroundColor Green
}

Write-Host ""
Write-Host "Setup complete!" -ForegroundColor Cyan
Write-Host "Please restart your terminal, then run 'localshare' from any directory." -ForegroundColor White
