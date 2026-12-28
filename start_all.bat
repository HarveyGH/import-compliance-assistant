@echo off
rem start_all.bat
rem Start everything the live web demo needs, skipping what is already running:
rem   Ollama (11434) - the local model        MCP Server (8000) - tools and data
rem   Backend API 8001 - FastAPI (api/)       Frontend 5173 - Vite (web/)
rem Each one is checked with an HTTP request first: if it answers, it is left alone.
rem Then the script waits until all four answer and opens the browser.
rem To stop them: stop_all.bat (or close their windows).

setlocal
set ROOT=%~dp0
set FAILED=
cd /d %ROOT%

echo Starting the Import Compliance Assistant...
call :ensure "Ollama"           "http://127.0.0.1:11434/api/tags"  "ollama serve"
call :ensure "MCP Server"       "http://127.0.0.1:8000/mcp"        "python mcp_server.py"
call :ensure "Backend API 8001" "http://127.0.0.1:8001/api/health" "python -m uvicorn api.main:app --reload --port 8001"
call :ensure "Frontend 5173"    "http://localhost:5173"            "cd web && npm run dev"

echo.
echo Waiting until everything answers...
call :wait "Ollama"           "http://127.0.0.1:11434/api/tags"  60
call :wait "MCP Server"       "http://127.0.0.1:8000/mcp"        120
call :wait "Backend API 8001" "http://127.0.0.1:8001/api/health" 60
call :wait "Frontend 5173"    "http://localhost:5173"            60

echo.
if defined FAILED (
  echo Something did not start. Look at the window named above for the error.
) else (
  echo All four are running. Opening http://localhost:5173
  start "" http://localhost:5173
)
echo The first live question takes longer: the back end connects to MCP and the model loads.
pause
goto :eof


rem ---- :ensure "window title" "health URL" "command" ----
rem Start the command in its own titled window, unless the URL already answers.
:ensure
curl -s -o nul -m 3 %2
if not errorlevel 1 (
  echo   [running] %~1 - already up, left alone
  goto :eof
)
echo   [start]   %~1
start "%~1" cmd /k "cd /d %ROOT% && set PYTHONIOENCODING=utf-8 && %~3"
goto :eof


rem ---- :wait "name" "health URL" max-seconds ----
:wait
set /a waited=0
:wait_loop
curl -s -o nul -m 3 %2
if not errorlevel 1 (
  echo   [ready]   %~1
  goto :eof
)
if %waited% GEQ %3 (
  echo   [NOT UP]  %~1 - no answer after %3 seconds
  set FAILED=1
  goto :eof
)
timeout /t 2 /nobreak >nul
set /a waited+=2
goto wait_loop
