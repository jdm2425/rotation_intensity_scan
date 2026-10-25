# ============================================================
# Rotation Intensity Scan - Windows Setup Script
# ============================================================
# This script:
#   1. Ensures Python 3.12 is installed
#   2. Creates a Python 3.12 virtual environment
#   3. Installs GUI requirements
#   4. Installs hardware requirements
#
# Run from the rotation_intensity_scan directory:
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1
# ============================================================

$ErrorActionPreference = "Stop"

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Rotation Intensity Scan - Environment Setup" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

# ------------------------------------------------------------
# 1. Check that we are in the correct project directory
# ------------------------------------------------------------

$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectDir

Write-Host "Project directory:" -ForegroundColor Yellow
Write-Host "  $ProjectDir"
Write-Host ""

# ------------------------------------------------------------
# 2. Check for Python 3.12
# ------------------------------------------------------------

Write-Host "Checking for Python 3.12..." -ForegroundColor Yellow

$Python312 = $null

try {
    $versionOutput = & py -3.12 --version 2>&1

    if ($LASTEXITCODE -eq 0 -and $versionOutput -match "Python 3\.12") {
        $Python312 = "py -3.12"
        Write-Host "Python 3.12 found: $versionOutput" -ForegroundColor Green
    }
}
catch {
    # Python 3.12 not found
}

# ------------------------------------------------------------
# 3. Install Python 3.12 if necessary
# ------------------------------------------------------------

if ($null -eq $Python312) {

    Write-Host ""
    Write-Host "Python 3.12 was not found." -ForegroundColor Yellow
    Write-Host "Attempting to install Python 3.12 using Windows Package Manager..." -ForegroundColor Yellow
    Write-Host ""

    # Check that winget exists
    $winget = Get-Command winget -ErrorAction SilentlyContinue

    if ($null -eq $winget) {
        Write-Host ""
        Write-Host "ERROR: winget is not available on this computer." -ForegroundColor Red
        Write-Host ""
        Write-Host "Please install Python 3.12 manually from:" -ForegroundColor Yellow
        Write-Host "https://www.python.org/downloads/release/python-31210/" -ForegroundColor White
        Write-Host ""
        exit 1
    }

    Write-Host "Installing Python 3.12..." -ForegroundColor Cyan

    & winget install `
        --id Python.Python.3.12 `
        --exact `
        --accept-package-agreements `
        --accept-source-agreements

    if ($LASTEXITCODE -ne 0) {
        Write-Host ""
        Write-Host "ERROR: Python 3.12 installation failed." -ForegroundColor Red
        Write-Host ""
        Write-Host "Please install Python 3.12 manually from:" -ForegroundColor Yellow
        Write-Host "https://www.python.org/downloads/release/python-31210/" -ForegroundColor White
        exit 1
    }

    Write-Host ""
    Write-Host "Python 3.12 installation completed." -ForegroundColor Green

    # Refresh PATH/environment information
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [System.Environment]::GetEnvironmentVariable("Path", "User")

    # Verify installation
    try {
        $versionOutput = & py -3.12 --version 2>&1

        if ($LASTEXITCODE -ne 0 -or $versionOutput -notmatch "Python 3\.12") {
            Write-Host ""
            Write-Host "Python 3.12 was installed, but PowerShell cannot see it yet." -ForegroundColor Yellow
            Write-Host ""
            Write-Host "Please CLOSE this PowerShell window, open a NEW PowerShell window," -ForegroundColor Yellow
            Write-Host "then run this script again." -ForegroundColor Yellow
            exit 0
        }

        $Python312 = "py -3.12"
        Write-Host "Python 3.12 verified: $versionOutput" -ForegroundColor Green
    }
    catch {
        Write-Host ""
        Write-Host "Please open a new PowerShell window and run this script again." -ForegroundColor Yellow
        exit 0
    }
}

# ------------------------------------------------------------
# 4. Check requirements files
# ------------------------------------------------------------

Write-Host ""
Write-Host "Checking requirement files..." -ForegroundColor Yellow

