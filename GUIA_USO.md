# Guía de uso — Fortnite Chest Tracker

## Abrir el ejecutable único

Abre el archivo `.exe` de la versión descargada desde Releases.

Esta variante se abre desde el `.exe` y no necesita una carpeta `_internal/` a su
lado. Incluye Python, el modelo español, el arte del cofre, las bibliotecas y la
documentación. No necesitas instalar Python ni Microsoft Excel. Una vez descargado
el archivo completo, el reconocimiento de voz funciona sin conexión a Internet.

Al abrir, PyInstaller extrae sus recursos a una carpeta temporal de Windows para
ejecutarlos. Es parte del arranque, no una instalación de Python. La extracción
puede tardar; los datos que guardas usan una carpeta persistente distinta.

## Conocer el contador compacto

La ventana comienza compacta y **pausada**:

- El número grande es el total de cofres de la partida en curso.
- **↶** deshace la última suma completa.
- **⋯** abre los controles; **Compactar** vuelve a la ventana pequeña.
- El punto indica el estado del micrófono. Puedes pulsarlo para escuchar o pausar.
- **P0**, **P1**… indica cuántas partidas hay en el registro guardado.

Arrastra el número o el cofre para mover la ventana. El contador permanece encima
de otras ventanas. Si no aparece sobre Fortnite, prueba el modo ventana sin bordes.
Compactar conserva el estado del micrófono: no lo pausa automáticamente.

## Consultar la ayuda y las licencias

Abre **⋯ → Ayuda y licencias**. La ventana contiene las pestañas **Ayuda** y
**Licencias**, con texto desplazable y botón **Cerrar**. También se cierra con X o
Esc. Puedes consultar la documentación mientras mantienes el contador abierto.

En el ejecutable único, la guía y los avisos legales están incluidos dentro del
archivo. No necesitas descargar documentos adicionales para consultarlos.

## Escuchar y sumar por voz

Pulsa **⋯ → Escuchar**. Espera a que se active la escucha; el punto verde indica
que está escuchando. El punto azul indica que ha oído voz y espera una pausa.
Di una orden por frase y deja una pausa breve al terminar.

| Di | Qué sucede |
| --- | --- |
| «Cofre» | Suma 1. |
| «Bóveda» | Suma 5. |
| «Más dos» o «sumar dos» | Suma 2 al total actual. |
| «Más cinco» o «sumar cinco» | Suma 5 al total actual. |
| «Uno dos tres» | Suma una tanda de 3. |
| «Deshacer» | Revierte la última suma completa. |
| «Reiniciar contador» | Pone el total en cero y vacía el historial de deshacer. |
| «Guardar» | Guarda la partida y después pone el total en cero. |
| «Ver Excel» | Abre el registro de partidas. |

«Más N» y «sumar N» aceptan una sola cantidad entera entre 1 y 10.000. Por ejemplo,
desde 8, «más dos» deja 10. No necesitas decir el siguiente número del marcador.
No se aceptan cero, cantidades negativas, decimales o dos órdenes mezcladas en una
frase, como «más uno más dos».

Una tanda comienza por uno y continúa sin saltos: «uno dos tres cuatro» suma 4.
Admite de 2 a **10** números. Una repetición adyacente no añade otra unidad.
Para sumar dos rápidamente también puedes decir «más dos».

En el modo predeterminado, un número aislado avanza únicamente al siguiente:
desde cero, «uno» deja 1; repetir «uno» conserva 1; después «dos» deja 2.
Las tandas y las órdenes «cofre», «bóveda» y «más N» suman al total actual.

Para pausar, abre los controles y pulsa **Pausar**, o pulsa el punto del micrófono.
La voz sólo se procesa cuando activas la escucha. El audio se reconoce localmente;
no se guardan grabaciones ni se envía audio a un servicio externo.

## Corregir el total en curso

Pulsa **↶**, el botón **Deshacer** o di «deshacer». Se revierte la última operación:
si la última orden fue «bóveda», se quitan los cinco; si fue una tanda de tres,
se quitan los tres. El total nunca queda negativo.

