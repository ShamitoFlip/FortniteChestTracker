Primera versión empaquetada del contador flotante por voz para Windows x64.

- Órdenes locales: cofre (+1), bóveda (+5), más/sumar una cantidad y deshacer.
- Tandas consecutivas de hasta diez números, reinicio y guardado por partida.
- Atajo configurable de teclado o mouse, sin bloquear los controles del juego.
- Registro Excel editable con períodos, exportación y papelera con confirmación.
- Modelo español incluido para uso sin conexión; no requiere Python ni Excel
  instalado para el diseño de distribución.
- Los datos se guardan en `%LOCALAPPDATA%\FortniteChestTracker`.

Extrae el ZIP completo y conserva `_internal` junto al ejecutable.

Validación del código: 331 pruebas del contador y 7 de rutas aprobadas en un
entorno limpio. El diagnóstico desde Python cargó Vosk, PortAudio, el arte y Tk,
y verificó escritura de un Excel temporal sin grabar audio. Estas pruebas no
miden la precisión acústica con voz real.

El ejecutable se compiló, pero su arranque local fue bloqueado por una política
de control de aplicaciones de Windows antes de iniciarse. No se modificó la
protección del equipo. Esta compilación queda marcada como **no validada en
ejecución** en `BUILD_INFO.json`. No se presenta como instalador firmado ni se
afirma que haya superado una prueba de arranque en otro equipo.

No se incluyen estadísticas, Excel, vídeos, capturas, modelos YOLO ni datos
personales del desarrollador. La detección automática de cofres por visión
permanece como trabajo experimental separado y no forma parte del ejecutable.
