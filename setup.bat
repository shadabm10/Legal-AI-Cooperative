@echo off
REM ===== One-time setup for the Legal AI Assistant (Windows) =====
cd /d "%~dp0"

echo.
echo [1/5] Checking Python...
where python >nul 2>nul
if errorlevel 1 (
  echo Python not found. Install Python 3.11 or 3.12 from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during installation. Then run setup.bat again.
  pause
  exit /b 1
)
python --version

echo.
echo [2/5] Creating virtual environment and installing libraries...
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 (
  echo Library installation failed. Check your internet connection and try again.
  pause
  exit /b 1
)

echo.
echo [3/5] Downloading AI models with Ollama (this can take a while)...
where ollama >nul 2>nul
if errorlevel 1 (
  echo Ollama not found. Install it from https://ollama.com/download and run setup.bat again.
  pause
  exit /b 1
)
if "%LLM_MODEL%"=="" set LLM_MODEL=gemma4:12b
ollama pull %LLM_MODEL%
ollama pull bge-m3

echo.
echo [4/5] Setting up Tesseract OCR (Hindi + English) for scanned documents...
if not exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
  where tesseract >nul 2>nul
  if errorlevel 1 (
    echo Installing Tesseract OCR with winget...
    winget install -e --id UB-Mannheim.TesseractOCR --accept-source-agreements --accept-package-agreements
  )
)
python scripts\setup_ocr.py
if errorlevel 1 (
  echo.
  echo OCR is not ready yet. Typed PDFs and Word files will still work.
  echo To fix scanned files later: install Tesseract from https://github.com/UB-Mannheim/tesseract/wiki
  echo then run:  .venv\Scripts\python scripts\setup_ocr.py
  echo.
)

echo.
echo [5/5] Creating the first admin account...
python scripts\create_admin.py

echo.
echo Setup complete. Double-click run.bat to start the application.
pause
