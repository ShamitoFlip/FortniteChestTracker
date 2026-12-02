# Cofres observados: métrica independiente de los eventos

## Ejecutar

```powershell
cd D:\FortniteChestTracker
.\.venv\Scripts\python.exe main.py --detector hybrid --monitor 1 --preview --preview-monitor 2 --fps 30 --infer-fps 5 --confirm-window 5 --observed-ttl 8 --observed-memory 60 --observed-boxes
```

`--observed-debug` añade decisiones de asociación/fusión y fuentes originales a la
previsualización, consola y SQLite. Sin `--observed-boxes` no se dibujan los nuevos IDs
comunes (los rectángulos de diagnóstico anteriores conservan su comportamiento).
La ventana sigue excluyéndose de la captura o situándose en otro monitor seguro.

Para un modelo específico ya entrenado, sustituye `--detector hybrid` por
`--detector hybrid-ai --model RUTA\best.pt --device cuda` usando el entorno de IA
descrito en [YOLO.md](YOLO.md). También se admite `yolo`. No se alteraron sus clases
ni se entrenó un modelo. Un peso COCO genérico no se considera detector de cofres.
El modo `hud` mantiene OCR, pero sin un backend visual no inventa observaciones.

## Qué significan los contadores

- **Observados en el área:** hipótesis visuales no ambiguas y sin evento resuelto,
  incluidas las perdidas de vista durante `--observed-ttl` segundos. Es una memoria
  temporal de posibles cofres, no un radar ni una medición de distancia real.
- **Únicos observados en la partida:** identidades físicas con evidencia visual
  coherente en al menos tres observaciones durante 0,4s, sin ambigüedad de asociación.
  Se conservan hasta finalizar la partida, aunque caduquen del área. Es una estimación
  conservadora de identidades de pantalla, no una garantía de identidad en el mundo.
- **Abiertos / destruidos / total procesados:** contadores existentes de la sesión
  activa. Total procesados = abiertos + destruidos; los observados nunca se suman.

Las partidas conservan los controles locales P (siguiente) y F (finalizar); no se
detectan automáticamente sus límites. Al cambiar de partida los únicos visibles se
reinician, mientras los contadores de eventos de la sesión mantienen su comportamiento.
Al reiniciar main.py todos los contadores visibles comienzan en cero. Al salir se
cierra el segmento activo y se exporta como antes. Cerrar el tracker no demuestra
que Fortnite haya terminado la partida.

## Evidencias y deduplicación

`observed_chests.py` añade un administrador común sobre las pistas físicas y los
indicadores de los detectores existentes. Cada pista conserva ID temporal, primera y
última observación, caja, fuentes, tipo de evidencia, estado y puntuación sin calibrar.
`calibrated_confidence` permanece null: no existe una calibración validada aquí.

La asociación combina apariencia del recorte, contexto cercano, continuidad temporal,
tamaño y proximidad compensada por movimiento de cámara (flujo óptico/RANSAC). La
posición o el ID de un backend por sí solos no confirman identidad. Si se conserva
el ID pero cambia la apariencia, se mantiene la hipótesis como incierta. Una fusión
requiere superposición, apariencia y contexto muy compatibles; se veta si las pistas
se observaron como objetos separados simultáneamente. Dos cajas cercanas de un mismo
detector no se fusionan simplemente por proximidad.

Los indicadores son direccionales: su posición no localiza el cofre físico. Un icono
aislado puede representar un candidato del área, pero no demuestra por sí solo un
cofre único. Si puede duplicar un cuerpo/silueta observado, queda indeterminado y no
se suma aparte. La desaparición de un símbolo no genera aperturas ni destrucciones.
Si cambia la representación entre cuerpo y silueta sin una asociación fiable, tampoco
se suma otro único. Se intenta recuperar la pista durante `--observed-memory` segundos.
Las identidades confirmadas siguen en la memoria de la partida después de esa ventana,
pero las reapariciones inciertas no se promocionan como nuevos cofres automáticamente.

Estados: OBSERVADO, RASTREADO, PERDIDO_DE_VISTA, ABIERTO, DESTRUIDO e INDETERMINADO.
Un evento confirmado se asocia mediante su prueba visual explícita o una transición
cerrado→abierto compatible; no basta con que haya un cofre cerca. Una apertura OCR sin
pista previa sigue contabilizándose. Las identidades resueltas se excluyen de los
pendientes del área y no pueden producir un segundo evento asociado.

