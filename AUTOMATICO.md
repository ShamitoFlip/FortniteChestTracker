# Detector automático experimental

## Ejecutar sin teclas

Para la fusión opcional con indicadores de sonido consulta [HIBRIDO.md](HIBRIDO.md).
El modo `hud` descrito aquí conserva su comportamiento previo.

```powershell
.\.venv\Scripts\python.exe main.py --detector hud --monitor 1 --preview --fps 30 --infer-fps 5 --preview-fps 15 --confirm-window 3
```

Abre Fortnite y dale el foco. `hud` es el modo predeterminado. No necesitas F6/F7/F8.
Para ocultar la previsualización sustituye `--preview` por `--no-preview`. Las teclas de las fases anteriores
solo recopilan ejemplos; no producen eventos automáticos.

La previsualización muestra la captura completa con dos rectángulos OCR y un panel
debajo de la imagen: texto de recompensa e interacción, estado/ID del candidato,
motivo, contadores por sesión/acumulados, FPS reales de captura/OCR/vista, tiempo
de OCR y edad de su resultado. El panel no tapa el HUD analizado.

Se solicita excluir la ventana de la captura. Si hay otro monitor, se coloca allí
automáticamente; puedes elegirlo con `--preview-monitor 2`. Si falla la exclusión,
solo se permite la ventana en un monitor que no se solape con el capturado. Si no
existe esa alternativa se desactiva la vista y se explica en consola. Mover una
ventana no excluida al monitor capturado la cierra para impedir recursión.
`--allow-preview-capture` ya no fuerza una ubicación insegura.

MSS se crea y se cierra en un hilo propio. Hay un único fotograma pendiente:
el consumidor recibe el más reciente, descartando los anteriores. OCR utiliza
otro hilo y un proceso local; la visualización sigue en el hilo principal para
atender Q/q/ESC/X. `--preview-fps` limita solo el dibujo; `--infer-fps`, solo OCR.
`--sync-capture` permite volver a la captura síncrona para diagnóstico. Los límites
son máximos solicitados, no una garantía de alcanzar esos FPS durante el juego.

Por defecto se infiere solo cuando la ventana activa se llama exactamente `Fortnite`
(ignorando mayúsculas y espacios externos). Es un filtro de título, no una prueba de
identidad del proceso. Evita interpretar el código de VS Code como HUD. Si el título
es distinto, la consola lo indica. Para depurar existe `--allow-desktop-inference`.

## Qué reconoce realmente

El OCR local de Windows analiza imágenes reales de la región del HUD. Requiere:

1. `SEARCH`, `BUSCAR` o `REGISTRAR` en al menos dos observaciones distintas.
2. Durante los cinco segundos siguientes (`--prompt-window`), `CHEST` o `COFRE` junto con un número asociado a
   `XP`, `PE` o `EXP`.
3. Al menos dos observaciones de la recompensa separadas por 0.2 segundos,
   reunidas dentro de `--confirm-window 3` segundos. No tienen que ser consecutivas:
   lecturas vacías intermedias no reinician el candidato ni su contexto de interacción.
4. Ausencia de texto explícito de misión/desafío y de un aviso ya contabilizado.

La causa de las pérdidas anteriores era reiniciar la recompensa con cada lectura
vacía y borrar el contexto con saltos OCR superiores a dos segundos. Ahora se
conserva un candidato identificado hasta confirmar, expirar o finalizar la captura.
`--confirm-hits` permite exigir más observaciones (mínimo dos); nunca se cuenta
una sola lectura por bajar la puntuación. Si el aviso solo llega a verse una vez,
seguirá sin sumar y quedará registrado por qué expiró.

Se normalizan acentos (`COFRÉ`) y una lista limitada de confusiones (`C0FRE`,
`COFR3`, `CHE5T`). No se usa similitud general que confunda `COBRE` u objetos.
El número XP y la etiqueta deben compartir línea o ser líneas adyacentes y
alineadas según las cajas OCR. No se mezcla XP de escudo/eliminación con una
palabra COFRE distante o con texto de objetos/misiones.

Si se cumplen las reglas genera un evento `abierto` y lo suma a SQLite automáticamente.
Un aviso persistente no vuelve a sumar. Se exige una interacción nueva y un aviso
renovado: ausencia de al menos `--dedup-gap 1` segundo o cambio de XP. El cambio de
XP por sí solo no cuenta. Si dos aperturas no son visualmente distinguibles de un
único aviso persistente, el sistema se abstiene de sumar una segunda.
Una desaparición del objeto, movimiento de cámara, XP genérico o prompt aislado no suma.
**No reconoce destrucciones con estas reglas. No se deduce destrucción por falta de XP.**

Es una hipótesis verificable del HUD, no un detector validado de animaciones de cofres.
No se comprobó que tu versión/modo de Fortnite muestre exactamente estas señales.
Puede perder interacciones rápidas, avisos fuera de la región o confundir notificaciones.
No demuestra qué jugador hizo la acción. No hay precisión medida sobre Fortnite.
La puntuación es la fracción de cuatro reglas satisfechas (cofre, XP, interacción,
repetición), NO una probabilidad: 1.0 no significa 100% de precisión.

El OCR usa Windows.Media.Ocr, con el idioma disponible en el perfil (es-MX comprobado
en este equipo). Es local, sin servicios de nube ni modelos descargados. Las imágenes
se transfieren en memoria a un único proceso PowerShell auxiliar persistente con tiempo
límite y cierre explícito. Este backend usa CPU, no CUDA. Hay un único trabajo de
inferencia en curso, sin acumulación de fotogramas. `--infer-fps` limita su coste;
reducirlo puede perder señales breves. La captura continúa mientras se hace OCR.

