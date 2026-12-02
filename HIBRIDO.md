# Fase 4: detector híbrido experimental

## Qué se reutiliza y qué se encontró

Actualización: ya se importaron las imágenes reales de `capturas/`. El símbolo
correcto es blanco con resplandor; la lógica amarilla descrita originalmente se
conserva solo para plantillas antiguas. Consulta [REFERENCIAS_REALES.md](REFERENCIAS_REALES.md)
para la configuración actual y las limitaciones comprobadas.

Se conservan MSS y su ranura de último fotograma, OCR local de Windows, candidatos
persistentes, deduplicación, SQLite, estadísticas, recopilación anterior y ventana.

La auditoría de la última sesión encontró **24 aperturas**, 31 candidatos creados,
4 expirados y 3 descartados. Los 4 expirados tenían una sola observación. En 3 de
ellos no aparece otra pareja COFRE/XP en los 5 segundos siguientes; en el restante
hay lecturas después de 3 segundos. No hay imágenes históricas asociadas para
saber si esas lecturas son del mismo cofre. No se recuperan ni suman supuestos
cofres de forma retroactiva. Informe local: `diagnostics/hybrid_audit.json`.

No se encontraron recortes anotados de los símbolos de sonido. Los dos vídeos
antiguos del dataset eran capturas del escritorio; no constituyen entrenamiento
ni validación de indicadores. No se incluyeron dibujos sintéticos como plantillas
reales del programa.

## Probar ahora sin perder el OCR

```powershell
.\.venv\Scripts\python.exe main.py --detector hybrid --preview --monitor 1 --preview-monitor 2 --fps 30 --infer-fps 5 --preview-fps 15 --confirm-window 3
```

Sin plantillas aprobadas aparece **PENDIENTE CALIBRACIÓN**. El conteo de aperturas
sigue funcionando por el OCR anterior: dos parejas de recompensa con interacción.
No se llama cofre a cualquier mancha amarilla ni se inventa una señal visual para
confirmar candidatos. Para volver al modo previo basta `--detector hud`.

La ventana muestra regiones, IDs de pistas y estados, OCR asociado, FPS de captura
e inferencia, contadores de aperturas/destrucciones y casos indeterminados.
Mantiene exclusión de captura y alternativa segura del segundo monitor.

## Recopilar secuencias y calibrar

Graba con los efectos de sonido visuales activados y el juego en el monitor elegido:

```powershell
.\.venv\Scripts\python.exe indicator_tools.py record --monitor 1 --seconds 60 --fps 15 --width 1280
```

Se imprime la ruta del AVI en `dataset/hybrid_sequences/`. También se guarda un
JSON de tiempos/resolución. La escritura es incremental, sin almacenar un minuto
completo en RAM; repite la última muestra si hace falta para conservar la escala
temporal del vídeo. Ctrl+C conserva lo grabado. No hay ventana de captura que
pueda aparecer recursivamente en la grabación. Dale el foco al juego tras iniciar.

Abre la ruta que imprimió el comando (también acepta vídeos existentes):

```powershell
.\.venv\Scripts\python.exe indicator_tools.py annotate --video "dataset\hybrid_sequences\ID.avi"
```

Controles de anotación, **dentro de la herramienta y sin hooks globales**:

- 1: apertura real; 2: destrucción real; 3: sale del rango.
- 4: cambio de cámara; 5: otro indicador de sonido; 6: evento negativo.
- Espacio pausa/reanuda; flechas izquierda/derecha desplazan un segundo.
- U deshace la última anotación. Los cambios se guardan automáticamente.
- V declara que revisaste exhaustivamente TODOS los eventos reales del vídeo.
  Cualquier edición posterior revoca esa declaración hasta pulsar V de nuevo.
- Q/ESC/X de la ventana cierra; las anotaciones quedan junto al AVI, en `.events.json`.

Los seis tipos se guardan en `observations`; solo apertura/destrucción van a
`events`, que usa el evaluador para métricas. Un vídeo sin eventos positivos no
se considera completamente negativo hasta que se haya revisado y confirmado V.

Para recortar plantillas, pausa en un fotograma nítido y usa:

- T: símbolo de cofre del indicador de sonido, **no el cofre 3D del escenario**.
- O: símbolo de otro sonido; incluye especialmente otros símbolos amarillos.
- H: evidencia visual de impacto; B: evidencia visual de rotura; L: botín.

Arrastra un rectángulo ajustado a la forma completa y acepta con Enter. Después
pulsa G para confirmar expresamente que el recorte es gameplay real y está bien
etiquetado; X cancela el recorte pendiente. No selecciones solo la flecha amarilla
o el arco común a varios sonidos. Recoge distintas direcciones, tamaños y fondos,
además de ejemplos de los otros símbolos. Los recortes aprobados se guardan en
`calibration/templates/`, con imagen, clase, vídeo, instante y resolución de origen.

Alternativa reproducible de recorte con coordenadas de píxel (X Y ancho alto):

```powershell
.\.venv\Scripts\python.exe indicator_tools.py template --video "partida.avi" --time 12.4 --box 600 200 40 36 --kind chest --approve-real-gameplay
```

Sin `--approve-real-gameplay` el recorte queda sin aprobar y el detector no lo usa.
Se exige al menos una plantilla `chest` y otra `other_sound` aprobadas para activar
la clasificación de indicadores. Eso permite arrancar el prototipo, pero **no es
un conjunto suficiente para demostrar precisión**. No apruebes los vídeos del
escritorio ni los dibujos de las pruebas como ejemplos reales.

## Cómo se detecta y sigue el indicador

