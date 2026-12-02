# Distribución para Windows

El producto distribuido es la aplicación actual de contador local por voz, botones
y atajo. Su punto de entrada es `voice_counter.py`. El código experimental de
captura y visión continúa en GitHub; no se incorpora al ejecutable de voz.

## Formatos y estado

| Versión | Formato | Archivos necesarios para usarla |
| --- | --- | --- |
| v0.2.0 | PyInstaller `onefile`, Windows x64 sin consola | Un único `FortniteChestTracker-0.2.0-windows-x64.exe`. |
| v0.1.0, alternativa anterior | PyInstaller `onedir`, Windows x64 sin consola | Extraer el ZIP completo; conservar `FortniteChestTracker.exe`, `_internal/` y los demás archivos. |

El candidato v0.2.0 está compilado y aprobó una prueba de ejecución aislada. Se
aprobaron 346 pruebas del código y su inspección estática confirmó Windows x64,
interfaz sin consola, icono propio y recursos del modelo/arte coincidentes por
SHA256, sin archivos privados ni módulos de visión/GPU detectados.

La prueba copió únicamente el `.exe` a una carpeta temporal y limitó PATH a
Windows, retirando las variables de configuración de Python. El proceso confirmó
`frozen: true`, cargó modelo, interfaz, cofre, ayuda/licencias y audio, deshizo una
suma de cinco y escribió un Excel temporal; terminó con código 0 sin grabar audio.
Esto comprueba el uso del paquete en ese equipo, que tiene Python instalado; no
equivale a una prueba en otro PC o una VM sin Python preinstalado. La Release
v0.2.0 está publicada; la validación remota de CI sigue pendiente.

El ejecutable de carpeta anterior fue bloqueado antes del arranque por una
directiva de control de aplicaciones. No se modificó esa protección para probar
el nuevo formato.

## Qué hace el archivo único al abrir

El ejecutable v0.2.0 incorpora el intérprete de Python, las bibliotecas, el modelo
español completo, el arte del cofre y la documentación. No requiere una instalación
de Python, una carpeta `_internal/` externa ni documentos junto al `.exe`.

PyInstaller extrae esos recursos a una carpeta temporal de Windows durante el
arranque y la aplicación los resuelve mediante `app_paths.resource_root()`. La
preparación puede añadir tiempo al inicio. La extracción no instala Python y el
reconocimiento posterior se realiza localmente, sin conexión.

Los datos modificables se guardan por separado mediante `user_data_root()`, bajo
`%LOCALAPPDATA%\FortniteChestTracker`:

- `reportes/cofres_por_partida.xlsx` al guardar partidas.
- `reportes/respaldo/` al corregir, renombrar o eliminar datos.
- `voice_shortcuts.json` al guardar el atajo.

Estos datos persisten al cerrar y al reemplazar el ejecutable en el mismo equipo y
perfil de Windows. El formato único simplifica la distribución; además de los
recursos temporales, la aplicación crea los archivos de datos que el usuario guarda.

La guía, `THIRD_PARTY_LICENSES.md`, el inventario y los textos de `LICENSES/` se
incluyen como recursos. **⋯ → Ayuda y licencias** permite consultar la guía y los
avisos desde una ventana de la aplicación. El icono utiliza el cofre actual.

## Preparar el entorno de compilación

Usa Windows x64 y Python **3.12.10 x64**, con Tcl/Tk incluido. Crea `.venv-build`
como entorno dedicado; no uses `.venv-yolo` ni añadas torch, OpenCV, CUDA o paquetes
del entorno de entrenamiento para construir la aplicación de voz.

```powershell
py -3.12 -m venv .venv-build
.\build_singlefile.ps1 -InstallDependencies -Version 0.2.0
```

Si el intérprete del entorno está en otra ubicación:

```powershell
.\build_singlefile.ps1 -Python C:\ruta\python.exe -InstallDependencies -Version 0.2.0
```

Las dependencias de compilación están fijadas en `requirements-build.txt`. Además
de Vosk, sounddevice, CFFI, Pillow y openpyxl, se incluyen las dependencias que
necesitan sus paquetes y las bibliotecas nativas correspondientes. El entorno
limpio evita arrastrar componentes de visión o GPU.

Antes de compilar debe existir el modelo oficial completo en
`voice_models/vosk-model-small-es-0.42`. El comando explícito `python voice_setup.py`
lo descarga para desarrollo; la compilación local no lo descarga ni lo modifica
automáticamente. El archivo oficial tiene este SHA256 registrado:

```text
09b239888f633ef2f0b4e09736e3d9936acfd810bc65d53fad45261762c6511f
```

