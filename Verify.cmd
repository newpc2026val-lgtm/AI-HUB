@echo off
setlocal
cd /d "%~dp0"
"bin\python.exe" -I -S -B tests\verify.py
if errorlevel 1 goto fail
"bin\python.exe" -I -S -B tests\engine_contract.py
if errorlevel 1 goto fail
"bin\python.exe" -I -S -B tests\window.py
if errorlevel 1 goto fail
echo Verified.
if /I not "%~1"=="--quiet" pause
exit /b 0
:fail
echo Verification failed.
if /I not "%~1"=="--quiet" pause
exit /b 1