`chest_indicator.py` segmenta el amarillo en una región configurable, compara la
silueta con plantillas de cofre a varias escalas, exige solapamiento de forma y
margen frente a los negativos. No utiliza el color como única decisión. Una forma
amarilla sólida o una forma similar al negativo se rechaza. Las puntuaciones son
correlaciones/solapamientos, no probabilidades de acierto.

Se conservan IDs mientras la posición/tamaño permitan asociarlos, se toleran
oclusiones breves y se registran aparición, pérdida, reaparición y permanencia
mediante el intervalo first_seen/last_seen y estados. Las asignaciones ambiguas y
los cambios fuertes de cámara inhiben la corroboración. Una pista perdida se
retira tras 6 segundos; las asociaciones no sobreviven de forma fiable a grandes
giros, cambios de HUD o salidas prolongadas de rango.

Una pista de pantalla NO es una identidad física de cofre: el juego puede agrupar
sonidos o mostrar varios cofres en una dirección. No se estima distancia real ni
se promete reconocer el mismo objeto tras salir y volver mucho después.

Calibración de región, escala del HUD, rango HSV y anillo alrededor de la mira:

```powershell
.\.venv\Scripts\python.exe main.py --detector hybrid --preview --indicator-roi 0.20 0.10 0.80 0.90 --hud-scale 1.0 --indicator-hsv-low 15 100 130 --indicator-hsv-high 42 255 255 --indicator-radii 0.045 0.43
```

Las regiones son relativas al monitor. Los radios son relativos a la dimensión
menor de la imagen. El anillo ayuda a excluir el centro del escenario y zonas del
HUD ajenas al indicador; ajustarlo es necesario si tu presentación es distinta.
La escala usa la resolución de referencia del vídeo para adaptar los recortes.
Las máscaras y escalas se almacenan en caché. Solo hay una inferencia en curso;
no se añaden modelos GPU ni dependencias nuevas. El coste crece con las plantillas
(hay un máximo de 40), por lo que conviene usar pocos recortes representativos.

## Aperturas con evidencias independientes

Se conserva la ruta de dos lecturas OCR. La nueva ruta permite una sola pareja
COFRE/PE fuerte cuando YA había interacción confirmada y además:

1. Había una única pista de indicador de cofre calibrada y temporalmente estable.
2. Esa pista precedía al aviso y se pierde de forma persistente en una ventana compatible.
3. No hay asociación ambigua, cámara brusca ni señales de daño incompatibles.
4. La pista no corroboró otro evento y el candidato sigue dentro de `--confirm-window`.

El candidato y la pista consumida se deduplican; el aviso persistente no vuelve a
sumar. El registro conserva qué evidencia visual sustituyó la segunda observación
OCR. La simple presencia del indicador, su desaparición aislada o XP genérico no
confirman una apertura. Esta asociación sigue siendo experimental: alejarse,
acciones de compañeros o avisos coincidentes requieren evaluación con vídeos.

## Destrucciones e indeterminados

`hybrid_detector.py` combina indicador previo, impactos/rotura visuales opcionales,
pérdida persistente, ausencia de apertura asociada y evidencia adicional (p. ej.
botín). Si las señales son compatibles muestra `posible_destruccion`, pero después
queda **INDETERMINADO**, porque estas plantillas no han sido validadas para demostrar
que se destruyó ese cofre. No se emiten eventos automáticos `destruido`.

Desaparecer por rango/cámara/oclusión sin pruebas de daño también queda indeterminado.
Una apertura asociada excluye la destrucción. Una reaparición de la misma pista o
una apertura posterior compatible puede resolver el caso.

Los indeterminados son **casos de seguimiento sin resolver**, no cofres confirmados;
no incrementan `events` ni el total de cofres. Se guardan separados en `hybrid_cases`,
junto con `indicator_tracks` y `visual_transitions`. Una misma pista/caso no suma
varias veces. Tras perder y recrear una pista no hay garantía de identidad mundial.
Las tablas históricas no se reescriben ni se convierten expiraciones en aperturas.

## Validación y ventanas temporales

```powershell
.\.venv\Scripts\python.exe hybrid_audit.py --windows 3 4 5
.\.venv\Scripts\python.exe evaluate.py --detector hybrid --video "partida.avi" --truth "partida.events.json" --confirm-window 3 --output diagnostics\hybrid_w3.json
.\.venv\Scripts\python.exe evaluate.py --detector hybrid --video "partida.avi" --truth "partida.events.json" --confirm-window 4 --output diagnostics\hybrid_w4.json
.\.venv\Scripts\python.exe evaluate.py --detector hud --video "partida.avi" --truth "partida.events.json" --confirm-window 3 --output diagnostics\ocr_baseline.json
.\.venv\Scripts\python.exe report_stats.py
.\.venv\Scripts\python.exe -m unittest -v
```

El evaluador acepta los mismos parámetros de región/HSV/escala. Las anotaciones de
la nueva herramienta deben estar revisadas exhaustivamente. Se informa TP/FP/FN,
precisión y recall por separado para aperturas y destrucciones, además de casos
indeterminados. Los errores de clase cuentan como FP y FN y los duplicados como FP.
Como las destrucciones aún NO se emiten, su recall será cero si hay destrucciones
reales anotadas; eso refleja la limitación, no una validación exitosa.

Sin verdad etiquetada no se inventan métricas. Las pruebas sintéticas verifican
color/forma, controles temporales, deduplicación y persistencia, no calidad en
Fortnite. Para validar faltan secuencias independientes de apertura, rotura directa,
rotura del soporte, salida de rango, giros de cámara, otros sonidos y negativos,
con varios tamaños del HUD, distancias y oclusiones. La grabación/anotación ya
permite construir ese conjunto sin tocar memoria ni archivos del juego.
