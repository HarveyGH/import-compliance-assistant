@echo off
rem Rebuild the document index with bilingual titles (2026-11-10), then check
rem that the LIVE MySQL index matches the simulated setting L (top 5).
rem Needs MySQL running. No gemma, no MCP server. About a minute.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo Running... output goes to rebuild_docs_index.log
echo ===== 1/3 rebuild doc_chunks ===== > rebuild_docs_index.log
python build_docs_index.py >> rebuild_docs_index.log 2>&1
if errorlevel 1 goto fail
echo ===== 2/3 live retrieval check, top 5 (expect dev 0.81, test 0.85) ===== >> rebuild_docs_index.log
python benchmark\tools\retrieval_eval.py --live 5 >> rebuild_docs_index.log 2>&1
echo ===== 3/3 test_routing ===== >> rebuild_docs_index.log
python test_routing.py >> rebuild_docs_index.log 2>&1
echo ===== DONE ===== >> rebuild_docs_index.log
goto end
:fail
echo ===== STOPPED: index rebuild failed, see above ===== >> rebuild_docs_index.log
:end
type rebuild_docs_index.log
echo.
echo ===== DONE. Tell Claude it is finished. =====
pause
