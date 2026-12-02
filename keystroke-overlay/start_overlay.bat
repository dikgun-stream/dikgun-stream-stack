@echo off
rem Launch the keystroke overlay without a console window.
rem Any arguments are passed through, e.g.:
rem   start_overlay.bat --rows 8 --font-size 18 --pos br
start "" "C:\Users\JR\AppData\Local\Programs\Python\Python312\pythonw.exe" "%~dp0keystroke_overlay.py" %*
