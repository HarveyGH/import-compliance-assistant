@echo off
rem stop_all.bat
rem Close the windows that start_all.bat / start_web.bat / run_system.bat opened,
rem together with the programs running inside them (/T). Ollama is left running:
rem it may be the Ollama desktop app, which other programs use too.

for %%W in ("Frontend 5173" "Backend API 8001" "MCP Server") do (
  taskkill /FI "WINDOWTITLE eq %%~W*" /T /F >nul 2>&1 && echo Stopped %%~W || echo %%~W was not running
)
echo Ollama is left running (close it from its window or the tray icon if you want).
