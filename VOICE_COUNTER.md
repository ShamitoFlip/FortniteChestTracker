# Contador flotante por voz: primera prueba

Este modo es independiente del detector de vídeo. Solo cuenta las órdenes voluntarias
que reconoce; no afirma detectar aperturas ni destrucciones automáticamente.

## Abrir en Windows

En PowerShell de VS Code, dentro del proyecto actual:

```powershell
cd D:\FortniteChestTracker
.\.venv-yolo\Scripts\python.exe voice_counter.py
```

Usa el entorno existente de Python 3.12; el contador no importa torch/OpenCV ni utiliza
CUDA. Para preparar otro equipo:

```powershell
.\.venv-yolo\Scripts\python.exe -m pip install -r requirements-voice.txt
.\.venv-yolo\Scripts\python.exe voice_setup.py
```

La instalación descarga el modelo pequeño español oficial de Vosk una sola vez.
Durante el uso, el reconocimiento y el audio se procesan localmente: no se guarda
ninguna grabación ni se envía audio a un servicio externo.

## Probar

La ventana empieza compacta (130×120) y en PAUSA. Pulsa los tres puntos para abrir
controles y **Escuchar**; el punto verde indica escucha. El número es arrastrable.
Ocultar controles no pausa el micrófono. También puedes pausar pulsando el punto.
El cofre dorado y azul aportado por el usuario aparece debajo del número con su
transparencia original. Al sumar muestra un pulso breve y la cantidad añadida; la
animación no modifica el conteo. Puedes arrastrar también el propio cofre. Los tres
puntos abren los controles, manteniendo el fondo libre en modo compacto.
El botón **↶** del contador compacto deshace la última suma completa, sin abrir
los controles. No modifica partidas ya guardadas.


El modo predeterminado es **números consecutivos con tandas**:

- Número aislado: solo avanza al siguiente. Desde 0, “uno” → 1; repetir “uno” no suma;
  decir “dos” → 2. No acepta saltos como “cinco” desde 2.
- Tanda: di seguido **“uno dos tres”** y deja una pausa al terminar. Añade tres al
  total actual. Desde 7 queda 10. **“un dos tres cuatro”** añade cuatro.
- Una tanda admite de 2 a 10 números y debe continuar desde 1 sin saltos ni retrocesos. Las
  repeticiones adyacentes no añaden unidades. “Uno uno” no se transforma en una tanda.
- **“Cofre”** suma uno también en el modo predeterminado; no requiere cambiar de modo.
- **“Bóveda”** suma cinco en una sola operación; **“deshacer”** revierte esos cinco.
- **“Más” y una cantidad** suma esa cantidad al total actual: “más uno” (+1),
  “más dos” (+2), “más tres” (+3) o “más cinco” (+5). Admite un entero completo
  entre 1 y 10.000; no acepta cero, signos, decimales o una lista “más uno dos”.
  **“Sumar dos”, “sumar tres”**… es una alternativa con el mismo efecto si el
  reconocedor tiene dificultades con el prefijo corto “más”. No se afirma que
  una variante tenga mayor precisión sin probarla con tu voz.
  No necesitas decir el número siguiente del marcador. “Deshacer” revierte esa
  suma completa.
- Di una orden por frase y deja una pausa breve entre órdenes. Para añadir dos
  rápidamente, di **“más dos”**. Una frase “cofre cofre” o “más uno más dos”
  no se considera una orden única; no se extraen fragmentos de conversaciones.
- **“Deshacer”** revierte la última suma: si fue una tanda +3, quita los tres de esa
  tanda. Para avances aislados quita una unidad. Nunca queda negativo.
- Repetir el mismo número no suma; repetir una tanda completa como una nueva emisión
  sí suma otra tanda. Un mismo resultado del reconocedor se procesa solo una vez.
- **“Reiniciar contador”** pone el total en cero y vacía el historial de deshacer.
  Debe ser la frase completa; “reiniciar” suelto no activa el comando. La escucha y
  el modo seleccionado se mantienen. También hay un botón Reiniciar en el panel.
