@echo off
rem Experiment 3 re-run on the 20 dev questions after the retrieval change
rem (bilingual titles + top 5, 2026-11-10). Compare with runs\exp3_v2_dev.
rem Writes to benchmark\runs\exp3_v3_dev -- earlier runs are untouched.
rem Needs: GPU on, MySQL running, Ollama running, Aura instance Running,
rem NO other MCP server window open.
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
echo ----- ollama ps (expect gemma4-fast on CPU/GPU, not 100%% CPU) -----
ollama ps
echo.
python benchmark\tools\run_exp3.py --mode live --split dev --run-name exp3_v3_dev
echo.
echo ===== DONE. Tell Claude it is finished. =====
pause
