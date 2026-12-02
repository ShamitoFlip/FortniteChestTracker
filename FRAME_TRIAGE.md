# Clasificación y limpieza revisable de fotogramas

Ejecuta desde la carpeta FortniteChestTracker en PowerShell. No se necesita un modelo entrenado para la pasada visual.

```powershell
# Analizar todos los pendientes. Solo descarta automáticamente fallos técnicos claros.
.\.venv-yolo\Scripts\python.exe video_importer.py classify --device auto --discard-invalid

# Alternativa por lotes; repetir el mismo comando continúa con los siguientes 50
.\.venv-yolo\Scripts\python.exe video_importer.py classify --limit 50 --device auto --discard-invalid

# Revisar, consultar resumen y comprobar auditoría de entrenamiento
.\.venv-yolo\Scripts\python.exe video_importer.py review
.\.venv-yolo\Scripts\python.exe video_importer.py status
.\.venv-yolo\Scripts\python.exe video_importer.py audit
```

Sin `--discard-invalid`, las imágenes técnicamente inválidas solo se clasifican. `--repeat` vuelve a ejecutar el detector; normalmente se reutilizan los análisis compatibles de autoetiquetado. El cambio de referencias/modelo o de configuración invalida la caché de clasificación. Los errores no se marcan como completados y se reintentan. Se guarda cada imagen antes de continuar, de modo que Ctrl+C no pierde lo ya procesado. El primer barrido completo puede tardar: las referencias ORB y las plantillas usan CPU, incluso con `--device auto`. YOLO utiliza CUDA cuando hay un modelo validado activo.

```powershell
# Después de validar y activar un primer modelo: nueva pasada con YOLO
.\.venv-yolo\Scripts\python.exe video_importer.py classify --detector yolo --model active --device auto --repeat --discard-invalid
```

| Grupo | Criterio de esta versión | Acción |
|---|---|---|
| `possible_chest` | Cajas en borrador o propuestas con puntuación >= .60 | Revisar cajas y confirmar/corregir |
| `uncertain` | Propuestas débiles, evidencia cercana, visibilidad limitada o ausencia de evidencia suficiente | Revisar individualmente; no confirmar como negativo por lotes |
| `negative_candidate` | Sin propuestas activas ni evidencia cercana, buena visibilidad y contexto analizado antes/después sin detecciones, o semejanza fuerte con un negativo humano del mismo video | Candidato sin verificar; confirmar solo tras vista previa |
| `invalid` | No se puede decodificar, falta el archivo, resolución inferior a 32 px, o fotograma negro prácticamente uniforme | Descarte reversible opcional |

Los umbrales son heurísticos, no probabilidades calibradas. Una imagen sin detecciones, por sí sola, queda dudosa. Una escena oscura con contenido visible o una imagen borrosa no se descartan automáticamente. Si una imagen cambió respecto a su hash de importación, se informa un error y se exige corregir/reimportar antes de clasificarla. Los borradores con cajas se conservan incluso si su imagen resulta inválida; no se descartan automáticamente.

La detección usa las propuestas existentes, recortes confirmados como referencias y propagación temporal desde vecinos confirmados del mismo video. Las propuestas rechazadas no reaparecen por repetición. Los recortes históricos y sus etiquetas permanecen intactos. Las referencias val/test no se incorporan al detector de referencias de entrenamiento. La clasificación no cambia las particiones ni las sesiones.

En la interfaz, **Pendientes** ordena posibles cofres, dudosos y candidatos negativos. También hay filtros individuales, **Inválidas**, **Descartadas** y los filtros de clase/confianza existentes. Las miniaturas conservan las cajas sugeridas; abre una imagen con doble clic para aceptar propuestas, rechazarlas o dibujar/corregir cajas.

Por defecto se agrupan imágenes casi idénticas. La comparación verifica apariencia gris/color y coincidencia de propuestas; solo agrupa dentro del mismo video y grupo. **Ver similares** permite mostrar todos los archivos. Si el representante ya no está en la vista, sus similares reaparecen. No se elimina ningún archivo, no se descartan duplicados y no se heredan etiquetas ni revisiones del representante. La reducción de trabajo real depende de cuánta redundancia exista: se conserva una comparación estricta para no ocultar cambios pequeños arbitrariamente.

Para confirmar negativos:

1. Abre **Posibles negativos**. Usa **Muestra diversa (12)** para seleccionar representantes variados, o Ctrl+clic para seleccionar un lote concreto.
2. La muestra favorece novedad visual, videos distintos y contornos rectangulares. Estos últimos son una pista para priorizar posibles cajas/contenedores difíciles, no una clasificación semántica validada.
3. Pulsa **Negativos revisados**. Se abre una vista previa independiente con todas las imágenes seleccionadas, incluso si proceden de varias páginas/filtros. Un clic amplía cada imagen.
4. Recorre todas las páginas y marca **He revisado cada imagen...**. Solo entonces se habilita **Confirmar negativos**. Cancela si ves un posible objetivo y revísalo individualmente.
5. Solo las imágenes realmente seleccionadas y previsualizadas se confirman; los similares ocultos quedan pendientes. Se vuelve a comprobar el estado, hash de imagen y archivo de etiquetas antes de guardar. Si cambió cualquier elemento del lote, no se confirma ninguno.

