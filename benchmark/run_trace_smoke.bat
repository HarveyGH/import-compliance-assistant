@echo off
REM Smoke test for turn_trace: 4 questions (refusal, own orders, documents, graph).
REM Needs: MySQL + Ollama running, Aura Running, no MCP window open. GPU recommended.
cd /d "%~dp0.."
set TURN_TRACE=%~dp0runs\trace_smoke\turn_trace.jsonl
python benchmark\tools\run_exp3.py --mode live --questions benchmark\acceptance\questions_trace_smoke.jsonl --run-name trace_smoke
pause
