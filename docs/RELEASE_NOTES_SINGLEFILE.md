# v0.2.0 — ejecutable único para Windows

**Estado: candidato compilado y validado en ejecución aislada. Publicación pendiente.**

Esta versión empaqueta la aplicación actual de contador de cofres por voz, botones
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

## Validación realizada y alcance

- **Código:** 346 pruebas aprobadas.
- **Inspección estática:** ejecutable Windows x64 sin consola, icono del cofre
  incluido y archivos de modelo/arte coincidentes por SHA256. No se detectaron
  archivos privados ni módulos de visión/GPU en el archivo inspeccionado.
- **Ejecución aislada:** se copió únicamente el `.exe` a una carpeta temporal,
  con PATH limitado a Windows y sin variables de configuración de Python. El
  proceso confirmó `frozen: true`, cargó el modelo, Tk, overlay, cofre, ayuda y
  licencias y la biblioteca de audio; deshizo una suma de cinco y completó un
  guardado/lectura de Excel temporal. Terminó con código 0, sin grabar audio.
- **Tamaño del candidato:** aproximadamente 74 MiB. El checksum y el tamaño
  exactos corresponden al artefacto final y a sus archivos de verificación.

La prueba se realizó en el equipo de compilación, que tiene Python instalado,
aislando el proceso de su configuración. No se ha probado en otro PC ni en una
VM sin Python preinstalado. La validación remota de CI está pendiente.

Windows había bloqueado el ejecutable anterior de carpeta antes de arrancarlo;
no se modificaron controles de aplicaciones para probar v0.2.0. El compilador
singlefile conserva resultados de ejecución separados de la inspección estática
y registra cualquier bloqueo como `status: blocked`, `success: false`.

Las comprobaciones automatizadas verifican comportamiento y carga de componentes;
no acreditan precisión acústica con todos los micrófonos, acentos o niveles de ruido.
El contador no declara detección automática validada de aperturas/destrucciones ni
compatibilidad garantizada con sistemas antitrampas. El ejecutable no está firmado.

Más información: [guía de uso](../GUIA_USO.md),
[compilación y verificación](DISTRIBUCION.md) y [licencias](LICENCIAS.md).
