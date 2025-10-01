@echo off
setlocal EnableExtensions

rem ====== mover a la carpeta del script ======
pushd "%~dp0" || (echo ERROR: no se pudo acceder a "%~dp0" & pause & exit /b 1)

echo [1] Carpeta del proyecto: %CD%

rem ====== crear venv si no existe ======
if not exist "backend\.venv\Scripts\python.exe" (
  echo [2] Creando entorno virtual...
  python -m venv "backend\.venv" || (echo ERROR: fallo creando venv & pause & exit /b 1)
)

rem ====== activar venv ======
call "backend\.venv\Scripts\activate.bat" || (echo ERROR: fallo activando venv & pause & exit /b 1)

rem ====== instalar deps basicas ======
echo [3] Instalando dependencias (pip, wheel, lxml)...
python -m pip install --upgrade pip wheel lxml >nul 2>&1

rem ====== iniciar backend en nueva ventana ======
echo [4] Iniciando backend en http://localhost:8080 ...
start "Backend SOAP" cmd /k "cd /d ""%~dp0backend"" && call .venv\Scripts\activate.bat && python server.py"

rem ====== esperar 5 segundos ======
timeout /t 5 >nul

rem ====== iniciar frontend en nueva ventana ======
echo [5] Iniciando frontend en http://localhost:5500 ...
start "Frontend UI" cmd /k "cd /d ""%~dp0frontend"" && python -m http.server 5500"

rem ====== abrir navegador ======
start "" "http://localhost:5500/index.html"

echo [OK] Todo listo. Deja abiertas las 2 ventanas.
pause
endlocal
