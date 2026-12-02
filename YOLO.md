# YOLO opcional para FortniteChestTracker

Para preparar ejemplos sin teclas durante el juego, utiliza el
[Importador offline de vídeos](VIDEO_IMPORTER.md), con miniaturas, revisión y
separación de sesiones. No interpreta la selección como detección de cofres.

Para recopilar capturas mientras juegas y revisarlas después, consulta
[Modo Enseñanza en Vivo](LIVE_TEACHING.md). Conserva las imágenes ya revisadas y
requiere aprobación manual de las cajas antes de incorporarlas al entrenamiento.

## Estado comprobado

Hay código de inferencia real con `ultralytics.YOLO.predict` y PyTorch, entrenamiento,
validación de objetos y adaptación a las máquinas temporales existentes. No se usan
predicciones aleatorias ni se reinterpretan las clases COCO como cofres.

**El repositorio no incluye vídeos, imágenes del dataset, anotaciones privadas ni
pesos Fortnite entrenados y validados.** Aporta tus propias grabaciones y revisa las
cajas antes de entrenar. Solo una revisión explícita aprueba una imagen sin cajas
como negativo; la cantidad de imágenes no garantiza una auditoría de entrenamiento lista.

La disponibilidad de CUDA depende de tu equipo y del entorno instalado; compruébala
con el comando de abajo. Las pruebas de adaptadores usan dobles explícitos y secuencias
de cajas sintéticas: prueban integración y seguridad, no precisión ni rendimiento real
de YOLO. Una evaluación final necesita vídeos de sesiones independientes.

## 1. Instalar el entorno de IA en Windows