**Reiniciar** o «reiniciar contador» vuelve a cero sin guardar una partida y borra
el historial de deshacer y el cronómetro. La frase «reiniciar» sola no activa el comando de voz.
Antes de cerrar la aplicación, guarda la partida si quieres conservar ese total.

## Guardar y consultar las partidas

Di **«guardar»**, pulsa **Guardar** o usa el atajo de guardado. El registro recibe una fila con identificador
de partida, cofres, fecha, hora, período y duración cuando se midió. Sólo después de escribir correctamente
el archivo, el contador vuelve a cero y comienza una nueva partida.

Si el guardado falla, se conserva el total. Cierra el libro si otra aplicación lo
tiene bloqueado y vuelve a intentarlo. No pulses Reiniciar para resolver un fallo
de guardado. El cronómetro sigue corriendo durante el fallo para poder reintentar.

Di **«ver Excel»** o pulsa **Ver Excel** para abrir el editor integrado, que funciona
sin Office. «Ver CSV» abre ese mismo registro `.xlsx`; no crea otro archivo CSV.
Puedes mover o maximizar el editor y cerrarlo sin cerrar el contador.

La etiqueta **P** muestra la cantidad de partidas que permanecen registradas.
Sus identificadores pueden tener huecos tras eliminar filas: no se renumeran ni
se reutilizan. La fecha y la hora son las del guardado, no la duración de la partida.

## Cronómetro por partida

El reloj pequeño del overlay empieza con la primera suma aceptada, normalmente
al pasar de 0 a 1. También empieza si el primer comando es «bóveda», «más cinco»
o una tanda de números. No mide el tiempo previo al primer cofre.

Al guardar se registra el tiempo hasta la solicitud de guardado, excluyendo la
escritura del Excel. El contador y el cronómetro vuelven a cero sólo si el archivo
se guarda correctamente. Deshacer, pausar el micrófono y abrir el editor conservan
el tiempo en curso. **Reiniciar** descarta tanto el total como el cronómetro.

En el editor, **Duración** se muestra como horas:minutos:segundos. El Excel y sus
exportaciones guardan el valor numérico en **Duración (s)**. Las partidas antiguas
aparecen con **—**; no se inventa su tiempo. La primera ampliación de un libro
existente conserva un respaldo previo. Guardar sin haber contado ningún cofre
registra una partida sin duración. Un total inicial explícito empieza a medirse
al abrir la app; no recupera tiempo de una ejecución anterior.

## Editar días y períodos

La columna lateral contiene los días y períodos del registro. Selecciona uno para
consultarlo; **Todas · resumen** reúne las partidas de todos ellos.

- **Nuevo período…** crea un nombre para organizar las próximas partidas.
- **Renombrar…** cambia el nombre conservando las partidas asociadas.
- **Usar para guardar** elige el destino de los próximos guardados.
- **Día actual (automático)** vuelve a agrupar por fecha.
- **Editar…** corrige la cantidad de una partida o la mueve de período.
- **Eliminar…** quita la partida seleccionada después de confirmar.

Elegir un filtro para mirar otro día no cambia por sí solo el destino del próximo
guardado. El destino aparece indicado en la parte superior del editor.

La **papelera 🗑** junto a un día o período elimina ese período y **todas sus
partidas**. Lee la cantidad de partidas y cofres de la confirmación. **No** es la
opción predeterminada. «Todas · resumen» no tiene papelera.

Si eliminas el período de guardado, las próximas partidas vuelven al día actual.
El día actual puede reaparecer vacío para recibir futuros guardados. Las ediciones
y los borrados del registro conservan el total y el historial de la partida en curso.

Antes de corregir, renombrar o eliminar datos se conserva un respaldo del libro.
Si el archivo cambió mientras confirmabas la operación, se actualiza la vista y
se pide revisar el estado actual antes de reintentar.

Usa **Exportar período…** o **Exportar todo…** para crear una copia `.xlsx` donde
elijas. La copia contiene un resumen y una hoja por período; el registro principal
sigue recibiendo las nuevas partidas.

