@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

rem Launch without a console window. Logs go to data\run.log
rem NOTE: keep this file ASCII-only. cmd.exe decodes .bat as ANSI, so
rem non-ASCII characters here break command parsing.
start "" pythonw run.py
