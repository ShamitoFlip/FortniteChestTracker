# Fortnite Chest Tracker

Contador flotante para Windows con voz en español, botones y un atajo opcional de
teclado o mouse. Abre compacto y con el micrófono pausado.

## Abrir la aplicación

[Descargar FortniteChestTracker v0.2.0 para Windows x64](https://github.com/ShamitoFlip/FortniteChestTracker/releases/download/v0.2.0/FortniteChestTracker-0.2.0-windows-x64.exe).

1. Abre `FortniteChestTracker-0.2.0-windows-x64.exe`.
2. Pulsa **⋯ → Escuchar** y di una orden completa, dejando una pausa al terminar.
3. Consulta **⋯ → Ayuda y licencias** para ver la guía incluida.

Sólo necesitas el `.exe`: incluye Python, el modelo español y el arte del cofre.
Al abrir extrae recursos a una carpeta temporal de Windows. No requiere instalar
Python ni Microsoft Excel; el reconocimiento funciona localmente sin enviar ni
guardar grabaciones de audio.

El código incluye las optimizaciones de v0.2.1. Su compilación local pasó la
inspección estática, pero Windows bloqueó el arranque (control de aplicaciones,
código 4551). No se ha publicado como actualización validada ni reemplaza v0.2.0.
Consulta [el estado de distribución](docs/DISTRIBUCION.md).

## Controles principales

| Orden o control | Resultado |
| --- | --- |
| «Cofre» / +1 | Suma 1. |
| «Bóveda» | Suma 5. |
| «Más N» / «sumar N» | Suma una cantidad entera de 1 a 10.000. |
| «Uno dos tres» | Suma una tanda; admite hasta diez números consecutivos desde uno. |
| «Deshacer» / ↶ | Revierte la última suma completa. |
| «Reiniciar contador» | Vuelve a cero y vacía el historial de deshacer. |
| «Guardar» | Guarda una partida en Excel y después vuelve a cero. |
| «Ver Excel» | Abre el editor de partidas, días y períodos. |

El editor permite corregir partidas, exportar Excel y eliminar un día o período
con su papelera y confirmación. Conserva respaldos y mantiene intacta la cuenta
en curso. **P** muestra cuántas partidas permanecen guardadas.

En **⋯ → Atajos…** puedes elegir una tecla, una combinación con Ctrl/Alt/Shift o
un botón del mouse, incluido X2. No hay un atajo predeterminado activado. La entrada
sigue llegando al juego: elige una que no uses para otra acción.

El código actual añade atajos independientes para **Deshacer** y **Guardar partida**.
El cronómetro empieza con la primera suma aceptada y guarda su duración en Excel
al pedir Guardar. Un fallo de guardado conserva el total y el reloj en curso.
Las partidas anteriores conservan sus cantidades y no reciben tiempos inventados.

## Tus datos

El ejecutable guarda en `%LOCALAPPDATA%\FortniteChestTracker`:

- `reportes/cofres_por_partida.xlsx`: partidas.
- `reportes/respaldo/`: copias previas de ediciones y borrados.
- `voice_shortcuts.json`: atajo configurado.

Actualizar o mover el `.exe` en el mismo equipo y perfil conserva esos datos.
La organización del proyecto conserva los reportes, respaldos, ajustes, modelos y
demás archivos locales; los datos privados no se borran ni se publican en Git.
Desde el código, las rutas predeterminadas están junto al proyecto.

## Ejecutar desde el código

Usa Python 3.12 en Windows, dentro de la carpeta del proyecto:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe voice_setup.py
.\.venv\Scripts\python.exe voice_counter.py
```

`voice_setup.py` descarga explícitamente el modelo español una vez. Puedes abrir
con `--expanded`, elegir micrófono con `--device "Nombre"`, consultar dispositivos
con `--list-devices` o usar sólo botones y atajo con `--manual`.
`voice_counter.py --help` muestra las opciones disponibles.

## Documentación

- [Guía de uso](GUIA_USO.md).
- [Compilar y verificar el ejecutable](docs/DISTRIBUCION.md).
- [Arquitectura](docs/ARQUITECTURA.md).
- [Licencias y atribuciones](docs/LICENCIAS.md).
- [Cambios](CHANGELOG.md).

El contador refleja las órdenes aceptadas. El ruido, el micrófono y la pronunciación
pueden afectar al reconocimiento. El modelo español de Vosk usa Apache 2.0; sus
avisos y los de las dependencias están incluidos en **Ayuda y licencias**.

[Código fuente](https://github.com/ShamitoFlip/FortniteChestTracker) ·
[Versiones y checksums](https://github.com/ShamitoFlip/FortniteChestTracker/releases).
