# Modo Enseñanza en Vivo

`--teach` añade capturas voluntarias a una bandeja pendiente. No entrena durante la
partida, no cambia pesos y no convierte las marcas manuales en eventos del contador.
Reutiliza MSS, el anotador gráfico y el formato YOLO existentes. Las imágenes que
ya hayas revisado permanecen en su sitio, con sus IDs y etiquetas. El repositorio
no incluye capturas, datasets privados ni pesos entrenados y validados.

## Iniciar desde PowerShell de VS Code

```powershell
cd D:\FortniteChestTracker
.\.venv\Scripts\python.exe main.py --teach --detector off --monitor 1 --fps 30 --no-preview --teach-session ensenanza-01
```

Consulta los monitores con `main.py --list-monitors`. Este comando desactiva la
inferencia para recopilar con poco consumo. Para conservar el detector actual,
sustituye `--detector off` por `--detector hybrid`. También admite `yolo`/`hybrid-ai`
con `--model RUTA_A_PESOS_ENTRENADOS.pt`; un modelo COCO genérico no reconoce estos
cofres. Usa `--preview` en lugar de `--no-preview` para ver la captura; se conserva
la protección existente contra capturas recursivas.

Para capturar y revisar, instala OpenCV, MSS y NumPy mediante los requisitos del
proyecto; Tkinter/SQLite vienen con la distribución de Python para Windows.
No necesitas PyTorch para enseñar mediante cajas manuales.

| Tecla | Marca guardada |
| --- | --- |
| F6 | `chest_closed`: cofre cerrado visible |
| F7 | `chest_sound_icon`: símbolo de sonido específico de cofre |
| F8 | `chest_highlighted`: cofre resaltado identificable |
| F9 | `chest_open`: cofre abierto |
| F10 | Evento manual de destrucción; **no** es una clase YOLO |
| F11 | Posible negativo/falso positivo, pendiente de revisión |
| F12 | Deshacer la última marca de esta ejecución |

Las teclas globales de enseñanza están habilitadas por `--teach` en Windows, sin
`--background-keys`. Solo aceptan marcas con Fortnite en primer plano. La opción
explícita `--teach-any-window` permite recopilar de otras ventanas, siempre del monitor
elegido. La revisión nunca se abre automáticamente ni roba el foco al pulsar una tecla.

`T`, con foco en la terminal o previsualización, pausa/reanuda la enseñanza. Para
desactivar el sondeo global añade `--teach-no-global-keys`: puedes usar F6–F12 con foco
en la previsualización, o **1–7 en la terminal**, en el mismo orden de la tabla.

## Enseñar el primer cofre

1. Ejecuta el comando y muestra un cofre cerrado en Fortnite. Pulsa **F6** una vez.
2. Comprueba «Enseñanza guardada» en la terminal. Se conservan captura original, hora
   UTC, resolución, FPS, sesión del tracker, grupo de juego y partida. La escritura usa
   un hilo auxiliar y una cola de cuatro tareas. Si está llena se avisa que la marca
   no fue aceptada; vuelve a pulsar cuando se vacíe.
3. Entre partidas, abre la bandeja desde otra terminal o después de cerrar el tracker:

   ```powershell
   .\.venv\Scripts\python.exe teach.py review
   ```

4. Selecciona la captura y pulsa **Revisar captura**. Elige la clase lateral y arrastra
   para dibujar una caja ajustada. Marca **todos** los objetos objetivo visibles. La
   rueda hace zoom; el botón derecho/central desplaza la imagen. También puedes usar
   «Mover imagen». Las coordenadas guardadas corresponden a la imagen original.
5. Una predicción reciente con puntuación alta se muestra en naranja discontinuo.
   **Usar sugerencias visibles** la convierte en borrador editable; corrige y pulsa
   **Guardar y revisar**. Ninguna propuesta se aprueba sola. Las puntuaciones todavía
   no están calibradas: una sugerencia puede equivocarse.
6. Solo los ejemplos confirmados pasan al manifiesto principal. Cerrar el editor
   conserva un borrador privado y deja la captura pendiente.

Para un negativo sin objetos marca explícitamente **Confirmo imagen negativa** y
guarda. F11 por sí sola no aprueba un negativo. Si el falso positivo contiene otros
cofres verdaderos, dibuja sus cajas y deja la casilla de negativo desmarcada.