$GuiRequirements = Join-Path $ProjectDir "requirements-gui.txt"
$HardwareRequirements = Join-Path $ProjectDir "requirements-hardware.txt"

if (-not (Test-Path $GuiRequirements)) {
    Write-Host "ERROR: requirements-gui.txt was not found." -ForegroundColor Red
    exit 1
}

if (-not (Test-Path $HardwareRequirements)) {
    Write-Host "ERROR: requirements-hardware.txt was not found." -ForegroundColor Red
    exit 1
}

Write-Host "  requirements-gui.txt       OK" -ForegroundColor Green
Write-Host "  requirements-hardware.txt  OK" -ForegroundColor Green

# ------------------------------------------------------------
# 5. Create virtual environment
# ------------------------------------------------------------

$VenvDir = Join-Path $ProjectDir ".venv"

Write-Host ""
Write-Host "Creating Python 3.12 virtual environment..." -ForegroundColor Yellow

if (Test-Path $VenvDir) {
    Write-Host "Existing .venv found." -ForegroundColor Yellow
    Write-Host "Using existing environment." -ForegroundColor Yellow
}
else {
    & py -3.12 -m venv $VenvDir

    if ($LASTEXITCODE -ne 0) {
        Write-Host "ERROR: Failed to create virtual environment." -ForegroundColor Red
        exit 1
    }

    Write-Host "Virtual environment created." -ForegroundColor Green
}

# ------------------------------------------------------------
# 6. Activate virtual environment
# ------------------------------------------------------------

$ActivateScript = Join-Path $VenvDir "Scripts\Activate.ps1"

if (-not (Test-Path $ActivateScript)) {
    Write-Host "ERROR: Virtual environment activation script not found." -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Activating virtual environment..." -ForegroundColor Yellow

& $ActivateScript

# ------------------------------------------------------------
# 7. Verify Python version inside virtual environment
# ------------------------------------------------------------

Write-Host ""
Write-Host "Checking virtual environment Python..." -ForegroundColor Yellow

$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

$VenvVersion = & $VenvPython --version 2>&1

if ($VenvVersion -notmatch "Python 3\.12") {
    Write-Host ""
    Write-Host "ERROR: Virtual environment is not using Python 3.12." -ForegroundColor Red
    Write-Host "Detected: $VenvVersion" -ForegroundColor Red
    exit 1
}

Write-Host "Using: $VenvVersion" -ForegroundColor Green

# ------------------------------------------------------------
# 8. Upgrade pip
# ------------------------------------------------------------

Write-Host ""
Write-Host "Upgrading pip..." -ForegroundColor Yellow

& $VenvPython -m pip install --upgrade pip

if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Failed to upgrade pip." -ForegroundColor Red
    exit 1
}

# ------------------------------------------------------------
# 9. Install GUI requirements
# ------------------------------------------------------------

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Installing GUI requirements" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

& $VenvPython -m pip install -r $GuiRequirements

if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "ERROR: GUI requirements installation failed." -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "GUI requirements installed successfully." -ForegroundColor Green

# ------------------------------------------------------------
# 10. Install hardware requirements
# ------------------------------------------------------------

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Installing hardware requirements" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

& $VenvPython -m pip install -r $HardwareRequirements

if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "ERROR: Hardware requirements installation failed." -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Hardware requirements installed successfully." -ForegroundColor Green

# ------------------------------------------------------------
# 11. Final verification
# ------------------------------------------------------------

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Setup Complete" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

Write-Host "Python:" -ForegroundColor Yellow
& $VenvPython --version

Write-Host ""
Write-Host "pip:" -ForegroundColor Yellow
& $VenvPython -m pip --version

Write-Host ""
Write-Host "Virtual environment:" -ForegroundColor Yellow
Write-Host "  $VenvDir"

Write-Host ""
Write-Host "To activate this environment in the future, run:" -ForegroundColor Green
Write-Host ""
Write-Host '  .\.venv\Scripts\Activate.ps1' -ForegroundColor White
Write-Host ""

Write-Host "Setup completed successfully!" -ForegroundColor Green
Write-Host ""
