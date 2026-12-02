# Arquitectura

## Aplicación de voz

`voice_counter.py` es el punto de entrada del contador flotante. Procesa opciones,
crea el contador, el reconocedor, el registro y la interfaz, y conecta sus eventos.
El inicio normal muestra el modo compacto con el micrófono pausado.

```text
Micrófono → voice_microphone → voice_commands → voice_overlay
                                              ↑          ↓
                            voice_shortcuts ──┘     voice_excel
                                                       ↕
                                                voice_report_view
```

| Módulo | Responsabilidad |
| --- | --- |
| `voice_counter.py` | Inicio, argumentos, composición de componentes, guardado y cierre. |
| `voice_commands.py` | Normalización y validación de órdenes, cantidades, tandas, total e historial de deshacer. |
| `voice_microphone.py` | Reconocimiento local Vosk en un hilo, entrada sounddevice, colas de eventos y generaciones de escucha. |
| `voice_setup.py` | Descarga explícita del modelo español y comprobación de sus archivos. |
| `voice_overlay.py` | Ventana Tk compacta/expandida, botones, estado del micrófono, animación, etiqueta P y temporizadores. |
| `overlay_art.py` | Carga y adaptación del arte del cofre, transparencia y fotogramas de animación. |
| `voice_diagnostics.py` | Presentación acotada de diagnósticos de órdenes y motivos de rechazo. |
| `voice_excel.py` | Registro `.xlsx`, períodos, revisiones, respaldos, identificadores y exportaciones. |
| `voice_report_view.py` | Editor oscuro de partidas y períodos, filtros y confirmaciones de borrado. |
| `voice_shortcuts.py` | Un atajo configurable, estado de teclas Windows, captura voluntaria y persistencia JSON. |
| `voice_shortcut_dialog.py` | Formulario para capturar, revisar, guardar o desactivar el atajo. |
| `app_paths.py` | Resolución de recursos del paquete y rutas de datos según ejecución desde código o ejecutable. |

El reconocedor emite eventos; la interfaz los drena con un temporizador de Tk.
Sólo los resultados finales que acepta `VoiceCounter` modifican el total. Los
resultados parciales sirven para mostrar actividad. Los identificadores de emisión
evitan contar dos veces el mismo resultado y las generaciones separan sesiones de
escucha. Eso controla el flujo de software; no acredita precisión acústica.

Las sumas, incluidas «bóveda», cantidades y tandas, se guardan como operaciones para
que Deshacer revierta una suma completa. Reiniciar vacía ese historial. El audio
se procesa en memoria local y no se guarda en archivos ni se envía a un servicio.

## Interfaz y atajos

La interfaz principal permanece en el hilo de Tk. Crear y cerrar el editor del
registro no cambia el total de la partida en curso. El callback `update_register`
sincroniza la cantidad de partidas guardadas y el destino de guardado.

El atajo consulta `GetAsyncKeyState` y cuenta la transición de suelto a pulsado.
No usa hooks, no reserva combinaciones y no envía entradas al juego. El sondeo
normal consulta el atajo elegido; el sondeo amplio sólo ocurre durante una captura
iniciada por el usuario. Se suspende al trabajar en controles de esta aplicación.
El diálogo conserva una propuesta en memoria hasta Guardar y cancela la captura
al cerrar. Mantener Intro después de capturarlo no confirma el guardado.

## Registro Excel

`ExcelMatchLog` conserva el libro principal y metadatos para períodos y el último
identificador emitido. Borrar filas no reutiliza ni renumera esos identificadores.
La etiqueta P usa la cantidad actual de filas, que puede diferir del último ID.

Las mutaciones validan la revisión que el usuario vio, trabajan con un archivo
temporal y reemplazan el destino tras escribir. Las ediciones, los renombrados y
los borrados conservan antes una copia del archivo original en `respaldo/`.
Si falla el respaldo o la escritura, se conserva el libro vigente. Si otra operación
cambia la revisión durante una confirmación, la interfaz refresca los datos.

Eliminar un período quita sus filas y metadatos juntos. Si era el destino activo,
el guardado vuelve al día actual automático. La fila «Todas · resumen» es un filtro
y no es un período eliminable. Las exportaciones crean otro libro con resumen y
una hoja por período; no reemplazan el registro principal.

## Recursos y datos del ejecutable

La distribución de Windows contiene `FortniteChestTracker.exe` y `_internal/`.
El modelo `vosk-model-small-es-0.42`, el arte y las bibliotecas se distribuyen como
recursos del paquete. Los avisos de terceros se conservan en `LICENSES/`.

Al ejecutar el binario, las rutas predeterminadas modificables están bajo
`%LOCALAPPDATA%\FortniteChestTracker`: el libro en `reportes/`, sus copias en
`reportes/respaldo/` y las preferencias en `voice_shortcuts.json`. Desde el código,
se mantienen los valores predeterminados relativos al proyecto. Los argumentos
explícitos, como `--excel-file` y `--shortcut-settings`, permiten otras rutas.

## Circuito experimental de visión y vídeo

Este circuito se conserva como herramientas de desarrollo independientes. No lo
ejecuta el inicio del contador de voz ni se incluye como detección del juego en
el paquete de voz.

| Área | Módulos principales |
| --- | --- |
| Captura y vista previa | `main.py`, `capture.py`, `preview.py`, `hotkeys.py`. |
| Estado y eventos | `storage.py`, `detector.py`, `session_report.py`, `report_stats.py`. |
| OCR y seguimiento | `visual_detector.py`, `windows_ocr.ps1`, `hud_rules.py`, `hybrid_detector.py`, `chest_indicator.py`. |
| Referencias y métricas | `reference_data.py`, `physical_chest.py`, `white_icon.py`, `observed_chests.py`, `destruction_detector.py`. |
| Recopilación y revisión | `recorder.py`, `review.py`, `live_teaching.py`, `teach_review.py`. |
| Importación y propuestas | `video_importer.py`, `video_review.py`, `frame_triage.py`, `auto_annotation.py`. |
| Dataset y modelos opcionales | `yolo_dataset.py`, `yolo_annotator.py`, `model_registry.py`, `train_yolo.py`, `train.py`, `temporal_model.py`. |
| Evaluación | `evaluate.py`, `evaluate_yolo.py`, `hybrid_audit.py`. |

Las bases SQLite, capturas, vídeos, datasets, calibraciones, diagnósticos y pesos
pertenecen a este circuito. Se excluyen de Git junto a los datos personales del
contador. No se atribuye precisión validada a detecciones experimentales ni se
infiere una apertura o destrucción únicamente por desaparecer un objeto.

Consulta [el índice del README](../README.md#herramientas-experimentales-de-visión-y-vídeo)
para los procedimientos de cada herramienta.

## Pruebas

Los archivos `test_voice_*.py` cubren órdenes, deduplicación, cantidades, tandas,
estado del micrófono, interfaz, registro, sincronización y atajos. Los tests de
micrófono y teclado usan dobles; los del registro usan libros temporales reales.
Los tests de interfaz usan Tk y pueden omitirse si no hay un entorno gráfico.
Las pruebas de las herramientas de vídeo viven junto a sus módulos.

La suite comprueba contratos y regresiones del software. La calidad del
reconocimiento en una partida requiere pruebas con el micrófono, voz y entorno
de uso; no se deduce de la cantidad de pruebas aprobadas.
