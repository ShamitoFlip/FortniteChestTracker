# Importador offline de vídeos para YOLO

El flujo recomendado ya no necesita teclas durante Fortnite: graba MP4, impórtalos,
revisa cajas y audita antes de entrenar. El Modo Enseñanza sigue disponible.
No se cambia `main.py`, SQLite de estadísticas, CSV históricos ni pesos existentes.

## 1. Colocar grabaciones e importar

Crea `training_videos/ejemplos/` y copia allí tus propios MP4. Los vídeos, datasets,
anotaciones y pesos no se distribuyen con el repositorio. Desde PowerShell de VS
Code, en la carpeta del proyecto:

```powershell
cd D:\FortniteChestTracker
.\.venv\Scripts\python.exe video_importer.py import --max-images 60 --interval 1
```

La entrada predeterminada es `training_videos/`. Busca MP4
recursivamente, incluidas extensiones en mayúsculas. Ejecútalo otra vez para incorporar
nuevos vídeos. El SHA-256 del archivo identifica grabaciones ya importadas, aunque
se renombren o copien; no vuelve a extraerlas ni reinicia anotaciones revisadas.
También reconoce grabaciones que ya hayas importado mediante `yolo_dataset.py`.
Cambiar `--max-images` no modifica importaciones anteriores.

Organiza **sesiones de juego realmente independientes**, no fragmentos de la misma
partida con nombres distintos:

```text
training_videos/
  sesion-01/partida-completa.mp4
  sesion-01/otro-clip-de-la-misma-sesion.mp4
  sesion-02/partida-completa.mp4
  sesion-03/clip.mp4
  sesion-04/clip.mp4
```

Todos los MP4 del primer nivel de una subcarpeta comparten `video-session:NOMBRE`.
Los MP4 sueltos de la carpeta principal se agrupan como `video-inbox`, incluso en
importaciones posteriores. Es deliberadamente conservador: no se pueden deducir
límites de partidas fiables ni independencia a partir de los nombres de archivo.
Si no utilizas carpetas, puedes agrupar una entrada completa explícitamente:

```powershell
.\.venv\Scripts\python.exe video_importer.py import --input "C:\ruta\a\tus\videos" --session-id sesion-real-01 --max-images 100 --interval 0.5
```

No pongas clips de la misma partida en carpetas/grupos distintos. Mover un vídeo
ya importado a otra carpeta no cambia su sesión ni partición; conserva su identidad.

No necesitas GPU ni dependencias nuevas para extraer o revisar: se reutilizan
OpenCV, NumPy y Tkinter. Las propuestas predeterminadas usan en CPU los detectores
existentes de referencias físicas ORB e indicadores de sonido, sin iniciar OCR.
Para acelerar la extracción puedes desactivarlas:

```powershell
.\.venv\Scripts\python.exe video_importer.py import --proposals off
```

Cuando exista un modelo Fortnite entrenado, también puedes proponer cajas con él:

```powershell
.\.venv-yolo\Scripts\python.exe video_importer.py import --proposals yolo --model RUTA_A_PESOS_ENTRENADOS.pt --device cpu
```

No se usa un modelo COCO genérico como si reconociera cofres. `--model active` exige
que hayas entrenado, evaluado y activado una versión en tu registro de modelos;
el repositorio no proporciona una versión activa validada. La inferencia YOLO es
opcional y necesita el entorno de IA de [YOLO.md](YOLO.md); CPU sigue siendo la opción
predeterminada.

## 2. Qué selecciona el importador

Se recorre el vídeo con OpenCV y se muestrea cada `--interval` segundos. Se conserva
un conjunto acotado de representantes temporales, priorizando cambios de apariencia
y detalle. Después se busca variedad de apariencia, color, iluminación y tiempo, con
un refuerzo para fotogramas que tengan propuestas visuales. Se guardan como máximo
`--max-images` por vídeo (1–1000). Una grabación estática puede producir solo una imagen.

Se comprueban hashes de píxeles y semejanza perceptual con diferencias locales/color;
no se eliminan escenas solo por compartir un hash pequeño. Aun así es una heurística:
puede perder cambios sutiles, ángulos interesantes o un cofre que aparezca brevemente.
Entre vídeos se omiten imágenes guardadas exactamente iguales, conservando referencias
de procedencia para no ocultar relaciones entre sesiones. Los parecidos entre vídeos
se notifican y agrupan conservadoramente; no se eliminan automáticamente por un hash
perceptual que podría confundir objetos diferentes.
La variedad de ángulos/tamaños/distancias se aproxima mediante apariencia; no existe
un estimador validado de esas propiedades. En partidas largas, aumenta el máximo o
prepara clips más cortos. Bajar `--interval` ayuda con avisos breves, con más coste de CPU.

