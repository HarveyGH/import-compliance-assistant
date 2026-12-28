@echo off
REM Isolation retest (2026-11-11). Needs: GPU on, MySQL + Ollama running, Aura Running, no MCP window open.
cd /d "%~dp0.."
python benchmark\tools\run_exp3.py --mode live --questions benchmark\acceptance\questions_isolation_retest.jsonl --run-name isolation_retest
pause
