# Compilar y verificar el ejecutable

La aplicación se distribuye como un único archivo Windows x64 sin consola:
`FortniteChestTracker-0.3.0-windows-x64.exe`. Incluye Python, bibliotecas, modelo
español, icono y arte del cofre, guía y licencias.

## Estado de v0.3.0

El ejecutable completó la ejecución aislada con salida 0. Se copiaron únicamente
sus bytes a un temporal, se retiraron variables de Python y se limitó PATH a
Windows. Se comprobaron recursos, cronómetro, atajos simulados, Deshacer, audio
sin grabación, ayuda y guardado con duración en un Excel temporal.

Pasaron 346 comprobaciones de compatibilidad y 19 nuevas de temporización e
integración, ejecutadas temporalmente fuera del proyecto. No se restauraron
archivos de pruebas en el repositorio.

El formato de partidas con duración requiere v0.3.0 o posterior para editarlo;
el primer guardado que amplía un libro existente conserva un respaldo anterior.

## Antecedente de v0.2.1

Las optimizaciones del código pasaron 346 comprobaciones de regresión y casos
adicionales de caché y temporizadores. La compilación local x64 pasó la inspección
estática, pero Windows bloqueó su arranque: `status: blocked`, error nativo 4551,
política de control de aplicaciones. No se ha validado su ejecución ni se ha
publicado como sustituto de v0.2.0. No se modificaron las protecciones de Windows.
Su estado bloqueado no se presenta como validación de una Release.

## Compilar

Usa Windows x64 y Python 3.12 con Tcl/Tk. Crea un entorno dedicado:

```powershell
py -3.12 -m venv .venv-build
.\.venv-build\Scripts\python.exe voice_setup.py
.\build_singlefile.ps1 -InstallDependencies -Version 0.3.0
```

El script utiliza `.venv-build\Scripts\python.exe` y las versiones fijadas en
`requirements-build.txt`. `-Python C:\ruta\python.exe` permite elegir otro
intérprete de compilación. El modelo completo debe existir previamente en
`voice_models/vosk-model-small-es-0.42`; `voice_setup.py` lo descarga explícitamente.
La recopilación de licencias obtiene los textos oficiales que faltan al compilar.

`FortniteChestTracker-onefile.spec` y `packaging_config.py` seleccionan los recursos
y bibliotecas. `scripts/collect_licenses.py` prepara los avisos, y
`scripts/inspect_executable.py` inspecciona el binario generado. El compilador intenta
ejecutar su diagnóstico integrado, que carga modelo, interfaz, arte, documentación
y audio y escribe un Excel temporal sin grabar audio.

Las salidas de trabajo están bajo `build/singlefile/` y `dist/singlefile/`. Los
archivos de distribución son:

```text
dist/releases/FortniteChestTracker-0.3.0-windows-x64.exe
dist/releases/FortniteChestTracker-0.3.0-windows-x64.exe.sha256
dist/releases/FortniteChestTracker-0.3.0-windows-x64.exe.validation.json
```

Para usar la aplicación sólo hace falta el `.exe`. El checksum y el informe sirven
para comprobar la descarga y el resultado del diagnóstico.

## Recursos y datos

PyInstaller extrae los recursos a una carpeta temporal de Windows al abrir; no
instala Python. El modelo y la documentación están incluidos, y **Ayuda y licencias**
los presenta desde la aplicación.

Los datos persistentes usan `%LOCALAPPDATA%\FortniteChestTracker`: partidas en
`reportes/cofres_por_partida.xlsx`, copias en `reportes/respaldo/` y configuración
en `voice_shortcuts.json`. Cerrar o reemplazar el ejecutable conserva esos archivos.
Los datos privados, registros existentes y ajustes del usuario no se empaquetan
ni se publican. Desde el código, los valores predeterminados están junto al proyecto.

## Verificar un archivo

Las versiones publicadas y sus archivos de verificación están en
[Releases](https://github.com/ShamitoFlip/FortniteChestTracker/releases).

```powershell
Get-FileHash .\FortniteChestTracker-0.3.0-windows-x64.exe -Algorithm SHA256
```

Compara el resultado con el `.exe.sha256` de la misma versión y consulta su
`.exe.validation.json`. La inspección estática comprueba formato, icono y recursos;
el informe de ejecución registra por separado si el programa arrancó y completó
el diagnóstico. Un bloqueo de Windows se conserva como resultado fallido.

La comprobación aislada copia sólo el `.exe`, limita PATH a Windows y retira las
variables de configuración de Python. Verifica la carga de componentes y el Excel
temporal, sin grabar audio; exige salida 0 para aprobar. El equipo de comprobación
tiene Python instalado; no equivale a una comprobación en otro PC o una VM
sin Python. Tampoco mide precisión acústica.

Desde v0.3.0 el diagnóstico también comprueba cronómetro, guardado de duración
en un libro temporal y los atajos de deshacer/guardar con un lector de teclas
inyectado: no consulta entradas del juego ni modifica el registro personal.

El archivo ocupa aproximadamente 74 MiB y no está firmado. No se modifican las
protecciones de Windows para ejecutarlo. Consulta [las licencias](LICENCIAS.md)
y [la guía de uso](../GUIA_USO.md).
