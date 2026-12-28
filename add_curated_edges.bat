@echo off
rem Add the 5 curated kind edges to the graph (2026-11-10), then re-check.
rem Uses the MAIN environment (the python that runs agent.py), not .venv-graph.
rem Stops before writing anything if the backup export fails.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo Running... output goes to add_curated_edges.log
echo ===== 1/5 backup export ===== > add_curated_edges.log
python graphrag\graph_backup.py export >> add_curated_edges.log 2>&1
if errorlevel 1 goto fail
echo ===== 2/5 dry run ===== >> add_curated_edges.log
python graphrag\add_curated_kind_edges.py --dry-run >> add_curated_edges.log 2>&1
if errorlevel 1 goto fail
echo ===== 3/5 write edges ===== >> add_curated_edges.log
python graphrag\add_curated_kind_edges.py >> add_curated_edges.log 2>&1
if errorlevel 1 goto fail
echo ===== 4/5 rebuild catalog ===== >> add_curated_edges.log
python graphrag\build_catalog.py >> add_curated_edges.log 2>&1
if errorlevel 1 goto fail
echo ===== 5/5 check template ===== >> add_curated_edges.log
python benchmark\tools\check_requirements_template.py >> add_curated_edges.log 2>&1
echo ===== DONE ===== >> add_curated_edges.log
goto end
:fail
echo ===== STOPPED: a step failed, see above. Nothing after it ran. ===== >> add_curated_edges.log
:end
type add_curated_edges.log
echo.
echo ===== DONE. Tell Claude it's finished. =====
echo To undo the edges: python graphrag\add_curated_kind_edges.py --undo
pause
