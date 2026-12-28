@echo off
rem Double-click to start the prototype: runs start.sh inside WSL and opens the page.
rem Add --extension or --notes after start.sh below to change what it does.
wsl.exe --cd "%~dp0" bash ./start.sh %*
if errorlevel 1 pause