La selección diversa deja el resto pendiente; no añade cientos de negativos repetidos al entrenamiento. Los negativos difíciles con propuestas débiles permanecen dudosos y requieren inspección individual. No hay un comando de confirmación automática de negativos.

Para recuperar descartes:

```powershell
# Restaurar una imagen concreta: usa el ID completo del manifiesto o last_triage.json
.\.venv-yolo\Scripts\python.exe video_importer.py restore --id "ID_COMPLETO"

# Restaurar solo las descartadas automáticamente por invalidez técnica
.\.venv-yolo\Scripts\python.exe video_importer.py restore --auto-invalid
```

También puedes elegir **Descartadas**, seleccionar una miniatura y pulsar **Restaurar**. Regresa sin verificar: restaurar no confirma ni repara una imagen corrupta. Los descartes anteriores/manuales no se incluyen en `--auto-invalid`. Una inválida restaurada explícitamente no vuelve a descartarse de forma automática; se respeta la decisión humana. Los motivos y acciones de descarte/restauración se conservan en `video_import.discard_history`. Las imágenes confirmadas están protegidas frente al descarte.

El resumen de `status` incluye grupos pendientes, no analizadas, propuestas pendientes, negativos confirmados, similares agrupadas y descartes reversibles. El último informe está en `dataset/video_imports/last_triage.json`; el historial nuevo se añade a `triage_history.json`. El manifiesto conserva los resultados y sus motivos bajo `video_import.triage`; imágenes, etiquetas, estadísticas históricas y fuentes existentes permanecen en sus ubicaciones.

La auditoría y los mínimos de entrenamiento siguen siendo obligatorios. Las candidatas y dudosas nunca cuentan como negativos de entrenamiento sin confirmación humana. Consulta AUTO_ANNOTATION.md para el entrenamiento y la validación de YOLO.

```powershell
.\.venv-yolo\Scripts\python.exe -m unittest test_frame_triage test_auto_annotation test_video_importer -v
```

## Conflictos concurrentes y recuperación de errores

La clasificación relee cada fila antes de analizarla: no compara con una copia antigua del inicio del lote. Antes de guardar conserva la comparación de toda la fila, comprueba el contexto de sesión/referencias temporales y verifica de nuevo el SHA-256 del archivo. La imagen se decodifica del mismo buffer del que se obtiene la huella. Nunca se mezclan predicciones calculadas con un estado antiguo y cambios nuevos del editor.

Si cambia el manifiesto, el contexto o hay contención de escritura, se vuelve a leer y se reintenta como máximo dos veces (tres intentos en total). Puedes configurar `--max-retries 0` hasta `--max-retries 5`. Si una imagen se confirma o descarta en otra ventana, se omite y se conserva la decisión humana. Solo se permite una ejecución de classify por dataset, pero la interfaz puede seguir guardando durante la inferencia.

Un conflicto persistente se registra y se continúa con la siguiente imagen. La fila fallida no se reagrupa, revisa, confirma como negativa ni descarta por ese fallo. Los cambios físicos que no coincidan con la huella de importación requieren recuperar/reimportar el archivo; no se consideran motivos para aceptar una versión modificada. Si el archivo desaparece durante la inferencia, tampoco se convierte en descarte técnico al reintentar.

Los errores pendientes se guardan inmediatamente en `dataset/video_imports/triage_pending_errors.json`, incluso antes de terminar el lote. El historial conserva los informes anteriores. Cada informe nuevo distingue `processed`, `resumed_skipped`, `concurrent_skipped`, `failed`, `deferred` y `retries`; los conflictos registran su tipo, intento y campos cambiados cuando corresponde. Una ejecución interrumpida conserva lo ya publicado por imagen; el siguiente arranque verifica y omite los avances compatibles, y reintenta los errores pendientes aunque tuvieran una clasificación anterior.

```powershell
# Reanudar todos los pendientes sin volver a analizar los completados compatibles
.\.venv-yolo\Scripts\python.exe video_importer.py classify --device auto --discard-invalid

# Reintentar únicamente los errores registrados
.\.venv-yolo\Scripts\python.exe video_importer.py classify --retry-errors --max-retries 2 --device auto --discard-invalid

# Revisar únicamente un ID; --repeat fuerza ese reanálisis concreto
.\.venv-yolo\Scripts\python.exe video_importer.py classify --id "ID_COMPLETO" --repeat --device auto
```

No uses `--repeat` para una reanudación habitual: está destinado a recalcular intencionalmente los análisis. El informe completo queda en `dataset/video_imports/last_triage.json` y el resumen de status incluye la cantidad de errores pendientes. Un negativo no se puede confirmar por lotes mientras tenga un error pendiente.
