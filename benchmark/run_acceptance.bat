@echo off
rem Acceptance run: 60 NEW questions (benchmark\acceptance), code frozen at cd4809f3.
rem Writes to benchmark\runs\acceptance. Needs: GPU on, MySQL running, Ollama running,
rem Aura instance Running, NO other MCP server window open. About 30 minutes with GPU.
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
echo ----- git: code must be unchanged since cd4809f (doc-only changes are fine) -----
git log --oneline -1
git status --short -- *.py graphrag/*.py
echo ----- ollama ps -----
ollama ps
echo.
python benchmark\tools\run_exp3.py --mode live --questions benchmark\acceptance\questions_acceptance.jsonl --run-name acceptance
echo.
echo ===== DONE. Tell Claude it is finished. =====
pause
