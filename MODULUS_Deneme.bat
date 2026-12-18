@echo off
rem MODULUS deneme kipi: örnek verilerle, parola sormadan açılır. Gerçek veriye dokunmaz (ayrı klasör).
chcp 65001 >nul
cd /d "%~dp0"
title MODULUS (deneme)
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
echo MODULUS deneme kipi aciliyor (ornek veriler, ayri klasor)...
%PY% app.py --demo --open
echo.
echo MODULUS durdu.
pause
