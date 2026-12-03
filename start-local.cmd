@echo off
cd /d "%~dp0"
if not defined TENSORAFT_LOCAL_PORT set TENSORAFT_LOCAL_PORT=8765
python -m uvicorn modelbuilder.api:app --host 127.0.0.1 --port %TENSORAFT_LOCAL_PORT% --workers 1 --no-access-log
