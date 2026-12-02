# Referencias reales: símbolo blanco, halo y cofre físico

## Ejecutar

```powershell
.\.venv\Scripts\python.exe main.py --detector hybrid --preview --monitor 1 --preview-monitor 2 --fps 30 --infer-fps 4 --preview-fps 15 --indicator-roi 0 0 1 1 --indicator-radii 0 2
```

Dale el foco a Fortnite. Q/q/ESC/X o Ctrl+C cierran. No hacen falta teclas para
contar. El modo `hud` sigue disponible para usar solo la ruta OCR anterior.

## Referencias que se incorporaron de verdad

En `capturas/` se encontraron 14 PNG, no ocho. Se importaron copias sin modificar
los originales en `dataset/references/media/`, identificadas por SHA-256 para no
duplicarlas. Ocho capturas se usaron para crear plantillas; seis no se exportaron
a plantillas y se usan para comprobaciones. Son imágenes conocidas de la misma
sesión, NO un conjunto de validación independiente.

Las anotaciones están en `dataset/references/annotations/`. La procedencia y
selección están en `calibration/real_reference_plan.json`, y los recortes aprobados
en `calibration/templates/`. Se distinguen explícitamente:

- `sound_chest`: glifo compacto blanco con barra inferior y resplandor/arco.
- `physical_marker`: marcador blanco de cofre sobre una silueta resaltada. Es
  negativo para el detector de sonido, no una segunda detección del halo.
- `closed` / `open`: cuerpo físico con estado reconocible.
- `highlighted`: silueta resaltada u oculta, sin deducir si su tapa está abierta.
- `other_indicator` / `negative`: regiones que no son el objetivo.

Las capturas son recortes de tamaños distintos, no fotogramas completos. Los
recortes de símbolos se comparan en escala de píxel y se ajustan con `--hud-scale`;
no se supone erróneamente que un recorte de 580 píxeles fuese toda la pantalla.

## Qué hace el detector

`white_icon.py` separa el blanco de la luz difusa, compara la forma con recortes
reales, comprueba la barra inferior y exige resplandor compatible. Incluye los
cambios de tono observados bajo la tormenta. No clasifica por píxeles amarillos
solos. Si todo el fondo es dorado y el halo resulta ambiguo, la pista no sirve
como corroboración fuerte. Se buscan varios componentes simultáneamente y se
reutiliza el seguimiento temporal existente.

`physical_chest.py` usa puntos ORB, correspondencias, homografía RANSAC y semejanza
de apariencia sobre los recortes. Reconoce referencias de cerrado, abierto y
algunas siluetas grandes resaltadas. Si compiten estados, devuelve indeterminado.
**No es un modelo neuronal entrenado**. Está limitado al aspecto y perspectivas
de los ejemplos (principalmente este cofre dorado con gemas); no generaliza de
forma demostrada a todos los tipos de cofre. Los objetos pequeños, muy ocultos o
sin textura fallan con frecuencia. Si no hay píxeles del objeto, no lo inventa.

El cuerpo resaltado amarillo se analiza como objeto físico. No se utiliza como
plantilla del símbolo de sonido. El resplandor no determina por sí solo apertura,
destrucción ni identidad física permanente de un cofre.

## Fusión temporal y estadísticas

Se conserva la apertura OCR original: interacción previa + dos observaciones de
COFRE/PE. También se puede confirmar una lectura OCR fuerte con una evidencia
independiente compatible:

- Una pista única de sonido estable que se pierde en la ventana correcta, sin
  cámara brusca, ambigüedad ni señales de daño incompatibles.
- O una misma pista física observada cerrada y luego abierta repetidamente, con
  correspondencias fuertes, sin ruptura de cámara y dentro de la ventana temporal.

Un objeto abierto encontrado por primera vez no cuenta como apertura. Tampoco
suma una silueta resaltada ni la desaparición del halo. Los IDs consumidos y el
bloqueo del aviso OCR evitan repetir el mismo evento mientras se conserva la pista.
Tras giros grandes, cambios de escena o pérdidas prolongadas no se garantiza una
identidad mundial del objeto; no se presenta ese seguimiento como SLAM.

