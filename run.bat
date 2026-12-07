@echo off
REM ===== Start the Legal AI Assistant =====
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo The app is not installed yet. Double-click setup.bat first.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat

REM --- Settings (change here if needed) ---
if "%LLM_MODEL%"=="" set LLM_MODEL=gemma4:12b
if "%EMBED_MODEL%"=="" set EMBED_MODEL=bge-m3
REM To let other PCs on the office network open the app, set HOST=0.0.0.0
if "%HOST%"=="" set HOST=127.0.0.1
if "%PORT%"=="" set PORT=8000

echo.
echo Starting... the browser opens automatically when the app is ready.
.venv\Scripts\python.exe run.py
echo.
echo The app has stopped. If you see an error above, note it down.
pause