Dos regiones relativas del monitor, configurables y visibles en la ventana:

```powershell
.\.venv\Scripts\python.exe main.py --detector hud --preview --ocr-roi 0.30 0.25 0.82 0.65 --prompt-roi 0.25 0.35 0.80 0.80
```

## Comprobar contadores y evaluar vídeos

La consola y vista previa muestran predicción, puntuación y rechazo. La tabla
`predictions` conserva cada decisión, texto OCR y tipo de puntuación. `events`
conserva los eventos aceptados con su evidencia y deduplicación por sesión/ID.
La nueva tabla `candidate_transitions` conserva ID, fecha relativa, estado y
motivo de creación/confirmación/expiración/descarte. No se reescriben ni borran
eventos históricos. `report_stats.py` también muestra estas transiciones.
Los mismos argumentos temporales y de regiones funcionan en `evaluate.py`.

```powershell
.\.venv\Scripts\python.exe report_stats.py
.\.venv\Scripts\python.exe evaluate.py --video C:\videos\partida.mp4 --output diagnostics\partida.json
.\.venv\Scripts\python.exe evaluate.py --video C:\videos\partida.mp4 --truth C:\videos\partida.events.json --output diagnostics\partida.json
```

Anotaciones exhaustivas en segundos desde el inicio:

```json
{"events": [{"time": 12.4, "kind": "abierto"}, {"time": 30.1, "kind": "destruido"}]}
```

La lista debe incluir TODOS los eventos. `{"events": []}` indica que todo el vídeo
es negativo. Sin anotaciones, `metrics` es null. Con anotaciones se calcula TP/FP/FN,
precisión y recall por clase con emparejamiento uno a uno y `--tolerance 2` segundos
configurable. Duplicados son FP; clase equivocada produce FP y FN. Denominadores
cero se expresan como null. El informe incluye todas las predicciones y rechazos.
Compara también varios minutos sin eventos con un recuento humano.

Los replays no alteran tus contadores normales. Solo si añades
`--database diagnostics\replay.sqlite3` guardan eventos en esa base separada.
No uses `stats.sqlite3` para pruebas si quieres conservar solo sesiones de juego.

## Dataset encontrado y datos que faltan

En esta inspección había dos clips (abiertos/destruidos), de una misma sesión,
sin negativos y sin revisión. Los fotogramas inspeccionados muestran VS Code y
su terminal, no Fortnite. No se cambiaron sus etiquetas ni se usaron para entrenar.
Consulta `diagnostics/dataset_inspection.jpg`. Esas etiquetas no son verdad válida.

```powershell
.\.venv\Scripts\python.exe train.py --audit
```

Faltan clips reales revisados de apertura, rotura directa, rotura del soporte,
salir de cámara, oclusiones, cajas de munición, misiones/recompensas parecidas y
juego sin cofres, en varias sesiones y condiciones de HUD. Las marcas deben
corresponder al evento visible. En `review.py`, G aprueba expresamente que el clip
es gameplay real de Fortnite correctamente etiquetado para entrenamiento. V solo
marca revisión. No apruebes las capturas del escritorio como gameplay.

## Clasificador temporal PyTorch y RTX 3070

`temporal_model.py` implementa una CNN pequeña + GRU sobre 12 imágenes en 3 segundos.
`train.py` carga las secuencias con OpenCV, entrena con PyTorch y guarda pesos y matriz
de confusión de validación. Requiere al menos 10 clips completos, revisados y aprobados
por clase y 3 sesiones: es un mínimo operativo, no garantía de calidad. Divide por
sesión para impedir que clips solapados contaminen validación y exige las tres clases
en ambas particiones. Después deben evaluarse sesiones nuevas independientes.

Hay una RTX 3070, pero el entorno actual usa Python 3.15 y no tiene PyTorch. La
[documentación oficial consultada](https://pytorch.org/get-started/locally/) indica
soporte Windows para Python 3.10–3.14. No se modificó el entorno funcional para forzar
una instalación incompatible. Tras instalar, por ejemplo, Python 3.12 y su lanzador:

```powershell
py -3.12 -m venv .venv-ml
.\.venv-ml\Scripts\python.exe -m pip install -r requirements-ml.txt
.\.venv-ml\Scripts\python.exe train.py --device auto --output models\temporal.pt
.\.venv-ml\Scripts\python.exe main.py --detector torch --model models\temporal.pt --device auto --no-preview
```

Selecciona la variante CUDA de PyTorch en su selector oficial. `auto` usa CUDA cuando
`torch.cuda.is_available()` es verdadero; de lo contrario usa CPU. `--device cuda`
falla claramente si no está disponible. **No se probó entrenamiento ni CUDA aquí.**
El backend exige pesos entrenados, dos ventanas positivas con softmax >=0.90 e inhibe
repeticiones hasta observar fondo negativo. Softmax tampoco es confianza calibrada.
En esta versión las predicciones de destrucción quedan rechazadas y no se suman,
también en el backend entrenable, hasta disponer de evidencia y validación suficientes.

## Compatibilidad y pruebas

MSS, monitores, límite de FPS, SQLite, A/D/N, recopilación F6/F7/F8 y cierre siguen
presentes. Para usar las fases anteriores con inferencia desactivada:

```powershell
.\.venv\Scripts\python.exe main.py --detector off --collect --background-keys
.\.venv\Scripts\python.exe -m unittest -v
```

Las pruebas incluyen un vídeo sintético con OCR real, confirmación temporal y SQLite.
Demuestran el funcionamiento del circuito, NO precisión en Fortnite. Las demás
pruebas usan escenarios sintéticos para rechazos, duplicados, métricas y recursos.
No se usa memoria del juego, inyección, automatización del jugador ni evasión.