Instala Python 3.12 de 64 bits desde [python.org](https://www.python.org/downloads/windows/).
Mantén `.venv` intacto y crea otro entorno desde PowerShell de VS Code:

```powershell
cd D:\FortniteChestTracker
py -3.12 -m venv .venv-yolo
.\.venv-yolo\Scripts\python.exe -m pip install --upgrade pip
.\.venv-yolo\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
.\.venv-yolo\Scripts\python.exe -m pip install -r requirements-yolo.txt
.\.venv-yolo\Scripts\python.exe -c "import torch; print(torch.__version__); print('CUDA:', torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')"
```

Elige `.venv-yolo\Scripts\python.exe` en **Python: Select Interpreter** de VS Code.
Si CUDA no está disponible, `--device auto` usa CPU; `--device cuda` informa el error
y no finge usar la GPU. Para instalar una variante exclusivamente CPU, usa el índice
`https://download.pytorch.org/whl/cpu` en lugar de cu128.

Fuentes oficiales: [instalación de PyTorch](https://pytorch.org/get-started/locally/),
[API Python Ultralytics](https://docs.ultralytics.com/usage/python/) y
[entrenamiento/reanudación](https://docs.ultralytics.com/modes/train/).
No se instala CUDA ni se modifica Fortnite desde el tracker.

## 2. Dataset y anotación manual

Estructura que generan las herramientas, sin borrar datasets anteriores. Estos
datos no se distribuyen en el repositorio:

```text
dataset/
  images/pool/*.jpg
  labels/pool/*.txt
  yolo_sources/                 # vídeos copiados con hash y procedencia
  yolo_manifest.json            # vídeo, tiempo, sesión, partición y revisión
  yolo_train.txt / yolo_val.txt / yolo_test.txt
  data.yaml                    # configuración YOLO (JSON válido como YAML)
```

Para extraer fotogramas de una grabación propia, sustituye la ruta del ejemplo:

```powershell
.\.venv\Scripts\python.exe yolo_dataset.py extract --video "C:\ruta\a\tus\videos\sesion-1.mp4" --session-id sesion-1 --interval 0.5
.\.venv\Scripts\python.exe yolo_dataset.py annotate
```

El muestreo elimina redundancia próxima dentro de cada vídeo y conserva fotogramas
cercanos a los eventos anotados. No transfiere etiquetas de eventos a cajas de objetos.
El anotador utiliza una ventana Tkinter redimensionable y maximizable, sin dependencias
adicionales. La imagen conserva su proporción y las instrucciones están en el panel lateral.
La rueda hace zoom sobre el cursor; arrastra con el botón derecho/central para desplazarte,
o selecciona «Mover imagen» para desplazar con el botón izquierdo. «Ajustar (0)» restaura la
imagen completa. Las coordenadas guardadas siempre corresponden a la imagen original.

En el panel lateral, o con 1–4, selecciona la clase y dibuja una caja arrastrando el botón izquierdo:

| Tecla | ID YOLO | Clase |
| --- | --- | --- |
| 1 | 0 | chest_closed: cofre cerrado visible |
| 2 | 1 | chest_open: cofre abierto visible |
| 3 | 2 | chest_sound_icon: símbolo de sonido específico de cofre |
| 4 | 3 | chest_highlighted: cofre resaltado identificable |

No marques pasos/disparos u otros símbolos blancos como cofre. El contorno de una caja,
el halo solo o un cofre totalmente oculto sin píxeles identificables no permiten inventar
una caja del cofre. Marca todos los objetos objetivo visibles de cada imagen.

«Guardar y revisar», G o Ctrl+S aprueban la revisión completa; sin cajas, aprueban un negativo.
Los botones Anterior/Siguiente o N/P permiten navegar. Las ediciones se guardan automáticamente
como borrador y cualquier edición invalida la aprobación anterior. El panel muestra imágenes
revisadas/total, imágenes con cajas/total y pendientes del dataset que hayas importado.
Selecciona una caja en la lista para eliminarla con Supr o cambiarla a la clase activa.
U quita la última caja, C limpia todas y Ctrl+Z deshace cambios, incluso una limpieza.
Q o la X cierran la ventana; Esc cancela el dibujo actual sin crear una caja.
Puedes volver con P para corregir. Abrir, ampliar o navegar no reescribe etiquetas existentes.
Para ediciones externas de un TXT, sincroniza antes de revisar de nuevo con G:

```powershell
.\.venv\Scripts\python.exe yolo_dataset.py sync-labels --id ID_DE_LA_IMAGEN
```

Los TXT siguen `class cx cy width height`, con coordenadas normalizadas. La exportación
incluye exclusivamente imágenes revisadas. No se toman TXT vacíos sin revisión como fondo.

## 3. Separar sesiones y comprobar suficiencia

Agrupa los clips de una misma partida como **una misma sesión**. No repartas sus
fotogramas entre entrenamiento y validación. Revisa y añade vídeos de partidas/sesiones
realmente independientes. Tras importar la sesión 1 del ejemplo anterior:

```powershell
.\.venv\Scripts\python.exe yolo_dataset.py assign --session-id sesion-1 --split train
.\.venv\Scripts\python.exe yolo_dataset.py extract --video "C:\ruta\sesion2.mp4" --session-id sesion-2
.\.venv\Scripts\python.exe yolo_dataset.py assign --session-id sesion-2 --split train
.\.venv\Scripts\python.exe yolo_dataset.py extract --video "C:\ruta\sesion3.mp4" --session-id sesion-3
.\.venv\Scripts\python.exe yolo_dataset.py assign --session-id sesion-3 --split val
.\.venv\Scripts\python.exe yolo_dataset.py extract --video "C:\ruta\sesion4.mp4" --session-id sesion-4
.\.venv\Scripts\python.exe yolo_dataset.py assign --session-id sesion-4 --split test
.\.venv\Scripts\python.exe yolo_dataset.py annotate
.\.venv\Scripts\python.exe yolo_dataset.py audit
.\.venv\Scripts\python.exe yolo_dataset.py export
```

La asignación afecta a la sesión completa. El auditor bloquea fugas de sesión, imágenes
idénticas/casi idénticas entre particiones y etiquetas modificadas sin revisión. No permite
reasignar el mismo vídeo a otra sesión para fabricar independencia. El fingerprint del
dataset se conserva en el entrenamiento y se comprueba al reanudar.

Mínimos operativos del script, **sin garantía de precisión**: dos sesiones con datos de
entrenamiento y una distinta de validación; por clase, 30 cajas en train y 10 en val,
repartidas en al menos 10/5 imágenes respectivamente; cada clase debe aparecer en dos
sesiones de train; al menos cinco imágenes negativas revisadas en train y en val.
Para un test final se requiere otra sesión, con las cuatro clases y negativos revisados.
Incorpora especialmente indicadores de otros sonidos, tormenta, oclusiones y cambios de HUD.

## 4. Entrenar y reanudar

```powershell
.\.venv-yolo\Scripts\python.exe train_yolo.py --audit
.\.venv-yolo\Scripts\python.exe train_yolo.py --device cuda --pretrained yolo11n.pt --imgsz 640 --epochs 60 --batch 4 --name fortnite
```

El segundo comando **se niega a entrenar con el dataset actual**, antes de importar
torch o descargar pesos. Cuando los datos sean suficientes, utiliza YOLO11n preentrenado
como punto de partida y adapta su cabeza a las cuatro clases. No se supone que COCO
reconozca cofres de Fortnite. Para símbolos pequeños puedes probar `--imgsz 960` y
reducir `--batch` si falta VRAM. No se alteran umbrales para fabricar más eventos.

Se guardan `runs/yolo/fortnite/weights/best.pt`, `last.pt`, checkpoints periódicos,
`tracker_run.json`, métricas por clase y manifiestos `*.tracker.json` con hash/procedencia.
Una clase ausente de evaluación obtiene métricas `null`, no el mAP global inventado.
No se voltean textos/HUD ni se mezclan cuatro escenas mediante mosaic.

Para reanudar una ejecución interrumpida, conservando sus parámetros y dataset:

```powershell
.\.venv-yolo\Scripts\python.exe train_yolo.py --device cuda --resume runs\yolo\fortnite\weights\last.pt
```

Si cambian etiquetas o particiones se exige una ejecución nueva. `--epochs`, `--imgsz`
y `--batch` configuran entrenamientos nuevos; resume conserva la configuración guardada.
Si el proceso termina antes de guardar un checkpoint, no se promete recuperación.

## 5. Ejecutar el tracker con pesos entrenados

Solo después de obtener pesos específicos del proyecto:

```powershell
.\.venv-yolo\Scripts\python.exe main.py --detector hybrid-ai --model runs\yolo\fortnite\weights\best.pt --device cuda --fps 30 --ai-infer-fps 5 --yolo-imgsz 640 --preview --preview-monitor 2 --confirm-window 5
```

`--detector yolo` usa localización IA y transiciones visuales sin OCR. `hybrid-ai`
añade OCR y las señales híbridas existentes. Se comparte una sola predicción YOLO por
fotograma entre los adaptadores físicos y de indicadores. Una clase de indicador blanco
específica se sigue temporalmente; no se convierten todos los símbolos blancos en cofres.
Se mantienen asociación, ambigüedad, deduplicación, sesiones en cero, partidas P/F,
SQLite, CSV y cierre seguro. Los pesos genéricos o sin manifiesto son rechazados.

Captura tiene objetivo de 30 FPS y la inferencia frecuencia independiente; el worker
mantiene un trabajo en curso y descarta fotogramas viejos. CUDA permite FP16; CPU es
alternativa. No se garantiza mantener 30 FPS en cualquier partida: observa captura e
inferencia en la previsualización. `--no-preview` permite capturar sin ventana.

Alternativa existente, disponible ahora sin entrenamiento ni torch:

```powershell
.\.venv\Scripts\python.exe main.py --detector hybrid --fps 30 --infer-fps 5 --preview --preview-monitor 2 --confirm-window 5
```

**Detectar un cofre no equivale a detectar un evento.** La apertura exige una transición
cerrado→abierto repetida y asociada al mismo objeto, o la confirmación OCR/híbrida.
Una pérdida puede ser cámara, oclusión o rango y no suma. Highlighted no equivale a closed.
Las cuatro clases YOLO no incluyen golpes, rotura, contenedor o soporte. Se conservan
sus análisis experimentales existentes, pero **las destrucciones automáticas siguen sin
activarse** hasta entrenar/validar las señales temporales adicionales en vídeos independientes.
Los candidatos ambiguos se conservan como indeterminados y no incrementan el total.

## 6. Evaluar objetos y eventos por separado

Objetos, diagnóstico en val o prueba final en test:

```powershell
.\.venv-yolo\Scripts\python.exe evaluate_yolo.py --model runs\yolo\fortnite\weights\best.pt --split val --device cuda
.\.venv-yolo\Scripts\python.exe evaluate_yolo.py --model runs\yolo\fortnite\weights\best.pt --split test --device cuda
```

Salida: precisión, recall, mAP50, mAP50–95 y métricas por clase. El test comprueba que
ni sesión ni vídeo se utilizaron en train/val. No hay mAP real medible hoy sin pesos y cajas.
Formato/fuentes oficiales: [dataset YOLO](https://docs.ultralytics.com/datasets/detect/)
y [métricas de validación](https://docs.ultralytics.com/modes/val/).

Eventos, usando vídeo de test importado y su JSON temporal revisado con `indicator_tools.py`:

```powershell
.\.venv-yolo\Scripts\python.exe evaluate.py --video "C:\ruta\sesion4.mp4" --truth "dataset\sesion4.events.json" --detector hybrid-ai --model runs\yolo\fortnite\weights\best.pt --device cuda --infer-fps 5 --final-evaluation --output diagnostics\yolo_events_test.json
```

El JSON debe identificar el archivo en `video`, contener `reviewed_exhaustive: true` y todos los eventos con `time` y
`kind: abierto/destruido`; para destrucciones se conserva el subtipo. Evalúa precisión,
recall, FP/FN por tipo de evento con emparejamiento uno a uno, separado del mAP de cajas.
La evaluación final rechaza vídeos no asignados a test o usados en train/val.
Sin `--final-evaluation` se marca como diagnóstico, sin presumir independencia.
No se escribe en SQLite al evaluar salvo que se solicite explícitamente una BD de replay.

## Pruebas y archivos

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

`test_yolo.py` verifica contratos de conversión/inferencia, CUDA/CPU, protección de pesos,
integridad del dataset, revisión, particiones, bloqueo de entrenamiento, transiciones y
deduplicación. Las pruebas originales permanecen. Los informes del estado inicial están
en `diagnostics/yolo_dataset_audit.json` y `diagnostics/yolo_training_blocked.txt`.

Módulos: `yolo_dataset.py`, `yolo_runtime.py`, `yolo_detector.py`, `train_yolo.py`,
`evaluate_yolo.py`. Integraciones en `main.py`, `visual_detector.py`, `evaluate.py`,
`preview.py` y `storage.py`. Dependencias opcionales en `requirements-yolo.txt`.
