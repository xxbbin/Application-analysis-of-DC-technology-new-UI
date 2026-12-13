@echo off
setlocal
pushd "%~dp0" || exit /b 1

set "WORKBENCH_PYTHON=python"
if exist ".venv\Scripts\python.exe" set "WORKBENCH_PYTHON=.venv\Scripts\python.exe"
"%WORKBENCH_PYTHON%" --version >nul 2>&1
if errorlevel 1 (
    echo Python was not found. Create .venv or add Python 3.11+ to PATH.
    goto :failed
)

"%WORKBENCH_PYTHON%" scripts\launch_workbench.py
if errorlevel 1 goto :failed
popd
exit /b 0

:failed
popd
pause
exit /b 1