Procedencia: [modelo oficial](https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip),
[catálogo y licencia](https://alphacephei.com/vosk/models). El hash identifica la
descarga, no mide precisión del reconocimiento. La recopilación de avisos legales
puede descargar textos oficiales durante la compilación; el usuario del ejecutable
no necesita esa descarga.

## Compilar y revisar v0.2.0

`build_singlefile.ps1 -Version 0.2.0` ejecuta las pruebas del código, prepara los
recursos y construye el `.exe`. Siempre intenta ejecutar después su diagnóstico
`--self-test-json`, que comprueba la carga de componentes y la escritura de Excel
temporal sin grabar audio. Esta comprobación no mide precisión acústica.

`-SkipTests` permite repetir la compilación de código cuya revisión ya se ha
probado; el uso de esa opción se registra. No omite el intento de diagnóstico del
ejecutable y no existe una opción para saltar ese intento en el script singlefile.

Las salidas de trabajo están bajo `build/singlefile/` y `dist/singlefile/`, con
identificadores de compilación. Los artefactos son:

```text
dist/releases/FortniteChestTracker-0.2.0-windows-x64.exe
dist/releases/FortniteChestTracker-0.2.0-windows-x64.exe.sha256
dist/releases/FortniteChestTracker-0.2.0-windows-x64.exe.validation.json
```

Sólo el `.exe` es necesario para ejecutar la aplicación. El checksum y el informe
son archivos de verificación, no dependencias. La información de compilación y los
avisos también quedan embebidos en el ejecutable.

Si Windows impide iniciar el diagnóstico, el proceso conserva el `.exe`, su
checksum y un informe que distingue el bloqueo de una ejecución satisfactoria:
`status: blocked`, `success: false`. Un binario compilado no se presenta como
validado por ese resultado. La publicación debe conservar ese estado hasta una
prueba real satisfactoria del artefacto final.

Comprueba el resultado de las pruebas del código y del ejecutable por separado.
Antes de declarar validado un binario, verifica en un perfil limpio el inicio de
Tk, el icono y el cofre, Ayuda y licencias, escucha/pausa con el modelo incluido,
atajo configurable y guardado/edición del registro sin Office. Las pruebas de UI
simulada y de carga de componentes no sustituyen una prueba real con micrófono.

El candidato ocupa aproximadamente **74 MiB**. El tamaño final depende del
intérprete, documentación y bibliotecas nativas y debe medirse en cada artefacto.
El modelo ocupa aproximadamente 57,5 MiB sin comprimir.
No se promete identidad de bytes entre compilaciones con fechas y metadatos distintos.

## Comprobar la descarga

Las versiones publicadas se encuentran en
[Releases](https://github.com/ShamitoFlip/FortniteChestTracker/releases).
La publicación de v0.2.0 está pendiente; no se anuncia aquí un enlace directo de descarga.

```powershell
Get-FileHash .\FortniteChestTracker-0.2.0-windows-x64.exe -Algorithm SHA256
```

Compara el resultado con el `.exe.sha256` de la misma compilación y consulta su
`.exe.validation.json`. La validación remota está pendiente. El workflow anterior
`.github/workflows/windows-build.yml` construye el formato carpeta; un resultado
de ese circuito no demuestra que se haya probado el archivo único.

El ejecutable no está firmado. El cambio a un solo archivo no garantiza que una
directiva de Windows permita iniciarlo. No se pide desactivar Microsoft Defender,
SmartScreen ni controles de aplicaciones; una distribución firmada necesita un
certificado y un proceso de firma aparte.

## Alternativa en carpeta v0.1.0

El formato anterior sigue usando `FortniteChestTracker.spec` y `build_windows.ps1`:

```powershell
.\build_windows.ps1 -InstallDependencies -Version 0.1.0
```

Su ZIP contiene una carpeta `FortniteChestTracker/` con el ejecutable, `_internal/`,
guía, inventario, información de versión y `LICENSES/`. Hay que extraer y conservar
esa carpeta completa. Los datos personales usan la misma base en LOCALAPPDATA.

El script antiguo conserva una excepción explícita para generar un ZIP cuando
una directiva impide probar el ejecutable, sin declarar su ejecución validada:

```powershell
.\build_windows.ps1 -Version 0.1.0 -SkipExecutableTest -ExecutableTestSkippedReason 'Windows bloquea el ejecutable por directiva de control de aplicaciones'
```

El motivo queda en `BUILD_INFO.json` con `executable_test_run: false` y
`executable_test_status: not_validated`. Esta excepción corresponde sólo al
compilador de carpeta; el nuevo script singlefile siempre intenta el diagnóstico.

Consulta [licencias](LICENCIAS.md), [las notas de v0.2.0](RELEASE_NOTES_SINGLEFILE.md)
y la [documentación oficial de spec files](https://pyinstaller.org/en/stable/spec-files.html).
