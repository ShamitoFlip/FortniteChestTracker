# Distribución para Windows

El producto distribuido es el contador local de cofres por voz y atajo. El punto de entrada es `voice_counter.py`; el ejecutable se llama `FortniteChestTracker.exe`. Se construye con PyInstaller en modo carpeta (`onedir`) y sin consola (`windowed`). Hay que conservar la carpeta completa, incluida `_internal`.

## Preparar y compilar

Usa Windows x64 y Python **3.12.10 x64**, con Tcl/Tk incluido. El entorno de compilación se mantiene separado del entorno de entrenamiento:

```powershell
py -3.12 -m venv .venv-build
.\build_windows.ps1 -InstallDependencies -Version 0.1.0
```

Si el intérprete está en otra ubicación:

```powershell
.\build_windows.ps1 -Python C:\ruta\python.exe -InstallDependencies -Version 0.1.0
```

Antes de compilar debe existir el modelo oficial completo en `voice_models/vosk-model-small-es-0.42`. El comando explícito `python voice_setup.py` lo descarga para desarrollo. La compilación local no descarga ni modifica modelos automáticamente. El archivo oficial tiene este SHA256 registrado y usado por CI:

```text
09b239888f633ef2f0b4e09736e3d9936acfd810bc65d53fad45261762c6511f
```

Procedencia: [modelo oficial](https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip), [catálogo y licencia](https://alphacephei.com/vosk/models). El hash identifica el archivo descargado; no mide precisión del reconocimiento.

El script ejecuta las pruebas `test_voice*.py` y `test_app_paths*.py`, construye el paquete y ejecuta su diagnóstico `--self-test-json` para verificar Tk, imagen, Vosk, audio nativo y escritura temporal de Excel sin grabar audio. Esta prueba comprueba carga y funcionamiento básico de componentes; no mide la precisión del reconocimiento. El informe queda dentro de `build/` y fuera del ZIP. `-SkipTests` permite repetir un empaquetado de la misma revisión ya probada; queda registrado en `BUILD_INFO.json` y no omite el diagnóstico del ejecutable.

En el equipo de preparación, Windows bloqueó el primer ejecutable mediante una directiva de control de aplicaciones antes de iniciarlo. No se modificó esa directiva. Para conservar un ZIP compilado sin presentar su ejecución como validada, existe esta excepción explícita:

```powershell
.\build_windows.ps1 -Version 0.1.0 -SkipExecutableTest -ExecutableTestSkippedReason 'Windows bloquea el ejecutable por directiva de control de aplicaciones'
```

El motivo es obligatorio y queda en `BUILD_INFO.json`, junto con `executable_test_run: false` y `executable_test_status: not_validated`. Esa salida está compilada y no validada en ejecución. La ejecución normal del script y el workflow de CI siempre exigen un diagnóstico satisfactorio; el workflow no usa esta excepción.

Las salidas usan directorios nuevos bajo `build/windows/` y `dist/windows/`. No se borran compilaciones previas ni se sustituye un ZIP de la misma versión. El script rechaza rutas de salida fuera del proyecto y enlaces o uniones en esas rutas. PyInstaller se ejecuta con `--clean`, sin UPX.

## Contenido y tamaño

El ZIP de `dist/releases/` contiene una carpeta `FortniteChestTracker/`, el ejecutable, `_internal/`, `GUIA_USO.md`, licencias, inventario de dependencias, información de versión y manifiesto SHA256 de los archivos. Incluye el PNG del cofre y todos los archivos del modelo español. El modelo ocupa aproximadamente **57,5 MiB sin comprimir** (60,3 MB); el catálogo anuncia una descarga de 39 MB. El tamaño final de carpeta y ZIP se imprime al terminar cada compilación y depende de Python y las bibliotecas nativas: debe usarse esa medición antes de publicar.

No se incluyen detector, OCR, OpenCV, torch, CUDA, vídeos, capturas, dataset, estadísticas, configuración del usuario ni registros Excel existentes. La app crea sus datos propios en `%LOCALAPPDATA%\FortniteChestTracker`. El modelo y la imagen se leen desde los recursos incluidos; el reconocimiento de voz funciona sin conexión después de extraer el ZIP.

El paquete de Python de Vosk importa utilidades como requests, tqdm y srt; sus dependencias necesarias se incluyen además de Vosk, sounddevice, CFFI, Pillow y openpyxl. No se recogen paquetes completos del entorno de entrenamiento. El hook de sounddevice puede encontrar varias arquitecturas: el spec conserva solamente `libportaudio64bit.dll`, sin ASIO. Vosk necesita además sus DLL de GCC/MinGW.

## Automatización y revisión

`.github/workflows/windows-build.yml` compila manualmente o al subir una etiqueta `v*`, en Windows 2022 con Python y paquetes fijados. Descarga el ZIP oficial del modelo y verifica su SHA256 **antes** de extraerlo. Publica el ZIP y su archivo `.sha256` como artefactos de Actions durante 30 días. No crea una Release ni publica binarios automáticamente.

Para comprobar una descarga:

```powershell
Get-FileHash .\FortniteChestTracker-0.1.0-windows-x64.zip -Algorithm SHA256
```

Compara el resultado con el archivo `.sha256` de la misma compilación. Antes de compartir un binario, comprueba en un perfil limpio que abre, reconoce voz sin red, permite configurar/desactivar un atajo y guarda una partida sin necesitar Microsoft Excel.

El ejecutable actual **no está firmado**. Windows puede mostrar avisos de reputación o del editor. No se pide desactivar Microsoft Defender, SmartScreen ni otros controles del equipo; una distribución con firma requiere un certificado y un proceso de firma aparte.

Las versiones y entradas fijadas permiten repetir el proceso, pero el ZIP no promete igualdad de bytes entre compilaciones: incluye fechas de compilación y archivos generados. Consulta [licencias](LICENCIAS.md) y la [documentación oficial de spec files](https://pyinstaller.org/en/stable/spec-files.html).