En F10 utiliza **Confirmar evento F10**, con subtipo opcional DIRECTA, CONTENEDOR o
SOPORTE. Se guarda un JSON de evento manual, separado de las clases de objetos y de
las estadísticas. Esta versión guarda una imagen, no una secuencia temporal: F10 no
entrena ni valida un clasificador de destrucciones. También puedes dibujar las cajas
de los objetos realmente visibles de esa imagen con las cuatro clases existentes.

F12 deshace una marca de esta ejecución. El botón de la bandeja o `teach.py undo`
permite deshacer la última entre ejecuciones; `--session-id ID` limita ese comando a
una sesión del tracker. Si el ejemplo de enseñanza ya estaba aprobado, se retira su
aprobación para revisarlo otra vez, conservando cajas y archivos. Un evento F10 deshecho
cambia a estado `undone`. No se borran los originales. Ctrl+Z dentro del editor deshace
cambios de cajas, que es una acción distinta.

## Duplicados, integridad y sesiones

- Capturas exactamente iguales comparten un PNG, pero conservan marcas independientes:
  puedes señalar objetos distintos de la misma imagen y reunir sus cajas al revisarla.
- Una imagen casi idéntica a otra publicada requiere una decisión manual: descartar
  o marcar **Conservar similar** si aporta otros objetos o variación válida. Un hash
  perceptual no decide por sí solo eliminar ejemplos.
- Capturas: `dataset/teaching/captures/`. Solicitudes y metadatos:
  `dataset/teaching/teaching.sqlite3`, independiente de las estadísticas del tracker.
  Borradores: `dataset/teaching/reviews/`. Eventos: `dataset/teaching/events/`.
- Las confirmaciones añaden entradas a `yolo_manifest.json`, imágenes en
  `dataset/images/teaching/` y etiquetas en `dataset/labels/teaching/`. Conservan los
  IDs, clases, sesiones y filas previas. Los escritores coordinan el guardado y
  rechazan cambios concurrentes sobre la misma anotación.
- `--teach-session ensenanza-01` agrupa **toda la sesión de juego**, con sus partidas.
  Reutiliza el identificador si reinicias el tracker durante esa sesión. Sin esa opción
  hay un grupo por ejecución; no se detecta automáticamente que dos ejecuciones
  pertenecen a la misma partida.
- Todo el grupo comparte un origen y una partición. No distribuyas imágenes de una
  misma partida entre train y val con nombres distintos. El auditor también comprueba
  imágenes idénticas/casi idénticas entre particiones.

Puedes revisar y capturar simultáneamente, aunque es más sencillo entre partidas.
Al salir normalmente, con X, Q/ESC o Ctrl+C, se esperan las escrituras aceptadas. Un
cierre forzado o apagón puede perder tareas en memoria; las capturas confirmadas en
SQLite siguen disponibles al abrir la bandeja.

## Comprobar si hay datos suficientes

```powershell
.\.venv\Scripts\python.exe teach.py status
.\.venv\Scripts\python.exe yolo_dataset.py assign --session-id ensenanza-01 --split train
.\.venv\Scripts\python.exe teach.py audit
```

Entrenar requiere `ready: true`, `integrity_errors: []` y resolver los motivos de
`reasons`. `teaching_pending_images` indica capturas todavía sin revisar; no se usan
para entrenar. Se conserva la auditoría original: al menos dos sesiones train y otra
val independiente, las cuatro clases, negativos revisados y los mínimos por clase.
Las 60 imágenes iniciales ya están revisadas, pero no bastan para cumplir por sí solas
los requisitos actuales de diversidad y cantidad.

Ejemplo de grupos **realmente independientes**, después de recopilarlos y revisarlos:

```powershell
.\.venv\Scripts\python.exe yolo_dataset.py assign --session-id ensenanza-01 --split train
.\.venv\Scripts\python.exe yolo_dataset.py assign --session-id ensenanza-02 --split train
.\.venv\Scripts\python.exe yolo_dataset.py assign --session-id ensenanza-03 --split val
.\.venv\Scripts\python.exe yolo_dataset.py assign --session-id ensenanza-04 --split test
```

No basta con renombrar sesiones o dividir los mismos vídeos. El modo enseñanza no
reasigna ni altera la partición de las 60 imágenes anteriores.

