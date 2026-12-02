# Historial de cambios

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
