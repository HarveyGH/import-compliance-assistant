@echo off
REM Rerun questions whose traced answer was a GPU crash. Edit the question file to add more.
REM Needs: GPU on, MySQL + Ollama running, Aura Running, nothing on port 8000.
cd /d "%~dp0.."
echo Warming up the model first (the first call after loading is the one that has crashed)...
ollama run gemma4-fast "hi" >nul
set TURN_TRACE=%~dp0runs\acceptance_trace_rerun\turn_trace.jsonl
python benchmark\tools\run_exp3.py --mode live --questions benchmark\acceptance\questions_trace_rerun.jsonl --run-name acceptance_trace_rerun
pause
