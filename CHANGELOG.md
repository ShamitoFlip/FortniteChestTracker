# Historial de cambios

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
[las notas del ejecutable único](docs/RELEASE_NOTES_SINGLEFILE.md).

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
