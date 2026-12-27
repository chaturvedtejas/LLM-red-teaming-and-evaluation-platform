@echo off
rem Windows: installs Holdfast in this folder the first time, then opens it.
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py -3
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" 2>nul
if errorlevel 1 (
  echo Please install Python 3.10 or newer from https://www.python.org/downloads/ and try again.
  pause
  exit /b 1
)
if not exist .venv\ready (
  echo Setting up. This happens once and takes about a minute.
  %PY% -m venv .venv || goto failed
  .venv\Scripts\python -m pip install --quiet --disable-pip-version-check ".[claude]" || goto failed
  type nul > .venv\ready
)
.venv\Scripts\python -m holdfast serve %*
exit /b
:failed
echo Setup did not finish. Check your internet connection and try again.
pause
exit /b 1
