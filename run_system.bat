@echo off
rem Start Ollama + MCP server in their own windows (left running for normal use),
rem then run one scripted end-to-end session of agent.py as customer 1.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

echo [1/3] Starting Ollama...
start "Ollama" cmd /k ollama serve
timeout /t 5 /nobreak >nul

echo [2/3] Starting MCP server...
start "MCP Server" cmd /k "cd /d %~dp0 && set PYTHONIOENCODING=utf-8 && python mcp_server.py"

echo Waiting for MCP server on port 8000...
set /a tries=0
:wait
set /a tries+=1
curl -s -o nul http://127.0.0.1:8000/mcp && goto up
if %tries% GEQ 40 (echo MCP server did not come up in 120s. & goto end)
timeout /t 3 /nobreak >nul
goto wait
:up
echo MCP server is up.

echo [3/3] Running agent smoke test (a few minutes, local model)...
python agent.py < agent_smoke_input.txt > agent_smoke.log 2>&1
echo Agent finished.

:end
echo.
echo ===== DONE. Tell Claude it's finished. =====
echo The Ollama and MCP Server windows stay open; you can now run "python agent.py" yourself.
pause
