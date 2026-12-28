@echo off
rem Experiment 3: every question through the real program (gemma4-fast).
rem Needs: MySQL running, Ollama running, NO other MCP server window open.
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
python benchmark\tools\run_exp3.py --mode live
echo.
echo ===== DONE. Tell Claude it's finished. =====
pause
