@echo off
rem Offline retrieval comparison (no gemma, no MySQL). About a minute on CPU.
rem Output: benchmark\results\retrieval_eval.txt
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
echo Running... output goes to benchmark\results\retrieval_eval.txt
python benchmark\tools\retrieval_eval.py --detail dev > benchmark\results\retrieval_eval.txt 2>&1
type benchmark\results\retrieval_eval.txt
echo.
echo ===== DONE. Tell Claude it's finished. =====
pause
