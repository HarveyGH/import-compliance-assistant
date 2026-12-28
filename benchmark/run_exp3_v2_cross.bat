@echo off
rem Re-run only the 4 cross-source dev questions after the graph answer prompt
rem fix (2026-11-10): x003 checks the "none apply" case, x001/x002/x008 check
rem that answers which were already right stay right.
rem Writes to benchmark\runs\exp3_v2_cross -- earlier runs are untouched.
rem Needs: MySQL running, Ollama running, NO other MCP server window open.
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
python benchmark\tools\run_exp3.py --mode live --only x001,x002,x003,x008 --run-name exp3_v2_cross
echo.
echo ===== DONE. Tell Claude it's finished. =====
pause
