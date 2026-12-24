@echo off
setlocal
cd /d "%~dp0"
for %%T in (verify.py engine_contract.py engine_offline.py engine_workflows.py engine_managed.py engine_sessions.py preferences.py chat_drafts.py similarity_module.py similarity_runtime.py thermal_module.py test_engine_updates.py test_engine_update_control.py test_catalog_remote.py test_catalog_cache.py test_catalog_host.py engine_permissions.py engine_surface.py telegram_preview.py local_workspace.py test_engine_profile.py release_source.py window.py) do (
  echo --- %%T ---
  "bin\python.exe" -I -S -B "tests\%%T"
  if errorlevel 1 goto fail
)
echo Offline verification passed. Optional signed-engine and online-reference tests are separate and never run automatically.
if /I not "%~1"=="--quiet" pause
exit /b 0
:fail
echo Verification failed.
if /I not "%~1"=="--quiet" pause
exit /b 1