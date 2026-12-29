@echo off
REM Rerun the 20 English document questions after the answer-language fix (2026-12-29).
REM Before: English answers had Chinese source labels and 3 were answered in Chinese.
REM Needs: GPU on, MySQL + Ollama running, nothing on port 8000 (run stop_all.bat first).
REM About 20-40 minutes. Safe to rerun: questions that already have an answer are skipped.
cd /d "%~dp0.."
echo Warming up the model first (the first call after loading is the one that has crashed)...
ollama run gemma4-fast "hi" >nul
set TURN_TRACE=%~dp0runs\english_rerun\turn_trace.jsonl
python benchmark\tools\run_exp3.py --mode live --questions benchmark\acceptance\questions_acceptance.jsonl --run-name english_rerun --only a002,a004,a006,a008,a010,a012,a014,a016,a018,a020,a021,a023,a026,a028,a030,a032,a034,a036,a038,a040
echo ===== done =====
pause
