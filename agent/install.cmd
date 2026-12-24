@echo off
rem Double-click me. Windows asks for permission, then the installer opens in its own window.
powershell -NoProfile -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -NoExit -ExecutionPolicy Bypass -File \"%~dp0install.ps1\"'"
