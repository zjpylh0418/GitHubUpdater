@echo off
chcp 65001 >nul
cd /d "%~dp0"
title GitHub 软件管家

where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "main.py"
    exit /b
)

where python >nul 2>nul
if %errorlevel%==0 (
    python "main.py"
    exit /b
)

echo.
echo 未检测到 Python 运行环境。
echo 你可以直接运行打包好的 GitHubUpdater.exe，或先安装 Python 3.10 及以上版本。
echo.
pause