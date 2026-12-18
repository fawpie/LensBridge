@echo off
title LensBridge
cd /d "%~dp0pc"
start "" "%~dp0pc\.venv\Scripts\pythonw.exe" "%~dp0pc\main.py"
