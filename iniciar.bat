@echo off
cd /d "%~dp0"
echo Iniciando PDF OCR Editor en http://127.0.0.1:8765 ...
start "" http://127.0.0.1:8765
".\.venv\Scripts\uvicorn.exe" app:app --host 127.0.0.1 --port 8765
pause
