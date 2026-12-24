@echo off
setlocal
cd /d "%~dp0"
if exist "C:\Users\Xz\AppData\Local\Programs\Python\Python312\python.exe" (
  "C:\Users\Xz\AppData\Local\Programs\Python\Python312\python.exe" main.py %*
) else (
  py -3.12 main.py %*
)
endlocal