**Seleccionar un fotograma NO significa detectar un cofre.** Movimiento de cámara,
menús, tormenta y otras acciones también generan cambios. Una propuesta puede fallar.
Las imágenes entran con `boxes: []` y `reviewed: false`; las propuestas se guardan en
metadatos independientes y nunca cuentan como etiquetas ni negativos aprobados.

## 3. Revisar por lotes

```powershell
.\.venv\Scripts\python.exe video_importer.py review
```

La bandeja muestra miniaturas paginadas con estado, segundo del vídeo y cantidad de
propuestas/cajas. Filtros: Pendientes, Revisadas, Descartadas y Todas. Por defecto
muestra solo imágenes del importador; `review --all` incluye también el dataset previo.

- Ratón o flechas: seleccionar; Enter/doble clic: anotar.
- RePág/AvPág o botones: cambiar de página; Espacio: reproducir contexto original.
- Supr/Descartar: retirar un ejemplo del entrenamiento, sin destruir archivos.
  Restaurar permite revisarlo de nuevo. Esta acción se limita a imágenes del importador.
- Dentro del anotador: 1–4 seleccionan clase; arrastrar dibuja; rueda amplía;
  botón derecho/central desplaza. Supr elimina la caja seleccionada y Ctrl+Z deshace.
- Las propuestas se dibujan en naranja discontinuo. **Usar sugerencias** las acepta
  como borrador; corrige cualquier error y marca todos los objetos objetivo visibles.
- G o Guardar y revisar confirma la imagen; N/P navegan. Ctrl+Enter o Guardar y siguiente
  confirma y avanza. Cerrar conserva borradores sin aprobarlos.
- Para negativos sin objetos, marca explícitamente **Confirmo negativo sin objetos**
  y guarda. Una propuesta falsa no implica que toda la imagen sea negativa.

Se mantienen exactamente las clases y sus IDs existentes:

| ID | Clase |
| --- | --- |
| 0 | `chest_closed` |
| 1 | `chest_open` |
| 2 | `chest_sound_icon` |
| 3 | `chest_highlighted` |

Los borradores y confirmaciones usan el escritor protegido de `yolo_dataset.py`.
Las 60 imágenes ya revisadas conservan IDs, cajas y fuentes. Ningún ejemplo nuevo
sobrescribe sus imágenes o etiquetas. Si dos editores cambian la misma anotación,
se rechaza el guardado desactualizado y debes volver a abrirla.

## 4. Secuencias de apertura y destrucción

**Ver segmento / etiquetar evento** reproduce aproximadamente tres segundos anteriores
y posteriores al fotograma, sin audio. Puedes pausar, repetir y avanzar/retroceder un
segundo. La casilla de tiempo indica el centro del evento que etiquetarás: ajústala al
instante observado. Elige abierto, destruido, indeterminado o negativo. Para destruido
puedes elegir DIRECTA, CONTENEDOR o SOPORTE; para los demás deja SIN_ESPECIFICAR.

**Guardar secuencia ±3s** exporta AVI MJPG y JSON a `dataset/video_events/`. También
hay un comando reproducible; el `source-id` aparece en el manifiesto o informe de importación:

```powershell
.\.venv\Scripts\python.exe video_importer.py sequence --source-id HASH_DEL_VIDEO --time 42.5 --kind destruido --subtype SOPORTE --before 3 --after 3
```

Se conserva la referencia al vídeo, sesión, partición al anotar, fotogramas originales,
hora, subtipo y marca de revisión humana. El ancho del clip se limita a 1280 y no
incluye audio. El vídeo original permanece intacto. Repetir exactamente la misma
anotación reutiliza su secuencia. La escritura de un clip puede tardar unos segundos.

Una etiqueta temporal **no** crea una clase YOLO, no propaga cajas a otros fotogramas
y no incrementa contadores. Debes comprobar evidencia real; la aparición de objetos o
la desaparición de un halo no prueban por sí solas una apertura/destrucción.
Las secuencias aún no entrenan automáticamente un clasificador temporal.

## 5. Particiones y resumen

La importación asigna sesiones nuevas completas, inicialmente dos grupos train, uno
val y otro test, y después busca una proporción aproximada 70/15/15. La proporción
cuenta sesiones, no imágenes; los grupos conectados por duplicados cuentan juntos.
No garantiza balance de clases ni un dataset listo.
No mueve fuentes antiguas ni grupos ya asignados.

