# Licencias y atribuciones

Este documento identifica componentes de terceros. No concede una licencia nueva al código propio de FortniteChestTracker ni declara que sus autores hayan elegido MIT u otra licencia.

| Componente | Licencia / fuente |
| --- | --- |
| Vosk API | Apache 2.0; [COPYING de Vosk 0.3.45](https://github.com/alphacep/vosk-api/blob/v0.3.45/COPYING) |
| vosk-model-small-es-0.42 | Apache 2.0 según el [catálogo oficial](https://alphacephei.com/vosk/models); se conserva su README original: Copyright 2022-2050 AC Technologies LLC |
| sounddevice | Aviso MIT incluido en el wheel instalado; [fuente](https://github.com/spatialaudio/python-sounddevice) |
| PortAudio | Licencia permisiva y copyright de Ross Bencina/Phil Burk; [texto oficial](https://github.com/PortAudio/portaudio/blob/v19.7.0/LICENSE.txt) |
| CFFI, Pillow, openpyxl y transitivas | Se conservan los textos del wheel de cada versión; consultar `DEPENDENCIES.json` y `LICENSES/` del paquete |
| Python y Tcl/Tk | Se conservan los avisos de la distribución de Python y `license.terms` de Tcl/Tk |
| libgcc / libstdc++ de Vosk | GPLv3 con [GCC Runtime Library Exception 3.1](https://www.gnu.org/licenses/gcc-exception-3.1.html) |
| winpthreads de Vosk | Se conserva [COPYING de MinGW-w64/winpthreads](https://github.com/mingw-w64/mingw-w64/blob/master/mingw-w64-libraries/winpthreads/COPYING) |
| Bootloader PyInstaller | Se conservan su licencia y excepción; [condiciones oficiales](https://pyinstaller.org/en/stable/license.html) |

`scripts/collect_licenses.py` reúne metadatos y archivos LICENSE/LICENCE/COPYING/NOTICE de las dependencias instaladas. Copia el aviso de Python y Tcl/Tk y conserva el README del modelo. Obtiene por HTTPS desde fuentes oficiales los textos que los wheels no aportan, incluidos Apache 2.0, PortAudio y GCC/MinGW; esta descarga ocurre durante la compilación. Si falta un texto obligatorio o una descarga falla, el empaquetado se detiene antes de crear el ZIP.

Cada ZIP lleva `THIRD_PARTY_LICENSES.md`, `DEPENDENCIES.json` y `LICENSES/` con textos completos. También se conserva el inventario de dependencias que el wheel de Vosk requiere para su instalación; no todos sus módulos se usan durante el reconocimiento local.

Fortnite y sus marcas pertenecen a sus respectivos titulares. El nombre del proyecto describe su uso; este contador no implica patrocinio ni afiliación de Epic Games. Las atribuciones del arte incluido deben conservarse si su autor o licencia las requiere; este documento no inventa una licencia para `assets/voice_chest.png`.