La máquina de destrucción exige investigar cerrado previo, daño, pérdida del
objeto/soporte, ausencia de apertura y señales adicionales. Con las imágenes
estáticas actuales NO se puede validar esa secuencia. **No se emiten destrucciones
automáticas**; los casos insuficientes van a INDETERMINADO.

SQLite conserva `events` y los contadores históricos. Se añade `physical_tracks`
para el seguimiento nuevo; los casos indeterminados siguen separados. Son casos
sin resolver, no cofres confirmados y no incrementan el total de cofres.

## Importar, marcar y evaluar tus datos

Importar fotos o vídeos devuelve sus IDs:

```powershell
.\.venv\Scripts\python.exe reference_data.py import --split calibration "capturas\Captura de pantalla 2026-11-12 000418.png"
.\.venv\Scripts\python.exe reference_data.py import --split evaluation "C:\videos\nueva_partida.mp4"
.\.venv\Scripts\python.exe reference_data.py annotate-image --id ID_IMPRESO
.\.venv\Scripts\python.exe reference_data.py annotate-video --id ID_IMPRESO
.\.venv\Scripts\python.exe reference_data.py export
```

En imágenes: 1 símbolo de sonido, 2 otro indicador, 3 marcador físico, 4 cerrado,
5 abierto, 6 resaltado/oculto, 7 negativo. Selecciona ROI, Enter y G para aprobar.
U deshace la última región. V declara revisión exhaustiva de las clases; no lo
pulses si faltan objetos por marcar. Exportar desactiva las plantillas retiradas
sin borrar sus imágenes. Reinicia el detector tras cambiar plantillas.

En vídeos se mantienen 1 apertura, 2 destrucción, 3 salida de rango, 4 cámara,
5 otro sonido, 6 negativo; T/O/H/B/L recortan símbolo/otro/impacto/rotura/botín.
Ahora C/A/Y recortan objetos cerrados/abiertos/resaltados. G aprueba el recorte.
V indica revisión exhaustiva de TODOS los eventos positivos. Las anotaciones
quedan junto al vídeo importado en el directorio de anotaciones. Las teclas
funcionan dentro de la herramienta, sin hooks ni acciones enviadas al juego.

Evaluar localización de imágenes (IoU >=0.5, asignación uno a uno):

```powershell
.\.venv\Scripts\python.exe reference_data.py evaluate --output diagnostics\reference_reserved_check.json
.\.venv\Scripts\python.exe reference_data.py evaluate --include-calibration --output diagnostics\reference_calibration_check.json
```

Por defecto se excluyen los archivos usados como referencia/plantilla. Sin revisión
exhaustiva de una clase, sus métricas son null. Se informa TP/FP/FN, precisión y
recall de cada clase. Los duplicados son FP. La opción `--include-calibration`
es solo una comprobación de las referencias conocidas, no precisión de campo.

Resultados de esa comprobación inicial sobre los 14 archivos conocidos:

| Clase | TP | FP | FN |
|---|---:|---:|---:|
| Símbolo de sonido | 6 | 0 | 0 |
| Cerrado | 3 | 0 | 0 |
| Abierto | 2 | 0 | 0 |
| Resaltado/oculto | 2 | 0 | 4 |

Los números no validan conteo temporal, otros HUD, pasos ni disparos. En las seis
capturas no exportadas a plantillas hay solo un símbolo positivo y una silueta
resaltada: se localiza el símbolo y se pierde la silueta. No hay ejemplos nuevos
cerrados/abiertos en ese subconjunto, de modo que su recall no se puede estimar.

Evaluar eventos en vídeos continuos, con anotaciones exhaustivas:

```powershell
.\.venv\Scripts\python.exe evaluate.py --detector hybrid --video "partida.mp4" --truth "partida.events.json" --indicator-roi 0 0 1 1 --indicator-radii 0 2 --output diagnostics\partida_real.json
.\.venv\Scripts\python.exe -m unittest -v
```

Faltan vídeos reales de golpes, rotura del soporte, desaparición por cámara/rango,
oclusiones, aperturas rápidas, otros tipos de cofre y símbolos reales de pasos y
disparos. Para entrenar y validar un clasificador temporal harán falta más sesiones
independientes. No se entrenó PyTorch ni se inventaron cifras de precisión en juego.
No se añadieron dependencias, memoria del juego, inyección ni cambios en Fortnite.
