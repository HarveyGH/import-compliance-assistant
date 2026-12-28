@echo off
rem Experiment 3 re-run on the 20 dev questions after route() v2, the new
rem my_product_requirements template and the 5 curated kind edges (2026-11-10).
rem Writes to benchmark\runs\exp3_v2_dev -- runs\exp3 (the report baseline) is untouched.
rem Needs: MySQL running, Ollama running, NO other MCP server window open.
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
python benchmark\tools\run_exp3.py --mode live --split dev --run-name exp3_v2_dev
echo.
echo ===== DONE. Tell Claude it's finished. =====
pause