Tipos preparados: físico visible, abierto, indicador de sonido, silueta revelada y
candidato enterrado. Los cuatro primeros reutilizan los estados que ya entregan los
backends. El quinto solo se acepta con evidencia visual explícitamente verificada;
**no existe un detector de cofres enterrados implementado/entrenado en esta versión**.
El estado highlighted no se convierte automáticamente en un cofre cerrado.
Las destrucciones automáticas continúan pendientes de validación: este módulo no las activa.

## Persistencia y rendimiento

Tablas nuevas: `observed_tracks`, `chest_observations`, `observed_associations` y
`observed_event_links`, separadas por sesión y partida. No se actualizan ni borran
eventos históricos. La unicidad de observaciones y vínculos protege contra inserciones
repetidas. Las fusiones reducen solo la métrica nueva, sin reescribir aperturas.

El CSV de nuevas exportaciones conserva una fila por partida y TOTAL, UTF-8 BOM y
punto y coma. Añade **Cofres únicos observados** y denomina **Total procesados** a la
suma de abiertos y destruidos. La fila TOTAL suma los únicos de cada partida, no
pretende deduplicar cofres entre partidas diferentes. Los CSV históricos cerrados no
se reexportan. El guardado periódico y la recuperación mantienen su funcionamiento.

La extracción se ejecuta en el worker de inferencia, no en captura. El contexto de
partida se fija al enviar el fotograma: una inferencia tardía se guarda en su partida
original. Las colas siguen limitadas a un trabajo, con descarte de fotogramas viejos.
Se limita memoria a 512 hipótesis por partida y se mantienen como máximo los dos
administradores recientes; el historial de las anteriores permanece en SQLite.
No se promete captura a 30 FPS en cualquier hardware/partida: se muestran FPS reales.

`report_stats.py` muestra los únicos por partida además de los datos de la última sesión.
El historial sigue requiriendo `--history`.

## Validación de identidades en vídeos

Aporta un MP4 propio, por ejemplo en `training_videos/ejemplos/`, y genera sus
anotaciones. Los vídeos, las anotaciones y los diagnósticos no se incluyen en el
repositorio. Sustituye las rutas de ejemplo:

```powershell
.\.venv\Scripts\python.exe observed_tools.py annotate --video "training_videos\ejemplos\sesion-1.mp4" --truth dataset\observed_validation\tracks.json
```

En el anotador de diagnóstico, 1–5 eligen evidencia, +/- cambian el ID real y B dibuja
una caja. Usa el mismo ID en reapariciones y en símbolos/cuerpos que hayas podido
asociar realmente al mismo cofre. No inventes esa relación si no puede establecerse.
R revisa el fotograma (sin cajas = negativo), U corrige la última caja, N/P navegan.
Hay que revisar todos los fotogramas muestreados para habilitar métricas.

```powershell
.\.venv\Scripts\python.exe observed_tools.py evaluate --video "training_videos\ejemplos\sesion-1.mp4" --truth dataset\observed_validation\tracks.json --output diagnostics\observed_labeled.json
```

El informe separa cobertura de observaciones confirmadas, cambios de ID, IDs duplicados
para una identidad real y error del contador único. No son métricas de aperturas ni
destrucciones ni mAP de objetos. El muestreo no equivale a revisar los 30 FPS completos.
La precisión/recall de observaciones usa únicamente pistas de identidad confirmada;
las ambiguas no se convierten en aciertos. Sin etiquetas los valores quedan null.

`--final-evaluation --detector hybrid-ai --model RUTA\best.pt --dataset dataset` exige
vídeo/sesión test independientes de train/val, como la evaluación YOLO existente.
Una ejecución de diagnóstico no constituye validación independiente.

El informe se genera a partir de tu vídeo y tus etiquetas revisadas; no se distribuye
un resultado validado junto al código. Los tests sintéticos comprueban asociaciones,
cámara, reapariciones, pérdidas, fusiones, ambigüedad, eventos y separación de sesiones,
pero no demuestran precisión real sobre Fortnite.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

No se leen datos internos del juego, se inyecta código ni se modifican sus archivos.
