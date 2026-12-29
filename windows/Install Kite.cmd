@echo off
rem Installs Kite for you, without an administrator. It gets a Python of its own
rem from python.org, checks it, and leaves the rest to install.py beside this file.
setlocal
title Kite
set "version=3.14.11"
set "digest=52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
set "work=%TEMP%\kite-install"

if not exist "%~dp0install.py" (
  echo Unpack the whole zip file first, then open this again from the unpacked folder.
  goto failed
)
if exist "%work%" rmdir /s /q "%work%"
mkdir "%work%\python" || goto failed

echo Getting Python %version% ...
"%SystemRoot%\System32\curl.exe" -fsSL -o "%work%\python.zip" "https://www.python.org/ftp/python/%version%/python-%version%-embed-amd64.zip" || goto offline
"%SystemRoot%\System32\certutil.exe" -hashfile "%work%\python.zip" SHA256 | "%SystemRoot%\System32\findstr.exe" /i /x "%digest%" >nul || goto damaged
"%SystemRoot%\System32\tar.exe" -xf "%work%\python.zip" -C "%work%\python" || goto damaged

"%work%\python\python.exe" -B -X utf8 "%~dp0install.py" %* || goto failed
rmdir /s /q "%work%"
if not "%~1"=="--quiet" timeout /t 8
exit /b 0

:offline
echo There is no connection to python.org.
goto failed
:damaged
echo Python arrived damaged. Try again.
:failed
echo.
echo Kite isn't installed.
if not "%~1"=="--quiet" pause
exit /b 1
