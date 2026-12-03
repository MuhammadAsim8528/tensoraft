@echo off
cd /d "%~dp0"
python -m uvicorn modelbuilder.api:app --host 127.0.0.1 --port 8765 --workers 1 --no-access-log
