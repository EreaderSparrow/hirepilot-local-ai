@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

if not exist ".venv\Scripts\uvicorn.exe" (
    echo [ERROR] Python virtualenv not found at .venv\
    echo Create it with: python -m venv .venv ^&^& .venv\Scripts\pip install fastapi "uvicorn[standard]" sqlalchemy pydantic python-multipart httpx beautifulsoup4 pypdf python-docx fpdf2 jinja2 pytest pytest-asyncio playwright
    exit /b 1
)

if exist "frontend\package.json" (
    if not exist "frontend\node_modules" (
        echo Installing frontend dependencies...
        call npm --prefix frontend install
        if errorlevel 1 exit /b 1
    )
)

if not exist "backend\data" mkdir "backend\data"

echo Starting HirePilot Local AI Backend on http://127.0.0.1:8000 ...
start "HirePilot Backend" cmd /k ".venv\Scripts\uvicorn.exe backend.app.main:app --host 127.0.0.1 --port 8000"

echo Starting HirePilot Local AI Frontend (Vite)...
start "HirePilot Frontend" cmd /k "npm --prefix frontend run dev"

echo.
echo Both services launched in separate windows.
echo Backend API: http://127.0.0.1:8000/docs
echo Frontend UI: http://localhost:5173
endlocal
