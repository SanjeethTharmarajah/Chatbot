
@echo off
title SANJAYBOT - Automatic Installer
color 0B

echo.
echo ==========================================
echo       SANJAYBOT AUTOMATIC INSTALLER
echo ==========================================
echo.

cd /d "%~dp0"

REM 1. Check Python
echo [1/7] Checking Python...

where python >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH.
    echo Install Python 3.11 or newer first.
    pause
    exit /b 1
)

REM 2. Create virtual environment
echo.
echo [2/7] Creating Python environment...

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto error
)

call ".venv\Scripts\activate.bat"

REM 3. Upgrade pip
echo.
echo [3/7] Updating pip...

python -m pip install --upgrade pip
if errorlevel 1 goto error

REM 4. Install Python requirements
echo.
echo [4/7] Installing SANJAYBOT Python packages...

if not exist "requirements.txt" (
    echo ERROR: requirements.txt not found.
    goto error
)

python -m pip install -r requirements.txt
if errorlevel 1 goto error

REM 5. Install Ollama if missing
echo.
echo [5/7] Checking Ollama...

where ollama >nul 2>&1

if errorlevel 1 (
    echo Ollama is not installed.
    echo Installing Ollama using WinGet...

    where winget >nul 2>&1
    if errorlevel 1 (
        echo WinGet not found. Trying official Ollama installer...
        powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://ollama.com/install.ps1 | iex"

        if errorlevel 1 goto error
    ) else (
        winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements

        if errorlevel 1 (
            echo Ollama installation failed.
            goto error
        )
    )
)

REM Refresh PATH for this installer process
set "PATH=%PATH%;%LOCALAPPDATA%\Programs\Ollama"

where ollama >nul 2>&1
if errorlevel 1 (
    echo ERROR: Ollama command not found after installation.
    echo Restart Windows or check Ollama installation.
    goto error
)

REM 6. Start Ollama API if necessary
echo.
echo [6/7] Starting Ollama...

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
 "$ok=$false; try {$r=Invoke-WebRequest -UseBasicParsing http://127.0.0.1:11434/api/tags -TimeoutSec 2; $ok=$r.StatusCode -eq 200} catch {}; if (-not $ok) {Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden}; for ($i=0; $i -lt 40; $i++) {Start-Sleep -Seconds 2; try {$r=Invoke-WebRequest -UseBasicParsing http://127.0.0.1:11434/api/tags -TimeoutSec 2; if ($r.StatusCode -eq 200) {exit 0}} catch {}}; exit 1"

if errorlevel 1 (
    echo ERROR: Ollama API did not start.
    echo Try opening Ollama from the Windows Start menu.
    goto error
)

REM 7. Download AI model
echo.
echo [7/7] Downloading SANJAYBOT AI model...
echo This may take several minutes.

ollama pull llama3.2:3b
if errorlevel 1 goto error

echo.
echo ==========================================
echo       INSTALLATION COMPLETED!
echo ==========================================
echo.
echo SANJAYBOT is ready.
echo Ollama and llama3.2:3b are installed.
echo.
echo To start SANJAYBOT, run:
echo python app.py
echo.
pause
exit /b 0

:error
echo.
echo ==========================================
echo INSTALLATION FAILED!
echo Check the error messages above.
echo ==========================================
pause
exit /b 1
