@echo off
echo Starting JARVIS...

:: Start backend in a new window
start "JARVIS Backend" cmd /k "call .venv\Scripts\activate.bat && python server.py"

:: Wait a moment for backend to start
timeout /t 3 /nobreak > nul

:: Start frontend in a new window
start "JARVIS Frontend" cmd /k "cd frontend && npm run dev"

:: Wait for frontend
timeout /t 3 /nobreak > nul

:: Open Chrome
echo Opening JARVIS in Chrome...
start chrome http://localhost:5173

echo.
echo JARVIS is starting up...
echo Backend: https://localhost:8340
echo Frontend: http://localhost:5173
echo.
echo Click the page to enable audio, then speak.
