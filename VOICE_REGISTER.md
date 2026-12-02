# Registro editable de partidas

El comando «ver Excel» abre el registro integrado con tema oscuro. Se puede usar
sin instalar Microsoft Excel. El archivo principal sigue en
`reportes/cofres_por_partida.xlsx` y las partidas anteriores se conservan.

## Períodos de juego

La lista lateral reúne las partidas por período. Al principio se agrupan por su
fecha de guardado, por ejemplo «Día 01/12/2026». Puedes crear nombres como
«Día 1», «Búsqueda de cofres 1» o «Prueba del micrófono».

- Selecciona un período para consultar sus partidas y su total de cofres.
- Usa la opción de nuevo período para crear uno con el nombre que quieras.
- Elige «Usar para guardar» para enviar allí las próximas partidas del comando
  «guardar». La selección para consultar y el destino de guardado son independientes.
- Renombrar un período mantiene sus partidas asociadas.
- La vista de todas las partidas reúne el registro completo.

Los totales muestran partidas registradas y cofres de esas partidas. Las horas de
las filas son horas de guardado; no representan automáticamente inicio, fin ni
duración de una partida de Fortnite.

## Corregir y eliminar pruebas

Selecciona una partida y pulsa Editar para corregir sus cofres o moverla de período.
Su identificador y fecha/hora se conservan. Para quitar una prueba, selecciona esa
fila y pulsa Eliminar: la ventana muestra qué partida vas a eliminar y pide confirmar.

La **papelera 🗑 a la derecha de cada día o período** permite quitar el período y
todas sus partidas. La confirmación indica cuántas partidas y cofres se eliminarán;
**No** es la opción predeterminada. «Todas · resumen» no tiene papelera.
Se conserva un respaldo antes de escribir y el contador de la partida en curso no
cambia. Si borras el destino de guardado, los próximos guardados vuelven al día
actual. El día actual puede reaparecer vacío para recibir futuras partidas.

Cada corrección, borrado o cambio de nombre conserva un respaldo del archivo previo
en `reportes/respaldo/`. Las operaciones se escriben mediante archivo temporal y
reemplazo; si el Excel está bloqueado o los datos cambiaron desde que abriste la
edición, se mantiene el archivo vigente y se informa el problema.

Los identificadores no se renumeran ni se reutilizan tras borrar una partida.
La etiqueta P del overlay refleja cuántas partidas quedan en el registro, aunque
los números de sus filas tengan huecos. Editar el registro no cambia los cofres de
la partida en curso. El comando de voz «deshacer» sigue actuando sobre el contador.

## Exportar a Excel

El botón Exportar permite elegir dónde guardar un archivo `.xlsx` del período
seleccionado. La opción de exportar todo incluye todos los períodos.

El archivo exportado es una copia del estado actual: contiene un resumen con las
cantidades de partidas y cofres, y una hoja por período. Los nombres de hojas se
adaptan al límite de Excel sin cambiar el nombre del período dentro del registro.
El registro principal sigue recibiendo las próximas partidas del tracker.

La exportación no necesita que Excel esté instalado. Cuando tengas una aplicación
compatible, abre la copia exportada para consultar o compartir los resultados.

## Iniciar en Windows

En PowerShell de VS Code:

```powershell
cd D:\FortniteChestTracker
.\.venv-yolo\Scripts\python.exe voice_counter.py --show-report
```

Al iniciar normalmente, el micrófono está pausado. Activa Escuchar cuando vayas a
contar. Si el tracker ya está abierto, usa «ver Excel» o el botón Ver Excel de sus
controles para abrir el registro de esa misma instancia.

Este registro usa archivos Excel. Las bases SQLite, el dataset y los modelos del
proyecto anterior no se modifican desde el editor.
