@echo off
rem Round 2: current vs bilingual title with top 4 / 5 / 6.
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
python benchmark\tools\retrieval_eval.py --only A,G,L,M --detail dev > benchmark\results\retrieval_eval_round2.txt 2>&1
type benchmark\results\retrieval_eval_round2.txt
echo.
echo ===== DONE. Tell Claude it is finished. =====
pause
