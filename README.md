# Fortnite Chest Tracker

Contador flotante para Windows que suma cofres mediante órdenes de voz, botones o
un atajo elegido por el usuario. El punto de entrada de la aplicación es
`voice_counter.py`.

Abre compacto y con el micrófono pausado. Puedes decir **«cofre»** para sumar uno,
**«bóveda»** para sumar cinco o **«más dos»** para sumar una cantidad. El total es
manual: representa las órdenes aceptadas, no una detección automática del juego.

## Usar el ejecutable de Windows

1. Extrae **todo el ZIP** del paquete en una carpeta.
2. Conserva `FortniteChestTracker.exe` junto a `_internal/` y los demás archivos.
3. Abre `FortniteChestTracker.exe`, pulsa **⋯** y después **Escuchar**.
4. Prueba «cofre», «bóveda» y «deshacer» antes de empezar una partida.

El paquete incluye Python, el modelo español y el arte del contador. No necesitas
instalar Python, Microsoft Excel, CUDA ni un servicio de reconocimiento de voz.
El reconocimiento se realiza localmente; la aplicación no guarda grabaciones ni
envía audio a un servicio externo.

Código: [ShamitoFlip/FortniteChestTracker](https://github.com/ShamitoFlip/FortniteChestTracker).
Los paquetes completos para Windows y sus checksums se distribuyen desde
[Releases](https://github.com/ShamitoFlip/FortniteChestTracker/releases).
Consulta la [guía de uso](GUIA_USO.md) para los controles y la ubicación de tus datos.

**Estado de v0.1.0:** versión preliminar compilada, con 338 pruebas del código y
las rutas aprobadas. El diagnóstico desde Python verificó el modelo, arte, Tk,
PortAudio y Excel temporal sin grabar audio. Windows bloqueó el arranque del
ejecutable local y la validación remota no llegó a iniciarse. El ZIP conserva
`executable_test_status: not_validated` en `BUILD_INFO.json`; su ejecución todavía
necesita validación. No se modifican protecciones de Windows para probarlo.

## Funciones principales

| Control u orden | Resultado |
| --- | --- |
| «Cofre» / botón +1 | Añade un cofre. |
| «Bóveda» | Añade cinco en una operación. |
| «Más N» / «sumar N» | Añade una cantidad entera de 1 a 10.000. |
| «Uno dos tres» | Añade una tanda de tres; admite hasta diez números consecutivos desde uno. |
| «Deshacer» / ↶ | Revierte la última suma completa. |
| «Reiniciar contador» | Vuelve a cero y vacía el historial de deshacer. |
| «Guardar» | Registra la partida en Excel y vuelve a cero tras confirmar la escritura. |
| «Ver Excel» | Abre el editor integrado de partidas y períodos. |

El editor permite corregir partidas, agruparlas por día o período, eliminar un
período mediante su papelera con confirmación y exportar libros Excel. Conserva
respaldos antes de las correcciones y los borrados. La etiqueta **P** muestra cuántas
partidas permanecen guardadas; editar el registro conserva el contador en curso.

En **⋯ → Atajo…** puedes escoger una tecla, una combinación con Ctrl/Alt/Shift o
un botón del mouse, incluido X2. No hay un botón predeterminado activado. El atajo
no bloquea la acción que esa entrada tenga en el juego: elige una que no uses para
otra acción. Detalles en [VOICE_SHORTCUTS.md](VOICE_SHORTCUTS.md).

## Datos y recursos

En el ejecutable, los datos modificables se guardan bajo
`%LOCALAPPDATA%\FortniteChestTracker`:

- `reportes/cofres_por_partida.xlsx`: registro principal.
- `reportes/respaldo/`: versiones previas de las ediciones y los borrados.
- `voice_shortcuts.json`: atajo elegido.

El modelo de voz y `assets/voice_chest.png` se incluyen en `_internal/` y se leen
como recursos del paquete. Los informes y las preferencias se conservan separados
de esa carpeta. Al ejecutar desde el código, las rutas predeterminadas permanecen
junto al proyecto; los argumentos permiten elegir otras ubicaciones.

## Ejecutar desde el código

Se ha usado Python 3.12 en Windows. Desde la carpeta del proyecto:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-voice.txt
.\.venv\Scripts\python.exe voice_setup.py
.\.venv\Scripts\python.exe voice_counter.py
```

`voice_setup.py` descarga explícitamente el modelo español una vez. El modo de voz
usa Vosk, sounddevice, Pillow y openpyxl. Las herramientas de visión tienen sus
propios requisitos y no son necesarias para usar este contador.

Opciones útiles:

```powershell
.\.venv\Scripts\python.exe voice_counter.py --expanded
.\.venv\Scripts\python.exe voice_counter.py --list-devices
.\.venv\Scripts\python.exe voice_counter.py --device "Nombre del micrófono"
.\.venv\Scripts\python.exe voice_counter.py --manual
.\.venv\Scripts\python.exe voice_counter.py --show-report
.\.venv\Scripts\python.exe voice_counter.py --help
```

Las pruebas de voz, interfaz, registro y atajos usan entradas simuladas y archivos
temporales. Comprueban el comportamiento del programa; no miden la precisión del
micrófono con todos los acentos, dispositivos o niveles de ruido.

## Documentación

- [Guía de uso del ejecutable](GUIA_USO.md).
- [Comandos y opciones de voz](VOICE_COUNTER.md).
- [Registro editable y exportaciones](VOICE_REGISTER.md).
- [Atajo de teclado o mouse](VOICE_SHORTCUTS.md).
- [Arquitectura del proyecto](docs/ARQUITECTURA.md).
- [Publicación en GitHub](docs/PUBLICAR_GITHUB.md).
- [Compilar y distribuir Windows](docs/DISTRIBUCION.md) y [licencias y atribuciones pendientes](docs/LICENCIAS.md).
- [Cambios de la versión](CHANGELOG.md).

## Herramientas experimentales de visión y vídeo

El repositorio conserva un circuito independiente de captura, anotación y análisis
de vídeo. `main.py` pertenece a ese circuito; no es el inicio del contador por voz.
No se atribuye precisión validada a la detección de aperturas o destrucciones.
Observar un cofre o perderlo de vista no basta para concluir que se abrió.

- [Importación y revisión de vídeos](VIDEO_IMPORTER.md).
- [Enseñanza en vivo](LIVE_TEACHING.md).
- [Detector automático experimental](AUTOMATICO.md).
- [Detector híbrido y calibración](HIBRIDO.md).
- [Referencias visuales](REFERENCIAS_REALES.md).
- [Cofres observados](OBSERVADOS.md).
- [YOLO opcional](YOLO.md).
- [Clasificación de fotogramas](FRAME_TRIAGE.md).
- [Autoetiquetado revisable](AUTO_ANNOTATION.md).
- [Destrucción indirecta](DESTRUCCION_INDIRECTA.md).
- [Corrección de estadísticas](CORRECCION_ESTADISTICAS.md).

El overlay usa una ventana de Windows y el atajo consulta el estado de las teclas;
no se ofrece una garantía de compatibilidad con sistemas antitrampas. Para ver la
ventana sobre Fortnite puede ser necesario usar ventana sin bordes.

## Licencias de terceros

El [modelo español de Vosk](https://alphacephei.com/vosk/models)
`vosk-model-small-es-0.42` se distribuye bajo Apache 2.0. El paquete de Windows
conserva su licencia y los avisos de sus dependencias en `LICENSES/`.
Esta documentación no asigna una licencia nueva al código del repositorio.
