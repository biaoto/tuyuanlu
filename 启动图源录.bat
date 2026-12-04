@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

rem 用 pythonw 启动，不弹控制台；运行日志写到 data\run.log
start "" pythonw run.py
