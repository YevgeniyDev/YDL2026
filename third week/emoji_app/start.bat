@echo off
REM ---- One-click launcher for the Emoji Embeddings app ----
cd /d "%~dp0"

set "PY=C:\Users\123\anaconda3\envs\nn-lab\python.exe"
if not exist "%PY%" set "PY=python"

echo.
echo   Emoji Embeddings - starting server...
echo   (loading GloVe word vectors, this takes ~15 seconds)
echo.
echo   Your browser will open at http://127.0.0.1:5000
echo   Leave this window open while you play.
echo   Press Ctrl+C or close this window to stop.
echo.

REM open the browser only once the server actually answers (polls up to 90s)
start "" /b powershell -NoProfile -WindowStyle Hidden -Command ^
  "for($i=0;$i -lt 90;$i++){try{ if((Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:5000' -TimeoutSec 2).StatusCode -eq 200){ Start-Process 'http://127.0.0.1:5000'; break } }catch{ Start-Sleep -Seconds 1 }}"

"%PY%" "%~dp0app.py"

echo.
echo   Server stopped.
pause
