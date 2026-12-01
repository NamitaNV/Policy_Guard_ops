@echo off
rem Windows shim for the Makefile targets. On Linux/macOS use the real Makefile.
setlocal
set "TARGET=%~1"
set "PY=python"
where python3 >nul 2>nul && set "PY=python3"
if not exist ".env" copy /Y ".env.example" ".env" >nul

if "%TARGET%"=="" goto usage

if /i "%TARGET%"=="up" docker compose up -d --build
if /i "%TARGET%"=="up" goto done

if /i "%TARGET%"=="seed" docker compose run --rm seed
if /i "%TARGET%"=="seed" goto done

if /i "%TARGET%"=="test" docker compose run --rm test
if /i "%TARGET%"=="test" goto done

if /i "%TARGET%"=="core" %PY% kit\check_core.py
if /i "%TARGET%"=="core" goto done

if /i "%TARGET%"=="eval" %PY% kit\evaluate.py --out results\dev.jsonl
if /i "%TARGET%"=="eval" goto done

if /i "%TARGET%"=="audit" %PY% kit\evaluate.py --cases kit\data\audit.jsonl --out results\audit.jsonl
if /i "%TARGET%"=="audit" goto done

if /i "%TARGET%"=="help" powershell -NoProfile -ExecutionPolicy Bypass -File .\HELP.ps1
if /i "%TARGET%"=="help" goto done

if /i "%TARGET%"=="down" docker compose down
if /i "%TARGET%"=="down" goto done

if /i "%TARGET%"=="drill" powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\failure_drill.ps1
if /i "%TARGET%"=="drill" goto done

:usage
echo Usage: make ^<up^|seed^|test^|core^|eval^|audit^|help^|down^|drill^>
echo This shim needs Docker Compose on PATH. Check with: docker --version
exit /b 1

:done
exit /b %ERRORLEVEL%
