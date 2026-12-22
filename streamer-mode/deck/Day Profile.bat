@echo off
rem Stream Deck launcher: DikGun Display (Rust) applies the Gamma 1 (day) ramp.
set "DD=%LOCALAPPDATA%\DikGunDisplay\dikgun-display.exe"
if exist "%DD%" (
  "%DD%" apply gamma1
  if not errorlevel 1 exit /b 0
)
rem fallback: RivaTuner's own hotkey
powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0rivatuner-profile.ps1" -Name "Gamma 1"
