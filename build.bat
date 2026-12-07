@echo off
setlocal
cd /d "%~dp0"
title SANJAYBOT - Build EXE

rem ====== Settings ======
set APP_NAME=SANJAYBOT
set SCRIPT=voice_assistant.py
set AVATAR=babyallien.png
set ICON=babyallien.ico
set VENV=.venv_build
rem Use --console while debugging, --windowed for release
set MODE=--windowed

echo ============================================
echo   Building %APP_NAME% (Windows EXE)
echo ============================================

if not exist "%SCRIPT%" (echo [ERROR] %SCRIPT% not found next to build.bat & goto :fail)
if not exist "%AVATAR%" (echo [ERROR] %AVATAR% not found next to build.bat - the app needs it & goto :fail)
if not exist requirements.txt (echo [ERROR] requirements.txt not found & goto :fail)
if not exist fetch_models.py (echo [ERROR] fetch_models.py not found & goto :fail)

rem ====== 1. Find a compatible Python (Kokoro needs 3.10 - 3.12) ======
set PY=
for %%V in (3.12 3.11 3.10) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1 && set PY=py -%%V
    )
)
if not defined PY (
    echo [ERROR] Python 3.10, 3.11 or 3.12 was not found. Install one from python.org
    echo         ^(Python 3.13+ is not supported by Kokoro/PyTorch yet^).
    goto :fail
)
echo [1/6] Using: %PY%

rem ====== 2. Virtual environment ======
if not exist "%VENV%\Scripts\python.exe" (
    echo [2/6] Creating virtual environment...
    %PY% -m venv "%VENV%" || goto :fail
) else (
    echo [2/6] Reusing virtual environment %VENV%
)
call "%VENV%\Scripts\activate.bat" || goto :fail

rem ====== 3. Install dependencies ======
echo [3/6] Installing dependencies (this can take a while)...
python -m pip install --upgrade pip wheel setuptools || goto :fail
python -m pip install -r requirements.txt || goto :fail
python -m pip install pyinstaller huggingface_hub || goto :fail
python -m spacy download en_core_web_sm
if errorlevel 1 echo [WARN] Could not download spaCy English model; Kokoro may fetch it at runtime.

rem ====== 4. Download models to bundle ======
echo [4/6] Downloading Whisper + Kokoro models (skipped if already present)...
python fetch_models.py || goto :fail

rem ====== 5. Build ======
echo [5/6] Running PyInstaller...
if exist build rd /s /q build
if exist dist\%APP_NAME% rd /s /q dist\%APP_NAME%

set ICON_ARG=
if exist "%ICON%" set ICON_ARG=--icon "%ICON%"

pyinstaller --noconfirm --clean %MODE% --name %APP_NAME% %ICON_ARG% ^
  --add-data "%AVATAR%;." ^
  --add-data "whisper_model;whisper_model" ^
  --add-data "kokoro_cache;kokoro_cache" ^
  --collect-all kernels ^
  --collect-all transformers ^
  --collect-all kokoro ^
  --collect-all misaki ^
  --collect-all espeakng_loader ^
  --collect-all en_core_web_sm ^
  --collect-all spacy ^
  --collect-all faster_whisper ^
  --collect-all ctranslate2 ^
  --collect-all librosa ^
  --collect-all sounddevice ^
  --collect-all soundfile ^
  --collect-all webrtcvad ^
  --collect-all ddgs ^
  --collect-data lazy_loader ^
  --copy-metadata kernels ^
  --copy-metadata transformers ^
  --copy-metadata tokenizers ^
  --copy-metadata huggingface-hub ^
  --copy-metadata safetensors ^
  --copy-metadata tqdm ^
  --copy-metadata regex ^
  --copy-metadata packaging ^
  --copy-metadata filelock ^
  --copy-metadata requests ^
  --copy-metadata numpy ^
  --collect-data language_tags ^
  --hidden-import pyautogui ^
  --hidden-import PySide6.QtSvg ^
  "%SCRIPT%"
if errorlevel 1 goto :fail

rem ====== 6. Done ======
echo [6/6] Build complete.
echo.
echo   Output: %~dp0dist\%APP_NAME%\%APP_NAME%.exe
echo.
echo   Distribute the whole dist\%APP_NAME% folder (not just the .exe).
echo   Ollama must be installed on the target PC (https://ollama.com);
echo   the app pulls the llama3.2:3b model on first run.
echo.
pause
exit /b 0

:fail
echo.
echo ============ BUILD FAILED ============
pause
exit /b 1