## Elegir atajos de teclado o mouse

Los atajos son opcionales para **Sumar**, **Deshacer** y **Guardar partida**.
No se asignan teclas nuevas automáticamente; se conserva tu atajo de suma actual.
Para usar, por ejemplo, el lateral X2:

1. Abre **⋯ → Atajos…** y pulsa **Configurar** junto a la acción elegida.
2. Pulsa **Capturar tecla o botón del mouse**, suelta ese clic y pulsa **X2**.
3. Comprueba que el nombre mostrado corresponde al botón que querías.
4. Para Sumar, elige cuántos cofres añadir. Deja marcado **Atajo activado** y pulsa **Guardar**.
5. Vuelve al juego y prueba una pulsación.

Puedes escoger una tecla, una combinación con Ctrl/Alt/Shift o un botón izquierdo,
derecho, central, X1 o X2. La rueda y los botones DPI especiales dependen de cómo
los exponga Windows; no siempre se pueden capturar.

Cada atajo ejecuta su acción una vez por pulsación; mantenerlo presionado no
repite sumas, deshacer ni guardados. Funcionan aunque el micrófono esté pausado.
Mientras usas los controles o editas datos en esta aplicación quedan suspendidos.
No puedes asignar la misma combinación habilitada a dos acciones. Si pulsas dos
acciones distintas simultáneamente, se ignoran para evitar un guardado accidental.

El atajo **no bloquea los controles del juego**. Elige una entrada que no uses para
otra acción. Para quitar uno, entra en **Atajos… → Configurar → Desactivar**. Cancelar el diálogo
conserva tu configuración anterior. Durante una captura, Esc cancela la captura.

## Ubicación de tus datos

En la versión ejecutable, pega esta ruta en la barra del Explorador de archivos:

```text
%LOCALAPPDATA%\FortniteChestTracker
```

| Archivo o carpeta | Contenido |
| --- | --- |
| `reportes/cofres_por_partida.xlsx` | Registro principal de partidas. |
| `reportes/respaldo/` | Copias anteriores de las ediciones y los borrados. |
| `voice_shortcuts.json` | Atajo configurado. |

Haz una copia de esa carpeta para conservar tus datos al cambiar de equipo.
Guardar una partida crea o actualiza el Excel; editar o borrar datos puede crear
respaldos, y guardar un atajo crea su configuración. Los recursos del programa usan
TEMP durante el arranque y los datos que guardas se conservan en esta carpeta.

En el mismo equipo y perfil de Windows, cerrar la aplicación o reemplazar su `.exe`
conserva esos datos. Cierra la aplicación antes de actualizarla. El modelo, el arte
y la documentación se extraen desde el ejecutable, separados de tus datos.
Desde el código fuente, las rutas predeterminadas están junto al proyecto.

## Si algo no funciona

- **No reconoce una orden:** comprueba que está escuchando, habla una orden completa
  y deja una pausa. Abre los controles para leer el motivo de rechazo. El ruido,
  el dispositivo y la pronunciación pueden afectar al reconocimiento.
- **No hay micrófono:** revisa el dispositivo de entrada y sus permisos en Windows.
  Los botones y el atajo siguen disponibles si el micrófono falla.
- **Falta un recurso al abrir el ejecutable:** comprueba que tienes el archivo
  completo y conserva el mensaje de error.
- **No guarda Excel:** conserva el total, cierra el libro en otras aplicaciones y
  reintenta. Si el archivo se editó fuera del tracker, pulsa Actualizar y revísalo.
- **El atajo no responde:** confirma que está activado, vuelve al juego y suelta el
  botón antes de pulsarlo de nuevo. Puedes capturar otra entrada.
- **Windows bloquea el inicio:** conserva el mensaje para revisarlo. El formato de
  un solo archivo no garantiza que una directiva de control de aplicaciones lo permita.

La aplicación cuenta órdenes voluntarias. No detecta por sí sola aperturas o
destrucciones de cofres y no se garantiza compatibilidad con sistemas antitrampas.
