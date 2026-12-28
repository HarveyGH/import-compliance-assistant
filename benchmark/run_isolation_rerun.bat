@echo off
REM Rerun r003/r005/r013 of the isolation retest (r005 hit a CUDA crash, r013 came back empty).
cd /d "%~dp0.."
python benchmark\tools\run_exp3.py --mode live --questions benchmark\acceptance\questions_isolation_rerun.jsonl --run-name isolation_rerun
pause
