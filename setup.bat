@echo off
echo ========================================
echo   JARVIS Setup (Windows)
echo ========================================

echo.
echo [1/5] Creating Python virtual environment...
python -m venv .venv
if errorlevel 1 (
    echo ERROR: Python not found. Install Python 3.11+ from python.org
    pause
    exit /b 1
)

echo.
echo [2/5] Installing Python dependencies...
call .venv\Scripts\activate.bat
pip install -r requirements.txt
if errorlevel 1 (
    echo ERROR: pip install failed
    pause
    exit /b 1
)

echo.
echo [3/5] Installing Playwright browsers...
python -m playwright install chromium

echo.
echo [4/5] Generating SSL certificates...
python scripts\generate_certs.py

echo.
echo [5/5] Installing frontend dependencies...
cd frontend
npm install
cd ..

echo.
echo ========================================
echo   Setup complete!
echo.
echo   Next steps:
echo   1. Copy .env.example to .env
echo   2. Add your API keys to .env
echo   3. Run start.bat to launch JARVIS
echo ========================================
pause
