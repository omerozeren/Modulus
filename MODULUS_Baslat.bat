@echo off
rem MODULUS jüri sistemini başlatır. Çift tıklayın; pencereyi kapatınca sistem durur.
chcp 65001 >nul
cd /d "%~dp0"
title MODULUS
set PYTHONUTF8=1

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (where python >nul 2>nul && set "PY=python")
if not defined PY (
    echo Python bulunamadi. https://www.python.org adresinden Python 3.10 veya ustunu kurun
    echo ve kurulumda "Add python.exe to PATH" kutusunu isaretleyin.
    pause
    exit /b 1
)

%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" || (
    echo Python 3.10 veya ustu gerekli. Lutfen Python'u guncelleyin.
    pause
    exit /b 1
)

echo MODULUS aciliyor... Ayni agdaki hocalar asagida yazan adresten baglanabilir.
echo Windows guvenlik duvari izin sorarsa "Erisime izin ver" deyin.
%PY% app.py --lan --open
echo.
echo MODULUS durdu.
pause
