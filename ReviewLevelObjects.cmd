@echo off
setlocal
if not defined COMFYUI_ROOT set "COMFYUI_ROOT=%LOCALAPPDATA%\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI"
set "object_python=%COMFYUI_ROOT%\.venv\Scripts\python.exe"
if not exist "%object_python%" (
    echo ComfyUI Python was not found. Set COMFYUI_ROOT to your ComfyUI installation.
    pause
    exit /b 1
)
"%object_python%" -I -B -u -X utf8 "%~dp0level_objects.py" %*
if errorlevel 1 (
    pause
    exit /b 1
)
