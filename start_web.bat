@echo off
rem start_web.bat
rem Opens the two servers of the web app, each in its own window with a clear title:
rem   "Backend API 8001"  - FastAPI (api/)
rem   "Frontend 5173"     - Vite (web/)
rem Close a server by closing its window (or Ctrl+C inside it).

start "Backend API 8001" cmd /k "cd /d %~dp0 && python -m uvicorn api.main:app --reload --port 8001"
start "Frontend 5173" cmd /k "cd /d %~dp0web && npm run dev"

echo Started. Open http://localhost:5173 in the browser.
