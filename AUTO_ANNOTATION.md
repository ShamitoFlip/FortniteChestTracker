# Autoetiquetado revisable

Ejecuta desde la carpeta del proyecto en PowerShell. Se utiliza el entorno YOLO existente (Python 3.12). Las propuestas no alimentan el entrenamiento hasta confirmar la imagen completa.

```powershell
# Primera pasada: todos los fotogramas pendientes, con referencias visuales
.\.venv-yolo\Scripts\python.exe video_importer.py auto-label --device auto
# Lote corto opcional
.\.venv-yolo\Scripts\python.exe video_importer.py auto-label --limit 50 --max-gap 2
# Revisión, progreso y auditoría con código de salida 1 si está bloqueada
.\.venv-yolo\Scripts\python.exe video_importer.py review
.\.venv-yolo\Scripts\python.exe video_importer.py status
.\.venv-yolo\Scripts\python.exe video_importer.py audit
```

Las miniaturas muestran propuestas naranjas. Doble clic abre el editor; un clic dentro de una caja sugerida la acepta como borrador. También se puede seleccionar su fila y pulsar **Aceptar seleccionada** o **Rechazar seleccionada**. Las cajas aceptadas se corrigen eliminando la caja con Supr y dibujando la correcta, o cambiando su clase. **Guardar y siguiente** (Ctrl+Enter) confirma toda la imagen. Un negativo requiere confirmación explícita.

En la bandeja, Ctrl+clic selecciona varias imágenes (fondo amarillo). **Aprobar seleccionadas** acepta todas sus propuestas no rechazadas y confirma las imágenes tras una confirmación explícita. Incluye propuestas fuera del filtro: revisa todos los objetivos, no solamente la clase filtrada. **Negativos revisados** confirma imágenes sin cajas; no borra cajas existentes. La aprobación por lotes nunca modifica imágenes ya confirmadas.

El selector de clase y el valor numérico de confianza mínima filtran imágenes con propuestas coincidentes; pulsa Actualizar si escribes el número manualmente. La confianza es una puntuación sin calibrar. La cola prioriza incertidumbre, clases con pocos ejemplos confirmados y alterna videos/grupos de apariencia. Revisa también imágenes sin propuestas para encontrar falsos negativos.

## Referencias y propagación

Se leen recortes de objetos de imágenes confirmadas sin modificar sus archivos ni sus anotaciones: ORB/RANSAC para cofres y correspondencia de plantillas a varias escalas para indicadores. Se conservan los detectores visuales existentes. No se usan etiquetas de val/test como referencias para proponer etiquetas de entrenamiento. Las referencias no asignadas deben quedar en train si se utilizaron para guiar la revisión; prepara val/test con sesiones independientes. El OCR del HUD no se interpreta como caja de objeto. Esta versión no descarga un modelo de vocabulario abierto: usa referencias específicas del juego y evita equiparar una categoría genérica con los cuatro estados requeridos.

La propagación busca un recorte confirmado en imágenes cercanas del mismo video (por defecto hasta 2 segundos, como máximo dos vecinos). Exige apariencia fuerte y un máximo separado de otras coincidencias. Tolera traslación local; puede abstenerse ante escala, cámara, o cambios de estado. No encadena propuestas ni confirma resultados propagados.

Cada propuesta registra clase/caja normalizada, score, source, id, referencia cuando aplica y estado pending_review. Las propuestas YOLO registran el hash de pesos. Las predicciones se fusionan por clase e IoU; los rechazos sobreviven a las repeticiones. Las etiquetas confirmadas nunca se sobrescriben durante auto-label. El proceso guarda cada imagen y se reanuda omitiendo las ya procesadas. Los errores se pueden reintentar. El historial nuevo queda en dataset/video_imports/auto_history.json; no se reinician estadísticas previas. status muestra procesadas, propuestas almacenadas, aceptadas (coincidencia con cajas revisadas), pendientes, errores y auditoría con carencias por clase.

## Entrenamiento y ciclo activo

La auditoría existente conserva todos sus mínimos: 2 sesiones train y otra val; por clase 30 cajas/10 imágenes train y 10 cajas/5 imágenes val; cada clase en 2 sesiones train; 5 negativos en train y 5 en val; integridad y separación sin fugas. No se entrena mientras falle.

Consulta los identificadores de sesión en status y asigna sesiones reales completas antes de entrenar (sustituye los identificadores de ejemplo). No dividas un mismo video entre particiones ni muevas a evaluación las referencias utilizadas para guiar train.

```powershell
.\.venv-yolo\Scripts\python.exe yolo_dataset.py assign --session-id "SESION_TRAIN_1" --split train
.\.venv-yolo\Scripts\python.exe yolo_dataset.py assign --session-id "SESION_TRAIN_2" --split train
.\.venv-yolo\Scripts\python.exe yolo_dataset.py assign --session-id "SESION_VAL" --split val
.\.venv-yolo\Scripts\python.exe yolo_dataset.py assign --session-id "SESION_TEST" --split test
.\.venv-yolo\Scripts\python.exe train_yolo.py --audit
.\.venv-yolo\Scripts\python.exe train_yolo.py --device auto --epochs 60 --batch 4 --name auto_v1
.\.venv-yolo\Scripts\python.exe evaluate_yolo.py --model runs/yolo/auto_v1/weights/best.pt --split test --device auto --output diagnostics/auto_v1_test.json
.\.venv-yolo\Scripts\python.exe model_registry.py activate --model runs/yolo/auto_v1/weights/best.pt --validation diagnostics/auto_v1_test.json
# Segunda pasada: modelo validado + referencias, conservando propuestas/rechazos
.\.venv-yolo\Scripts\python.exe video_importer.py auto-label --detector yolo --model active --device auto --repeat
.\.venv-yolo\Scripts\python.exe video_importer.py review
```

La activación exige test independiente, las cuatro clases, negativos y métricas mínimas por clase (precision .8, recall .7, mAP50-95 .5). Auto-label con YOLO requiere el modelo activo validado. Usa umbral de propuesta .15 para incluir detecciones dudosas; no equivale a aceptarlas. Después de confirmar nuevos ejemplos, audita y entrena otro nombre de ejecución (auto_v2, etc.), evalúa y activa explícitamente. El ciclo es deliberadamente supervisado.

--device auto usa CUDA para YOLO si está disponible (RTX 3070 detectada en este equipo); --device cpu fuerza CPU. Los métodos ORB y de plantillas usan CPU incluso con --device cuda. No requieren PyTorch ni descargas de pesos para la primera pasada visual.

```powershell
.\.venv-yolo\Scripts\python.exe -m unittest test_auto_annotation test_video_importer test_yolo_annotator test_yolo -v
```