- **“Guardar”** añade una fila al Excel con la partida y su total, y después pone el
  contador en cero. El siguiente guardado crea otra partida. Si falla la escritura,
  conserva el total para reintentar. También hay un botón Guardar.
  La etiqueta pequeña **P1**, **P2**… junto al cofre indica cuántas partidas
  permanecen en el registro; se recupera del Excel al reabrir. **P0** significa
  que el registro está vacío. Editar o eliminar filas actualiza esa cantidad;
  sumar, deshacer o reiniciar los cofres no modifica las partidas guardadas.
- **“Ver Excel”** o **“ver CSV”** (ce, ese, ve) abre el archivo ya guardado con la
  ventana integrada de registro, sin instalar Office. Permite editar cantidades,
  eliminar pruebas, organizar períodos y exportar Excel. Consultarla no guarda
  otra partida ni cambia los cofres en curso. Ver [VOICE_REGISTER.md](VOICE_REGISTER.md).
  También hay un botón Ver Excel. El visor integrado usa fondo oscuro, texto claro
  y tabla/botones oscuros. La barra superior permite maximizar/restaurar con el
  cuadrado junto a la X; puedes moverla a otro monitor y maximizar allí.
  Cerrar el visor mantiene activo el contador.
  `--show-report` permite abrirlo junto con el contador.
  “Abrir Excel” y “abrir guardado” siguen disponibles como alternativas.
  “Ver CSV” consulta el mismo libro `.xlsx`; no convierte ni duplica los datos.
- Los botones +1 y Deshacer permiten corregir manualmente.

Los números compuestos se interpretan como números completos (por ejemplo “ciento
uno” es 101), con parser hasta 10.000; eso no constituye validación acústica para
todos los números o acentos. Una frase de conversación no es un comando: decir
“tengo uno dos tres cofres” no confirma una tanda. Dila sola y sin pausas intermedias
largas, para que el reconocedor la entregue como una única frase final.

Para desactivar los números aislados y las tandas, conservando “cofre” y “más cantidad”:

```powershell
.\.venv-yolo\Scripts\python.exe voice_counter.py --mode words
```

En ambos modos “cofre” suma uno, “bóveda” suma cinco y “más cantidad” suma un entero positivo.
“Deshacer”, “guardar”, “ver Excel” y “reiniciar contador” siguen disponibles.
No se crean detecciones automáticas del juego.

## Atajo de teclado o mouse

En **⋯ → Atajo…**, pulsa **Capturar tecla o botón del mouse**, suelta el clic y
presiona la entrada que quieras usar. Elige la cantidad por pulsación (1 por
defecto) y pulsa **Guardar**. Funciona en segundo plano, incluso con el micrófono
pausado. No se asigna ninguna tecla sin tu elección. **Desactivar** permite apagarlo.

Para abrir directamente la configuración:

```powershell
.\.venv-yolo\Scripts\python.exe voice_counter.py --configure-shortcut
```

Se consulta el estado de Windows sin hooks ni bloqueo de controles. Si la entrada
tiene otra acción en el juego, seguirá ocurriendo: elige una que no uses para eso.
Las limitaciones de botones especiales y las opciones de configuración están en
[VOICE_SHORTCUTS.md](VOICE_SHORTCUTS.md). No requiere dependencias nuevas.

El audio se procesa localmente; no se guardan grabaciones ni se transmiten a un
servicio. Ruido, pronunciación, otras voces y altavoces pueden producir errores.
La puntuación de reconocimiento no es una precisión calibrada. Pausa la escucha
cuando hables de los comandos con otra persona o con el asistente.