## Entrenar después y conservar versiones

Con la auditoría lista y una vez terminado el juego, utiliza el entorno opcional de
IA descrito en [YOLO.md](YOLO.md), con `requirements-yolo.txt`. No se instaló ni ejecutó
entrenamiento durante esta implementación. Ejemplo con ese entorno preparado:

```powershell
.\.venv-yolo\Scripts\python.exe teach.py train --name teach_candidate_01 --device cuda --epochs 60 --imgsz 640 --batch 4
```

Llama a `train_yolo.py` con su auditoría original. El nombre de ejecución debe ser
nuevo; no sobrescribe un entrenamiento anterior. Para reanudar se conservan las
opciones existentes de `train_yolo.py`.

Evalúa con sesiones test independientes, las cuatro clases y negativos revisados:

```powershell
.\.venv-yolo\Scripts\python.exe evaluate_yolo.py --model runs\yolo\teach_candidate_01\weights\best.pt --split test --device cuda --output diagnostics\teach_candidate_01_test.json
.\.venv\Scripts\python.exe model_registry.py activate --model runs\yolo\teach_candidate_01\weights\best.pt --validation diagnostics\teach_candidate_01_test.json
```

La activación comprueba hash de pesos, metadatos y sesiones independientes. Exige por
clase precisión >= 0,80, recall >= 0,70 y mAP50–95 >= 0,50 por defecto: son criterios
configurables, no resultados obtenidos. Guarda una copia inmutable, su evaluación y un
registro en `models/`. **No sobrescribe ningún `best.pt`.** Estas métricas validan
objetos, no aperturas ni destrucciones temporales.

Para usar la versión activada en la siguiente ejecución:

```powershell
.\.venv-yolo\Scripts\python.exe main.py --teach --detector hybrid-ai --model active --device cuda --infer-fps 5 --monitor 1 --fps 30 --no-preview --teach-session ensenanza-05
.\.venv\Scripts\python.exe model_registry.py status
.\.venv\Scripts\python.exe model_registry.py rollback
```

`rollback` vuelve a la versión activada anterior al reiniciar el tracker. Requiere
dos activaciones registradas. En la primera no hay versión previa registrada: los
pesos anteriores siguen intactos y puedes usarlos con `--model RUTA_ANTERIOR.pt`.
No hay cambio de modelo en caliente durante la partida.

## Teclas globales: límites y conflictos

Se consulta `GetAsyncKeyState`, sin instalar hooks, registrar atajos exclusivos,
bloquear entradas ni enviar controles al juego. Fortnite y otros programas reciben
también esas teclas. Se comprueban duplicados internos y colisiones con F6/F7/F8 de
`--collect`; ambos modos requieren reasignación o ejecución separada. No es posible
descubrir todas las asignaciones externas.

Reasigna acciones mediante opciones repetidas, por ejemplo:

```powershell
.\.venv\Scripts\python.exe main.py --teach --detector off --no-preview --teach-key undo=F5
```

Acciones: `chest_closed`, `chest_sound_icon`, `chest_highlighted`, `chest_open`,
`destruction_event`, `negative`, `undo`. Teclas: F1–F24. Revisa especialmente F12:
Windows la reserva al depurador al registrar atajos y otros capturadores pueden usarla.
Aquí no se registra el atajo, pero conviene reasignarla si hay conflicto. Un toque
muy breve, restricciones de escritorio/privilegios o ciertos modos de pantalla pueden
impedir el sondeo. No se superan esas restricciones: usa controles locales o terminal.

Referencias: [GetAsyncKeyState (Microsoft)](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getasynckeystate)
y [RegisterHotKey y F12 (Microsoft)](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerhotkey).
No se garantiza funcionamiento de teclas en todas las configuraciones. Solo se usa
captura externa y decisiones voluntarias: no se lee memoria ni se modifica Fortnite,
ni se implementan mecanismos de evasión.

## Verificación

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

Se prueban captura/metadatos, anotación, propuestas sin aprobar, deshacer, negativos,
F10 separado, deduplicación, conservación de filas, guardados concurrentes, sesiones,
cola limitada y cierre, interfaz Tk, validación y reversión de modelos. Las pruebas
del registro de modelos usan archivos y métricas artificiales identificados como
fixtures, no una red entrenada ni una estimación de precisión real.
