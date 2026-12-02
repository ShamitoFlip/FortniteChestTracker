# Atajo de teclado o mouse

En los controles del contador, abre **Atajo…**. Si está compacto, pulsa primero **⋯**.

1. Pulsa **Capturar tecla o botón del mouse**.
2. Suelta el clic de apertura y pulsa tu tecla, combinación o botón.
3. Elige los cofres por pulsación: por defecto, **1**.
4. Pulsa **Guardar** y vuelve al juego para probarlo.

Se admite un atajo a la vez, de teclado o mouse, con Ctrl, Alt o Shift opcionales.
En mouse admite clic izquierdo, derecho, central y laterales X1/X2. Girar la rueda
no es un botón; los botones Fn, DPI o especiales del fabricante solo pueden usarse
si Windows los presenta como tecla o botón estándar.

El atajo funciona en segundo plano aunque el micrófono esté pausado. Al configurar
o editar controles de esta aplicación, su conteo queda suspendido. Mantener pulsado
el botón no repite la suma: suelta y vuelve a pulsar para contar otra vez.

La aplicación consulta el estado de Windows; no instala hooks, no reserva el atajo
ni bloquea los controles del juego. Si esa entrada tiene una acción en Fortnite u
otra aplicación, esa acción seguirá ocurriendo. Elige una entrada que no uses para
otra acción. No se pueden descubrir automáticamente todas las asignaciones de
otros programas. Referencia: [GetAsyncKeyState de Microsoft](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getasynckeystate).

En **Atajo…** puedes desmarcar **Atajo activado** o pulsar **Desactivar**. La elección
se guarda en `voice_shortcuts.json` junto al código. Sin configuración previa no
hay ninguna tecla activada. Cancelar conserva la configuración anterior.

## Comando bóveda

Con la escucha activada, **«bóveda»** añade **5 cofres** y **«deshacer»** revierte esos
cinco juntos. Se conserva una orden por frase y el umbral de reconocimiento actual.
La gramática también acepta la escritura sin tilde, «boveda».

## Iniciar en Windows

```powershell
cd D:\FortniteChestTracker
.\.venv-yolo\Scripts\python.exe voice_counter.py --configure-shortcut
```

`--no-shortcuts` desactiva los atajos durante esa ejecución. `--shortcut-settings`
permite elegir otro archivo de configuración. El editor de períodos y la exportación
Excel siguen disponibles con **Ver Excel**. No se han añadido dependencias.
