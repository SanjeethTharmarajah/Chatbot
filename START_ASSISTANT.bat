@echo off
title Sanjaybot Windows Voice Assistant
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Please run INSTALL.bat first.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" voice_assistant.py
pause
