@echo off
chcp 65001 >nul
title 照片整理器

echo ================================================
echo           照片整理器 - 启动中
echo ================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到 Python
    echo 请先安装 Python 3.8+：https://www.python.org/downloads/
    echo 安装时勾选 "Add Python to PATH"
    pause
    exit /b 1
)

echo [1/3] 检查 Pillow（图片处理）...
pip show Pillow >nul 2>&1
if errorlevel 1 (
    echo       安装 Pillow...
    pip install Pillow -q
) else (
    echo       Pillow OK
)

echo [2/3] 检查 imagehash（相似图片检测）...
pip show imagehash >nul 2>&1
if errorlevel 1 (
    echo       安装 imagehash...
    pip install imagehash -q
) else (
    echo       imagehash OK
)

echo [3/3] 启动应用...
echo.
python photo_organizer.py

if errorlevel 1 (
    echo.
    echo [错误] 程序异常退出，请检查 Python 环境
    pause
)
