# Corrección de detección y estadísticas — 12/11/2026

Ejecutar desde PowerShell de VS Code:

```powershell
cd D:\FortniteChestTracker
.\.venv\Scripts\python.exe main.py --detector hybrid --monitor 1 --preview --preview-monitor 2 --fps 30 --infer-fps 5 --confirm-window 5
```

Cada ejecución crea una sesión en cero. La vista y la consola no cargan acumulados.
La partida 1 es un segmento inicial declarado, NO un límite detectado por Fortnite.
Pulsa P con foco en la previsualización o terminal para cerrar el segmento actual e iniciar
la siguiente partida. F finaliza el segmento. Un evento posterior sin partida activa crea
un segmento nuevo. Usa estos controles en los límites reales para obtener una fila por partida;
no se detectan automáticamente lobby, victoria ni derrota. Las teclas no accionan el juego.
Q/q/ESC, X o Ctrl+C cierran el tracker y cierran el segmento con motivo tracker_shutdown,
que no se presenta como un fin de partida detectado. Los indeterminados van aparte.

CSV exclusivo de la sesión: reportes/tracker_*.csv, UTF-8 BOM, punto y coma y fila TOTAL.
La ruta se imprime al salir. Hay instantáneas cada 15s y commits por evento. Al siguiente
arranque se recuperan ejecuciones incompletas desde SQLite; se deja vacía la hora de fin
que no se conoce. Un cierre forzado/apagón no garantiza exportación inmediata.

```powershell
.\.venv\Scripts\python.exe report_stats.py
.\.venv\Scripts\python.exe report_stats.py --history
.\.venv\Scripts\python.exe -m unittest discover -v
```

## Diagnóstico y ajuste temporal

Las sesiones, estadísticas y diagnósticos privados no se incluyen en el repositorio.
El máximo anterior de 0,6s entre observaciones podía reiniciar pistas con una
cadencia cercana a una inferencia por segundo. Ahora tolera hasta 2s entre
positivos consecutivos; una observación explícitamente negativa reinicia la racha.
No se han reducido los umbrales de forma/color ni los márgenes de negativos.
Se registran también pistas inestables y diagnósticos de cada inferencia para explicar
por qué no aportan evidencia. No se reescribieron eventos históricos.

La vía visual exige una única pista física estable, asociación espacial no ambigua,
estados cerrado y abierto repetidos, transición reciente y ausencia de cámara brusca.
No exige BUSCAR ni XP y no cuenta desapariciones. Se comparte la deduplicación con
el OCR; SQLite añade unicidad por sesión/cofre. Los eventos guardan origen ocr,
vision o combinada en event_matches. La puntuación es cumplimiento de reglas,
no una probabilidad calibrada. Los casos ambiguos no incrementan el total.
Las destrucciones siguen SIN IMPLEMENTAR como eventos automáticos.

## Validación pendiente

Las imágenes aisladas no sustituyen vídeos temporales etiquetados. No se incluye un
dataset ni una medición validada de precisión/recall temporal en el repositorio.
Las pruebas sintéticas verifican transiciones, duplicados y negativos, sin afirmar
precisión sobre Fortnite. Para medir falsos positivos/negativos hay que grabar una secuencia completa,
etiquetar exhaustivamente aperturas, destrucciones y negativos y evaluarla:

```powershell
.\.venv\Scripts\python.exe indicator_tools.py record --monitor 1 --seconds 120 --fps 15 --width 1920
.\.venv\Scripts\python.exe indicator_tools.py annotate --video RUTA_AL_VIDEO.avi
.\.venv\Scripts\python.exe evaluate.py --video RUTA_AL_VIDEO.avi --truth RUTA_A_ETIQUETAS.json --detector hybrid --infer-fps 5 --confirm-window 5 --output diagnostics\evaluacion_partida.json
```

El evaluador existente calcula TP/FP/FN, precisión y recall por clase con emparejamiento
uno a uno. Una clase sin ejemplos no demuestra recall. El reconocimiento físico por
referencias todavía necesita datos de diferentes cofres, perspectivas, iluminación y HUD.
No se ha entrenado un modelo nuevo.