El total empieza en cero por ejecución y vive en memoria hasta decir **guardar**.
Las partidas guardadas quedan en `reportes/cofres_por_partida.xlsx`, hoja Partidas,
con columnas Partida, Cofres, Fecha y Hora. No necesitas tener Excel instalado para
crear el archivo; se puede abrir después con Excel o una aplicación compatible.
La numeración de partidas continúa al reabrir. Cerrar o decir **reiniciar contador**
no guarda una partida: di **guardar** antes si quieres conservar el total.
No utiliza bases de datos ni carga acumulados en este modo. Se puede indicar
`--initial-count N` al reabrir para conservar un total explícito; no restaura el
historial de tandas anterior. Dataset y estadísticas históricas no se modifican.
`--excel-file RUTA.xlsx` permite elegir otro archivo. Si el libro está abierto y
bloqueado por Excel, ciérralo y vuelve a decir **guardar**; la cuenta se conserva.
`--listen` activa la escucha al abrir solo si lo pides; el inicio normal es pausado.
`--status-file RUTA` es diagnóstico local opcional de total/estado/posición, sin
transcripciones ni audio; se usó durante esta prueba para conservar el número.
Con `--voice-diagnostics` añade las últimas 12 lecturas saneadas de comandos,
puntuaciones por palabra, dispositivo/frecuencia activos y avisos de audio,
sin guardar audio ni conversación. El panel muestra “Oído” y el motivo de rechazo; en compacto, “?” indica que
la orden no se contó. No se completa un “más” que el modelo no haya reconocido.
El punto azul indica que oyó voz y espera una
pausa para cerrar la frase. Las hipótesis parciales nunca suman. Las tandas rápidas
se refuerzan en el vocabulario, pero su reconocimiento con ruido sigue requiriendo
una prueba real; no se completan números ausentes ni se baja el umbral de confianza.

## Visibilidad y micrófono

La ventana usa siempre encima y transparencia nativa, sin inyección ni acceso al
juego. Si Fortnite usa pantalla completa exclusiva puede ocultarla: utiliza el modo
ventana sin bordes. No se cambia automáticamente la configuración del juego.

`--expanded` abre con controles visibles; `--opacity 0.7` permite bajar la opacidad.
Los controles expandidos mantienen un fondo legible; el modo compacto deja libre
la mayor parte de la vista.

```powershell
.\.venv-yolo\Scripts\python.exe voice_counter.py --list-devices
.\.venv-yolo\Scripts\python.exe voice_counter.py --check
.\.venv-yolo\Scripts\python.exe voice_counter.py --device "G733" --opacity 0.8
.\.venv-yolo\Scripts\python.exe voice_counter.py --manual
```

`--check` consulta modelo/dispositivo sin grabar. Si Windows bloquea el micrófono,
revisa sus permisos manualmente; el programa no cambia privacidad ni seguridad.
Cerrar cancela el temporizador y solicita liberar el dispositivo. No instala hooks,
no simula acciones del jugador y no modifica Fortnite.

## Pruebas y límites

```powershell
.\.venv-yolo\Scripts\python.exe -B -m unittest test_voice_commands test_voice_amounts test_voice_sum_aliases test_voice_diagnostics test_voice_batches test_voice_fast_batches test_voice_reset test_voice_save test_voice_microphone test_voice_overlay test_voice_activity test_overlay_art test_voice_overlay_art test_voice_excel test_voice_excel_overlay test_voice_open test_voice_open_overlay test_voice_report_view test_voice_match_badge test_voice_register test_voice_register_view test_voice_register_overlay test_voice_register_integration -v
```

Las pruebas del micrófono usan dobles explícitos. Se comprobó además que el modelo
real conoce las dos palabras, carga el decodificador y no obtiene texto del silencio.
Eso no valida todavía acentos/ruido o precisión con tu voz; la prueba real consiste
en activar Escuchar y comprobar 0 → uno → 1 → repetir uno → 1; luego probar una tanda y deshacer.

Fuentes: [modelo español oficial de Vosk](https://alphacephei.com/vosk/models),
[ejemplo de micrófono Vosk](https://github.com/alphacep/vosk-api/blob/master/python/example/test_microphone.py)
y [sounddevice](https://python-sounddevice.readthedocs.io/en/latest/installation.html).
