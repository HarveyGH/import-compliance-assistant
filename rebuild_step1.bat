@echo off
rem Rebuild step 1: e-commerce subgraph (no model calls) + first document (Gemini).
rem Output is written to rebuild_step1.log next to this file.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
rem The graph tools have their own environment, kept next to the project folder
rem (outside git): ..\.venv-graph. To create it once:
rem   python -m venv ..\.venv-graph
rem   ..\.venv-graph\Scripts\pip install -r graphrag\requirements.txt
if not exist "%~dp0..\.venv-graph\Scripts\activate.bat" (
  echo No graph environment at ..\.venv-graph. See the comment at the top of this file.
  pause
  exit /b 1
)
call "%~dp0..\.venv-graph\Scripts\activate.bat"
echo Running... output goes to rebuild_step1.log
(
  echo ===== build_ecommerce_graph =====
  python graphrag\build_ecommerce_graph.py
  echo ===== build_graph battery_compliance_zh.md =====
  python graphrag\build_graph.py --file battery_compliance_zh.md
  echo ===== DONE =====
) > rebuild_step1.log 2>&1
type rebuild_step1.log
pause