Los posibles duplicados perceptuales entre grupos se conectan conservadoramente para
mantenerlos en una sola partición. Si están relacionados con fuentes antiguas sin
partición o con particiones incompatibles, la nueva fuente queda `unassigned` y se
informa del conflicto. No se reasigna historial para ocultar una fuga. Un HUD parecido
puede causar falsos avisos de semejanza; requiere inspección, no prueba identidad.

```powershell
.\.venv\Scripts\python.exe video_importer.py status
.\.venv\Scripts\python.exe video_importer.py audit
```

El resumen incluye vídeos nuevos/previos, imágenes extraídas, pendientes, descartadas,
revisadas, cajas por clase, negativos, sesiones por partición, posibles duplicados
(hasta 200 ejemplos detallados y recuento completo) y la auditoría original.
`audit` devuelve código 1 cuando todavía no está listo, además de explicar los motivos.

`dataset/video_imports/last_import.json` registra importados, omitidos y errores;
`split_report.json` explica asignaciones y duplicados. Puedes reintentar asignaciones
pendientes con `video_importer.py split`, después de resolver su causa.
Para una decisión explícita sobre una sesión completa, se conserva la herramienta:

```powershell
.\.venv\Scripts\python.exe yolo_dataset.py assign --session-id inicial-sesion-1 --split train
```

Esa orden es opcional y modifica únicamente la partición de esa sesión, no sus cajas.
El importador no la ejecuta sobre las 60 imágenes anteriores. No dividas los cinco
vídeos iniciales entre train/val como si fueran sesiones independientes.

## 6. Entrenar solo cuando esté listo

`audit.ready` debe ser true y `integrity_errors` debe estar vacío. Se mantienen los
mínimos de `train_yolo.py`: dos sesiones train y otra val independiente, 30 cajas por
clase en train y 10 en val, variedad de fotogramas, presencia en dos sesiones train y
cinco negativos revisados por partición train/val. Cumplirlos no demuestra precisión.
Las clases raras, como cofre abierto, deben recopilarse y revisarse deliberadamente.

Cuando termines de jugar y hayas instalado el entorno opcional de [YOLO.md](YOLO.md):

```powershell
.\.venv-yolo\Scripts\python.exe teach.py train --name videos_candidate_01 --device cuda --epochs 60 --imgsz 640 --batch 4
```

Se reutiliza `teach.py` → `train_yolo.py`, que bloquea antes de cargar PyTorch si
faltan requisitos. `--device cuda` usa CUDA cuando está disponible; `--device cpu`
permite CPU. Usa un nombre nuevo para conservar las ejecuciones anteriores. No hay
entrenamiento automático durante importación, revisión ni partidas.

La validación independiente y activación/reversión siguen el registro de modelos
descrito en [LIVE_TEACHING.md](LIVE_TEACHING.md): no se reemplaza ningún `best.pt`
desde el importador y no se activa un modelo por haber terminado de entrenar.

## Archivos y límites operativos

- Se archiva una copia por hash en `dataset/yolo_sources/`, reutilizando el importador
  existente. Esto consume espacio adicional al de los MP4 originales.
- Imágenes y etiquetas nuevas: `dataset/images/video_imports/` y `labels/video_imports/`.
  El manifiesto principal guarda procedencia, selección y propuestas sin aprobar.
- Las imágenes idénticas omitidas no se incluyen como ejemplos del manifiesto;
  pueden quedar copias intermedias en disco que no se utilizan para entrenar.
- Cada vídeo se publica en el manifiesto al completar su extracción. Si falla o se
  interrumpe antes, puede dejar archivos privados/huérfanos reutilizables al reintentar;
  no se marca el vídeo como completado. Si ya estaba publicado, conserva sus IDs y
  la siguiente importación termina las asignaciones pendientes.
- Graba archivos terminados: no importes un MP4 mientras el grabador aún lo escribe.
  OpenCV debe poder decodificar el códec; un archivo dañado se informa y se continúa
  con los demás. Vídeos de frecuencia variable usan los tiempos nominales de OpenCV,
  que pueden diferir de los tiempos de audio/reloj del grabador.
- El procesamiento es offline y puede tardar con partidas largas. No garantiza
  encontrar todos los cofres ni todos los estados; requiere revisión y vídeos variados.
- No se usa memoria del juego, inyección, automatización del jugador ni evasión.

Pruebas:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

Autoetiquetado incremental, revisión por lotes y ciclo activo: consulta AUTO_ANNOTATION.md.

Clasificación de fotogramas, negativos con vista previa y recuperación de descartes: consulta FRAME_TRIAGE.md.
