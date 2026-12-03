# Arquitectura del contador

`voice_counter.py` compone la aplicación de voz, registro Excel, atajo e interfaz Tk.
El inicio normal muestra el contador compacto con el micrófono pausado.

```text
Micrófono → voice_microphone → voice_commands → voice_overlay
                                              ↑          ↓
                            voice_shortcuts ──┘     voice_excel
                                                       ↕
                                                voice_report_view
```

| Archivo | Responsabilidad |
| --- | --- |
| `voice_counter.py` | Inicio, argumentos, conexiones de componentes y cierre. |
| `voice_commands.py` | Órdenes, cantidades, tandas, total e historial de deshacer. |
| `match_timer.py` | Tiempo monotónico desde la primera suma y formato HH:MM:SS. |
| `voice_microphone.py` | Vosk y sounddevice en un hilo, con eventos y generaciones de escucha. |
| `voice_overlay.py` | Interfaz compacta/expandida, controles, animación, micrófono y etiqueta P. |
| `overlay_art.py` | Carga del cofre y sus fotogramas con transparencia. |
| `voice_excel.py` | Partidas, períodos, revisiones, respaldos y exportaciones Excel. |
| `voice_report_view.py` | Editor oscuro, filtros y confirmaciones de borrado. |
| `voice_shortcuts.py` | Estado de una tecla o botón elegido y configuración JSON. |
| `voice_shortcut_dialog.py` | Captura voluntaria, revisión, guardado y desactivación del atajo. |
| `voice_diagnostics.py` | Presentación acotada de órdenes y motivos de rechazo. |
| `voice_setup.py` | Descarga explícita y comprobación del modelo español. |
| `app_paths.py` | Separación de recursos del programa y datos persistentes. |
| `bundle_help.py` | Visor no modal de guía y licencias incluidas. |
| `bundle_smoke.py` | Diagnóstico integrado del ejecutable, sin grabar audio. |
| `packaging_config.py` | Selección de recursos y bibliotecas de la distribución. |
| `FortniteChestTracker-onefile.spec`, `build_singlefile.ps1` | Construcción del archivo único, checksum y diagnóstico. |
| `scripts/collect_licenses.py` | Inventario y avisos de terceros. |
| `scripts/inspect_executable.py` | Inspección estática de formato, recursos y módulos. |
| `scripts/audit_publication.py` | Comprobación de archivos destinados a publicarse. |

El hilo del micrófono emite eventos que Tk procesa con un temporizador. Sólo los
resultados finales aceptados modifican el total; los parciales muestran actividad.
Cada suma queda como una operación para Deshacer. Reiniciar vacía ese historial.
El audio se procesa localmente en memoria.

El cronómetro pertenece al overlay y comienza con la primera suma aceptada.
No depende del micrófono ni del reloj civil. Guardar captura los segundos antes
de escribir; sólo una escritura correcta reinicia tiempo y contador. El adaptador
de guardado antiguo de un argumento se conserva; la aplicación usa el callback
temporizado. Excel añade una columna opcional numérica y mantiene en blanco los
tiempos históricos desconocidos; su primera migración respalda el libro previo.

El sondeo de voz usa 50 ms durante la escucha y 250 ms en pausa; en modo manual
no programa ese temporizador. El atajo usa 20 ms sólo si está asignado, habilitado
y disponible. Consulta los modificadores al detectar una pulsación nueva, sin
cambiar la frecuencia de lectura de la tecla principal.

El atajo consulta el estado de Windows y cuenta una transición por pulsación. La
captura amplia sólo ocurre al solicitarla; el conteo se suspende al usar controles.
Las acciones sumar, deshacer y guardar comparten una lectura de teclas primarias
y modificadores, evitando callbacks por acción. Los ajustes v1 se leen como suma;
el guardado de configuración escribe v2 con las tres acciones y detecta conflictos.
El editor actualiza P y el destino de guardado sin cambiar los cofres en curso.
Las mutaciones del libro comprueban revisiones, conservan respaldos y reemplazan
el archivo después de escribirlo; sus identificadores no se reutilizan al borrar.

El contador y el editor comparten un lector del registro. Las consultas leen los
bytes y verifican SHA256 y día actual antes de reutilizar un snapshot inmutable;
un archivo cambiado o dañado no devuelve datos de la caché. Las mutaciones siguen
releyendo y validando el libro. El editor conserva las filas y la posición cuando
se actualiza un snapshot idéntico.

En una medición local con un libro sintético de 1.000 partidas, la mediana de 15
consultas repetidas sin cambios pasó de 69,5 ms a 0,66 ms. En dos segundos con Tk
oculto, voz pausada y sin atajo, los callbacks pasaron de 96 a 7. Son mediciones
de esas tareas: no estiman precisión de voz, FPS del juego ni consumo total.

PyInstaller incluye intérprete, modelo, bibliotecas, arte y documentación en el
`.exe` y extrae recursos a TEMP al abrir. `resource_root()` resuelve esos recursos;
`user_data_root()` apunta a `%LOCALAPPDATA%\FortniteChestTracker` en el ejecutable.
Los reportes, respaldos y ajustes persisten separados. Desde fuente, las rutas
predeterminadas están junto al proyecto. La inspección estática y el diagnóstico
de ejecución registran resultados distintos; ninguno mide precisión acústica.

Consulta [la guía](../GUIA_USO.md), [compilación](DISTRIBUCION.md) y [licencias](LICENCIAS.md).
