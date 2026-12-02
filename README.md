# Fortnite Chest Tracker

Contador flotante para Windows que suma cofres mediante órdenes de voz, botones o
un atajo elegido por el usuario. El punto de entrada de la aplicación es
`voice_counter.py`.

Abre compacto y con el micrófono pausado. Puedes decir **«cofre»** para sumar uno,
**«bóveda»** para sumar cinco o **«más dos»** para sumar una cantidad. El total es
manual: representa las órdenes aceptadas, no una detección automática del juego.

## Ejecutable único para Windows — v0.2.0

La nueva distribución usa un solo archivo:
`FortniteChestTracker-0.2.0-windows-x64.exe`, de aproximadamente **74 MiB**.
El ejecutable está compilado y aprobó una prueba de ejecución aislada. No necesita
una carpeta `_internal/` externa ni archivos de ayuda junto al ejecutable.

[Descargar el ejecutable único v0.2.0](https://github.com/ShamitoFlip/FortniteChestTracker/releases/download/v0.2.0/FortniteChestTracker-0.2.0-windows-x64.exe).

1. Abre el `.exe`, pulsa **⋯** y después **Escuchar**.
2. Prueba «cofre», «bóveda» y «deshacer» antes de empezar una partida.
3. Abre **⋯ → Ayuda y licencias** para consultar la guía y los avisos incluidos.

El archivo incorpora Python, el modelo español, las bibliotecas y el arte del cofre.
Al abrir, PyInstaller extrae los recursos a una carpeta temporal de Windows; esto
es parte normal del arranque y no instala Python en el equipo. La apertura puede
tardar mientras se preparan esos recursos.

No necesitas instalar Python, Microsoft Excel ni CUDA. El reconocimiento se
realiza localmente; la aplicación no guarda grabaciones ni envía audio a un servicio
externo. Los informes y las preferencias sí se escriben al guardar o configurar,
en la ubicación de datos indicada abajo.

Código: [ShamitoFlip/FortniteChestTracker](https://github.com/ShamitoFlip/FortniteChestTracker).
Las versiones publicadas para Windows y sus checksums se encuentran en
[Releases](https://github.com/ShamitoFlip/FortniteChestTracker/releases).
Los archivos de checksum e informe de validación son opcionales; para ejecutar
la aplicación sólo necesitas el `.exe`.
Consulta la [guía de uso](GUIA_USO.md) para los controles y la ubicación de tus datos.

**Alternativa v0.1.0:** conserva el formato carpeta: extrae todo el ZIP y mantén
`FortniteChestTracker.exe` junto a `_internal/`.

La prueba del candidato v0.2.0 utilizó una copia que contenía únicamente el `.exe`,
con PATH limitado a Windows y sin variables de configuración de Python. Verificó
modelo, interfaz, cofre, deshacer +5, ayuda/licencias, biblioteca de audio y Excel
temporal, con salida 0 y sin grabar audio. Se aprobaron 346 pruebas del código.
No se ha probado en otro PC ni en una máquina virtual sin Python instalado; la
validación remota de CI sigue pendiente. Estos controles no miden precisión acústica.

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

En v0.2.0 el modelo de voz, `assets/voice_chest.png`, la guía y las licencias van
dentro del `.exe` y se leen desde los recursos extraídos temporalmente al abrir.
Tus datos permanecen en `%LOCALAPPDATA%\FortniteChestTracker` aunque cierres,
muevas o actualices el ejecutable en el mismo equipo y perfil de Windows. En
v0.1.0 los recursos están en `_internal/` junto al `.exe`.

Al ejecutar desde el código, las rutas predeterminadas permanecen junto al proyecto;
los argumentos permiten elegir otras ubicaciones.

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
- [Cambios y validación del ejecutable único v0.2.0](docs/RELEASE_NOTES_SINGLEFILE.md).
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
`vosk-model-small-es-0.42` se distribuye bajo Apache 2.0. El ejecutable único conserva
su licencia y los avisos de las dependencias como recursos incluidos; se consultan
en **Ayuda y licencias**. La variante carpeta los conserva en `LICENSES/`.
Esta documentación no asigna una licencia nueva al código del repositorio.
