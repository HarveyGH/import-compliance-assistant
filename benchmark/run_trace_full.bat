@echo off
REM Rerun the 60 acceptance + 16 isolation questions with the per-turn trace on (input for DeepEval).
REM Needs: GPU on, MySQL + Ollama running, Aura Running, nothing on port 8000. About 1 hour.
REM Safe to rerun: questions that already have a final answer are skipped.
cd /d "%~dp0.."

echo ===== 1/2  acceptance (60) =====
set TURN_TRACE=%~dp0runs\acceptance_trace\turn_trace.jsonl
python benchmark\tools\run_exp3.py --mode live --questions benchmark\acceptance\questions_acceptance.jsonl --run-name acceptance_trace

echo ===== 2/2  isolation retest (16) =====
set TURN_TRACE=%~dp0runs\isolation_trace\turn_trace.jsonl
python benchmark\tools\run_exp3.py --mode live --questions benchmark\acceptance\questions_isolation_retest.jsonl --run-name isolation_trace

echo ===== done =====
pause
