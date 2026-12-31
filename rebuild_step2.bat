@echo off
rem Rebuild step 2: remaining 11 documents (Gemini), then normalize -> link -> catalog (no model calls).
rem Each document is retried once on failure (503 is transient). Output goes to rebuild_step2.log.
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
echo Running, this takes several minutes... output goes to rebuild_step2.log
echo Do NOT close this window until you see DONE.
(
  for %%F in (computers_peripherals_en.md cosmetics_fda_zh.md footwear_headgear_en.md hts_classification_en.md landed_cost_en.md printed_matter_en.md section301_zh.md steel_derivatives_232_zh.md textiles_apparel_zh.md toys_sporting_goods_en.md wood_furniture_zh.md) do (
    echo ===== build_graph %%F =====
    python graphrag\build_graph.py --file %%F
    if errorlevel 1 (
      echo ----- RETRY %%F -----
      timeout /t 20 /nobreak >nul
      python graphrag\build_graph.py --file %%F
      if errorlevel 1 echo ##### FAILED %%F #####
    )
  )
  echo ===== normalize_hts_nodes =====
  python graphrag\normalize_hts_nodes.py
  echo ===== link_products_to_hts =====
  python graphrag\link_products_to_hts.py
  echo ===== build_catalog =====
  python graphrag\build_catalog.py
  echo ===== DONE =====
) > rebuild_step2.log 2>&1
echo.
echo ===== DONE. Tell Claude it's finished. =====
pause
