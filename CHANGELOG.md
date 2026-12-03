# Historial de cambios

## v0.3.0 — 2026-12-03

- Tres atajos configurables de teclado o mouse: sumar, deshacer y guardar partida.
  Se conserva el atajo existente al leer ajustes anteriores. La nueva configuración
  evita combinaciones duplicadas y no repite acciones al mantener una tecla.
- Cronómetro visible desde la primera suma, también para tandas o «bóveda».
  Usa un reloj monotónico, continúa al deshacer o pausar el micrófono, y se reinicia
  tras guardar correctamente o reiniciar el contador.
- El guardado por voz, botón o atajo registra la duración al solicitarlo. Un error
  conserva el tiempo y el total; no incluye el tiempo de escritura en la duración.
- Columna de duración en el editor y en las exportaciones Excel. Las partidas
  anteriores conservan sus datos y muestran tiempo desconocido. La primera
  ampliación del libro conserva una copia de respaldo.
- Sin nuevas dependencias ni cambios en la confianza del reconocimiento de voz.

Pasaron 346 comprobaciones de compatibilidad y 19 nuevas de integración; también
se comprobaron migración, respaldos, errores atómicos y exportaciones temporales.
El EXE completó el diagnóstico aislado con sólo su copia, salida 0 y sin grabar
audio. No se ha evaluado en otro PC ni se afirma precisión acústica adicional.

## v0.2.1 — 2026-12-02 — Código optimizado; ejecutable sin validar

- Menos trabajo en reposo: el sondeo de voz se reduce en pausa y se detiene en
  modo manual; los atajos sin asignar o deshabilitados no programan consultas.
- El atajo conserva la comprobación de la tecla principal cada 20 ms y consulta
  modificadores sólo ante una pulsación nueva.
- Caché de lecturas Excel verificada por SHA256 y día; contador y editor comparten
  el lector. Las escrituras, revisiones y respaldos mantienen sus comprobaciones.
- Actualizar un registro sin cambios conserva sus filas, selección y posición;
  los números sin cambios no provocan nuevos ajustes del texto del overlay.
- Inicio con un total explícito más rápido, conservando Deshacer por unidad.
- Sin nuevas dependencias ni cambios en las reglas o confianza del reconocimiento.
- Proyecto reducido al contador de voz, herramientas de distribución y documentación.
  Los archivos locales de entrenamiento, modelos y estadísticas se conservan.

Las mediciones de tareas aisladas no representan precisión acústica ni una mejora
medida de los FPS del juego. Las comprobaciones se ejecutan temporalmente fuera
del proyecto; no se vuelven a añadir los archivos de pruebas eliminados.

Pasaron 346 comprobaciones de regresión y los casos adicionales de caché,
temporizadores y reapertura del editor. El código arranca y completa el diagnóstico
sin grabar audio. El EXE x64 generado pasó la inspección estática de recursos,
icono y ausencia de consola, pero Windows bloqueó su lanzamiento con una política
de control de aplicaciones (4551). No se publica como Release validada. La descarga
principal sigue siendo v0.2.0; no se cambiaron las protecciones de Windows.

## v0.2.0 — 2026-12-02

- Nueva distribución en un único `.exe` para Windows x64, con Python, modelo
  español, bibliotecas, arte, guía y avisos de terceros incluidos.
- Extracción temporal de recursos durante el arranque mediante PyInstaller;
  se conservan informes, respaldos y configuración en
  `%LOCALAPPDATA%\FortniteChestTracker`.
- Ventana integrada **Ayuda y licencias** para consultar la guía y los textos legales.
- Icono del ejecutable basado en el cofre actual.
- Compilación mediante `build_singlefile.ps1`, desde `.venv-build` separado del
  entorno de visión, con checksum e informe de validación junto al artefacto.
- Se conserva el formato carpeta de v0.1.0 como alternativa. Las herramientas
  experimentales de visión y vídeo continúan en el repositorio y no se empaquetan
  en el contador de voz.

El candidato compilado aprobó la ejecución desde una copia aislada con sólo el
`.exe`: modelo, interfaz, cofre, deshacer +5, licencias, audio y Excel temporal,
sin grabar audio. También se aprobaron 346 pruebas del código. La Release está
publicada y la validación remota sigue pendiente; no se ha probado en otro PC o una VM sin
Python instalado. Consulta
[la documentación de distribución](docs/DISTRIBUCION.md).

## v0.1.0 — 2026-12-02

Primera versión preparada para distribuir el contador por voz en Windows.

- Contador flotante compacto con cofre, animación de suma, indicador de micrófono,
  etiqueta de partidas guardadas y acceso directo ↶ para deshacer.
- Reconocimiento local en español con escucha voluntaria y pausa; órdenes
  «cofre» (+1), «bóveda» (+5), «más N», «sumar N», números consecutivos y tandas
  de hasta diez, con una orden por frase.
- Deshacer por operación y reinicio del contador sin guardar.
- Registro Excel por partida con fecha, hora y período. Un fallo de guardado
  conserva el total para reintentar.
- Editor oscuro para corregir partidas, administrar períodos y exportar Excel,
  sin requerir Microsoft Excel instalado.
- Papelera por día o período con confirmación y opción No predeterminada;
  «Todas · resumen» permanece como filtro sin papelera.
- Respaldos antes de editar o borrar, revisión de cambios concurrentes e
  identificadores de partidas que no se renumeran ni reutilizan.
- Atajo opcional de teclado o mouse con modificadores, captura explícita y
  cantidad configurable. Sin asignación predeterminada; el usuario puede elegir X2.
- Separación de recursos incluidos y datos personales para el ejecutable:
  informes y configuración bajo `%LOCALAPPDATA%\FortniteChestTracker`.
- Documentación de uso y arquitectura; las herramientas experimentales de visión
  y vídeo se conservan como un circuito independiente.

Las pruebas automatizadas cubren el comportamiento del software. Esta versión no
declara precisión acústica validada, detección automática validada de eventos del
juego ni compatibilidad garantizada con sistemas antitrampas.
