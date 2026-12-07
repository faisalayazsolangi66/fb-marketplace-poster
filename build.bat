@echo off
REM Build FBPoster.exe from gui.py (run once on a Windows PC with Python).
REM ONE build only — every outlet is just a settings file, no rebuild needed.
REM Needs: Python 3.10+ with "Add python.exe to PATH" ticked.
cd /d %~dp0
echo Installing packages...
pip install -r requirements.txt
pip install pyinstaller
echo.
echo Building the app (this takes a minute)...
pyinstaller --onefile --windowed --name FBPoster gui.py
echo.
echo Downloading the Chromium browser the app needs...
playwright install chromium
echo.
echo Copying the browser into the tool folder so the app is portable...
if exist "%LOCALAPPDATA%\ms-playwright" (
    xcopy /E /I /Y "%LOCALAPPDATA%\ms-playwright" "browsers" >nul
    echo Browser copied to browsers\
) else (
    echo WARNING: ms-playwright folder not found — run "playwright install chromium" first.
)
echo.
echo Done. The app is at dist\FBPoster.exe
echo Copy the WHOLE folder (exe + outlets + database + browsers) to each outlet PC.
echo On each PC, double-click FBPoster.exe — no Python needed there.
pause
