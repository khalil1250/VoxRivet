@echo off
setlocal
if not defined COMFYUI_ROOT set "COMFYUI_ROOT=%LOCALAPPDATA%\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI"
if not exist "%COMFYUI_ROOT%\.venv\Scripts\python.exe" (
    echo ComfyUI Python was not found. Set COMFYUI_ROOT to your installation.
    pause
    exit /b 1
)
"%COMFYUI_ROOT%\.venv\Scripts\python.exe" -I -B -u -X utf8 "%~dp0assetgen.py" pixal3d --gui
if errorlevel 1 (
    pause
    exit /b 1
)
