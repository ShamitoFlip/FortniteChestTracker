# v0.2.0 — ejecutable único para Windows

**Estado: en preparación. Publicación y validación del ejecutable pendientes.**

Esta versión prepara la aplicación actual de contador de cofres por voz, botones
y atajo como un único archivo para Windows x64:

```text
FortniteChestTracker-0.2.0-windows-x64.exe
```

No se anuncia todavía una descarga de v0.2.0. Las versiones que se publiquen
aparecerán en [Releases](https://github.com/ShamitoFlip/FortniteChestTracker/releases).

## Cambios de distribución

- Un solo `.exe`, sin `_internal/` ni documentación externa necesarios a su lado.
- Python, modelo español, bibliotecas, cofre y documentación incluidos.
- Icono basado en el cofre actual.
- **⋯ → Ayuda y licencias** abre una ventana con la guía y los avisos de terceros.
- Compilación desde el entorno dedicado `.venv-build` mediante
  `build_singlefile.ps1 -Version 0.2.0`.
- Checksum `.exe.sha256` e informe `.exe.validation.json` junto al artefacto para
  revisar su integridad y el resultado de las comprobaciones.

La aplicación conserva el contador compacto, escucha/pausa, «cofre» (+1), «bóveda»
(+5), cantidades y tandas, Deshacer, registro Excel, edición de días y períodos,
papelera con confirmación y atajo voluntario de teclado o mouse. La variante
carpeta de v0.1.0 sigue disponible como formato anterior.

## Arranque y datos

PyInstaller extrae los recursos a una carpeta temporal de Windows al abrir. Es
parte normal de la ejecución y puede añadir tiempo al arranque; no instala Python.
El reconocimiento se hace localmente con el modelo incluido.

Los informes, respaldos y preferencias se crean bajo
`%LOCALAPPDATA%\FortniteChestTracker`. Persisten al cerrar o al reemplazar el `.exe`
en el mismo equipo y perfil. La distribución de un solo archivo no elimina esas
escrituras ni convierte el registro Excel en datos embebidos en el programa.

El paquete no contiene vídeos, capturas, datasets, informes ni ajustes privados.
Las herramientas experimentales de visión y vídeo permanecen en el repositorio;
no se empaquetan OpenCV, YOLO, torch ni CUDA en la aplicación de voz.

## Validación pendiente

La línea base anterior aprobó 338 pruebas de código y rutas. El diagnóstico de
componentes desde Python también verificó modelo, arte, Tk, PortAudio y Excel
temporal. Windows bloqueó el anterior ejecutable de carpeta antes del arranque
mediante una directiva de control de aplicaciones; no se modificó esa protección.
La validación remota no ha concluido.

Esos antecedentes no validan v0.2.0. El compilador singlefile siempre intenta
ejecutar el diagnóstico del nuevo artefacto; si el sistema lo bloquea, conserva un
informe con `status: blocked` y `success: false`. Sólo un resultado real satisfactorio
permitirá actualizar estas notas como ejecutable validado.

Las comprobaciones automatizadas verifican comportamiento y carga de componentes;
no acreditan precisión acústica con todos los micrófonos, acentos o niveles de ruido.
El contador no declara detección automática validada de aperturas/destrucciones ni
compatibilidad garantizada con sistemas antitrampas. El ejecutable no está firmado.

Más información: [guía de uso](../GUIA_USO.md),
[compilación y verificación](DISTRIBUCION.md) y [licencias](LICENCIAS.md).
