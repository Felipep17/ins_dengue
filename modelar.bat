@echo off
rem Corre los 12 modelos (departamento y municipio, h = 1..4) con los recursos de este PC y luego el reporte.
rem Es reanudable: si se corta, vuelve a abrirlo y salta los modelos que ya terminaron.
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
set CORRIDA=completa_20261213
if not exist "data\gold\modelos" mkdir "data\gold\modelos"
echo Corrida %CORRIDA% - progreso en data\gold\modelos\corridas\%CORRIDA%\corrida.log
".venv\Scripts\python.exe" -m ins_dengue.modelos.correr --corrida %CORRIDA% >> "data\gold\modelos\consola_%CORRIDA%.log" 2>&1
".venv\Scripts\python.exe" -m ins_dengue.modelos.reporte --corrida %CORRIDA% >> "data\gold\modelos\consola_%CORRIDA%.log" 2>&1
echo Listo. > "data\gold\modelos\TERMINADO_%CORRIDA%.txt"
echo Terminado.
