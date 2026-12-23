@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto missing_root
if not exist ".venv\Scripts\python.exe" goto missing_python
if not exist "data\terpkeys-fictional-demo.sqlite3" goto missing_database
for %%F in ("src\terpkeys\__init__.py" "src\terpkeys\__main__.py" "src\terpkeys\app.py" "src\terpkeys\launcher.py" "src\terpkeys\templates\home.html" "src\terpkeys\static\site.css") do if not exist %%F goto missing_source
set "PYTHONPATH=%CD%\src"
set "TERPKEYS_DEMO_MODE=true"
set "TERPKEYS_DATABASE=%CD%\data\terpkeys-fictional-demo.sqlite3"
set "TERPKEYS_DEBUG=false"
set "TERPKEYS_TESTING=false"
set "FLASK_DEBUG=0"
set "WERKZEUG_RUN_MAIN="
echo Starting the fictional TerpKeys demonstration...
".venv\Scripts\python.exe" -B -m terpkeys --open-browser
if errorlevel 1 goto start_failed
exit /b 0

:missing_root
echo Cannot open the TerpKeys folder. Keep this launcher in the repository root.
goto failed
:missing_python
echo The existing virtual environment is missing: .venv\Scripts\python.exe
echo Restore the project environment before starting. Nothing was installed.
goto failed
:missing_database
echo The fictional database is missing: data\terpkeys-fictional-demo.sqlite3
echo Restore the existing database. This launcher does not create or seed records.
goto failed
:missing_source
echo Required TerpKeys source files are missing. Restore the complete project checkout.
goto failed
:start_failed
echo TerpKeys could not start. Review the message above for a port, source, or environment error.
:failed
echo Press any key to close this window.
pause >nul
exit /b 1
