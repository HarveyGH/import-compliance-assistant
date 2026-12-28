@echo off
rem Verify the rebuilt graph, take a local backup, run the offline tests.
rem Uses the MAIN environment (the python that runs agent.py), not .venv-graph.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo Running... output goes to rebuild_verify.log
(
  echo ===== verify =====
  python rebuild_verify.py
  echo ===== backup export =====
  python graphrag\graph_backup.py export
  echo ===== test_routing =====
  python test_routing.py
  echo ===== test_graph_guard =====
  python test_graph_guard.py
  echo ===== DONE =====
) > rebuild_verify.log 2>&1
echo.
echo ===== DONE. Tell Claude it's finished. =====
pause
