# Destrucción directa e indirecta: estado real

Se añadió análisis visual de candidatos al híbrido existente. **Todavía no confirma
ni contabiliza destrucciones automáticamente**: no existe validación independiente.
No hay un modelo nuevo entrenado. No se usa desaparición de halo ni botín como prueba.

## Preparar tus vídeos y datos locales

Aporta MP4 propios en `training_videos/ejemplos/` o en `C:\ruta\a\tus\videos`.
Los vídeos, etiquetas, plantillas de calibración e informes privados no se incluyen
en el repositorio. El comando de preparación copia los vídeos sin modificar los
originales a `dataset/destruction/`. El manifiesto `prepared.json` conserva hashes,
particiones, rutas, anotaciones y procedencia de las plantillas que prepares.

Revisa los tiempos y las relaciones de cada ejemplo. Cuando un cofre esté oculto,
`association_verified_visually=false` permite documentar que sus píxeles no prueban
la relación con la estructura. Una confirmación manual no debe usarse como señal
de inferencia. Incluye destrucción DIRECTA, CONTENEDOR y SOPORTE, aperturas normales
y negativos de cajas vacías, suelos sin cofre, movimiento de cámara y recogida de objetos.

## Implementación

`destruction_detector.py` reconoce referencias mediante textura y bordes a varias
escalas y reutiliza ORB/RANSAC. Un seguimiento KLT con comprobación geométrica,
fotométrica y límite de dos segundos ayuda a conservar identidades entre referencias.
Las identidades son de pantalla, no coordenadas del mundo. El reconocimiento de
estructuras es por referencias de ese contexto, no un detector general entrenado.

Se buscan anillos de punto débil por forma/color y por referencias reales.
Se excluyen las zonas del minimapa y del inventario. Un anillo persistente no cuenta
como varios golpes. Un cambio local de textura se registra como señal de cambio,
sin afirmarlo como destrucción semántica. Los cambios globales de color, cámara y
asociaciones ambiguas vetan la conclusión.

La máquina temporal exige un cofre cerrado previo, daño localizado repetido,
relación geométrica observada antes del daño, pérdida persistente y cambio local
asociado al mismo objetivo. Para CONTENEDOR exige contención; para SOPORTE exige
contacto con la base del cofre; para DIRECTA el daño debe coincidir con el cofre.
La mera proximidad, un halo o una caja que desaparece no bastan. Una apertura
asociada o un aviso de apertura contradictorio vetan la destrucción. Incluso si
las reglas reúnen todas las señales, el resultado sigue INDETERMINADO con
`evidence_complete=true, validated=false` hasta disponer de validación independiente.

El híbrido conserva OCR y confirmaciones visuales de apertura. Una contradicción
entre apertura y daño localizado queda indeterminada para revisión. La previsualización
muestra estructuras, identidades, señales de daño y candidatos. SQLite conserva los
diagnósticos en `hybrid_cases` y `visual_diagnostics`. `event_details` permite guardar
el subtipo de futuros eventos confirmados, sin cambiar eventos antiguos. El CSV
conserva sus columnas y el total sigue siendo abiertos + destruidos. Los candidatos
indeterminados no incrementan esos valores.

## Evaluar tus vídeos

El comando genera `diagnostics/destruction/evaluation.json` y un JSON por vídeo. Se procesan
fotogramas reales a 5 Hz mediante el mismo híbrido; no se usan tiempos de etiquetas
para simular detecciones. Se separan métricas de eventos confirmados y propuestas
sin validar. El diagnóstico incluye calibración y **no es validación independiente**.
La reproducción offline no reproduce el descarte de fotogramas de una sesión en vivo.

No se incluye un informe de precisión validada en el repositorio. Una evaluación
sin positivos emitidos tiene precisión indefinida, no precisión del 100%. Las
referencias locales y las etiquetas usadas para calibrarlas no sustituyen vídeos
independientes para comprobar aperturas y destrucciones.

Las pruebas unitarias cubren los tres subtipos, desapariciones, botín, ausencia de
cofre, estructura no relacionada, cámara, color, contradicciones, anillo persistente,
flujo óptico acotado, finalización y persistencia sin duplicados. Las secuencias
sintéticas prueban reglas, no precisión real. También se comprueban referencias
reales conocidas cuando están disponibles localmente y negativos vacíos.

## Ejecutar y revisar

Desde PowerShell de VS Code:

```powershell
cd D:\FortniteChestTracker
.\.venv\Scripts\python.exe main.py --detector hybrid --monitor 1 --preview --preview-monitor 2 --fps 30 --infer-fps 5 --confirm-window 5
```

Mantiene sesiones en cero, controles locales P/F para partidas, CSV periódico y al
cerrar, Q/ESC/X y Ctrl+C. El análisis de destrucción se activa con el híbrido,
pero sus propuestas **no cuentan**. La captura y las colas siguen separadas del OCR;
las referencias se limitan para acotar CPU. No se añaden dependencias.

Para preparar tus datos, crea un plan JSON con los nombres de tus archivos,
particiones, eventos y muestras. El plan de calibración no se incluye en el
repositorio. Este ejemplo mínimo importa un vídeo pendiente de revisión:

```json
{
  "videos": [
    {
      "file": "ejemplo-destruccion.mp4",
      "split": "calibration",
      "reviewed_exhaustive": false,
      "events": [],
      "samples": []
    }
  ]
}
```

Guárdalo, por ejemplo, en `calibration/destruction_plan.json`, copia el MP4 indicado
a tu carpeta de vídeos y ejecuta la preparación. La evaluación exige revisar antes
las etiquetas de todos los vídeos; no marques una revisión completa sin hacerla.

```powershell
.\.venv\Scripts\python.exe destruction_tools.py prepare --plan calibration\destruction_plan.json --source "C:\ruta\a\tus\videos"
.\.venv\Scripts\python.exe destruction_tools.py evaluate --infer-fps 5
.\.venv\Scripts\python.exe -m unittest discover -v
```

Para revisar el vídeo importado con sus etiquetas:

```powershell
$datos = Get-Content dataset\destruction\prepared.json -Raw | ConvertFrom-Json
$clip = $datos.videos | Where-Object file -eq 'ejemplo-destruccion.mp4'
.\.venv\Scripts\python.exe indicator_tools.py annotate --video $clip.video --output $clip.truth --templates calibration\destruction_templates
```

7/8/9 etiquetan DIRECTA/CONTENEDOR/SOPORTE; 1 apertura, 6 negativo, U deshacer,
espacio pausa, flechas desplazar y V marcar revisión completa. R permite dos regiones
para documentar la relación cofre–estructura usando el subtipo del último evento;
puedes volver a un fotograma previo después de etiquetar el evento. I/Z extraen
contenedor/soporte y G aprueba el recorte como referencia real, no como modelo validado.
Revisa el tiempo y la exhaustividad antes de usar estas etiquetas para entrenamiento.

`destruction_tools.py review --report "INFORME_DE_VIDEO.json" --track-id "ID" --label
INDETERMINADO --note "motivo"` guarda una revisión local. DESTRUIDO requiere además
`--subtype DIRECTA`, CONTENEDOR o SOPORTE. Las revisiones son datos de entrenamiento;
no reescriben contadores históricos ni inventan eventos confirmados.

## Datos que faltan

Se necesitan secuencias completas de varias sesiones independientes para cada subtipo,
con cofre previo, objetivo golpeado, rotura y resultado posterior. También hacen falta
cajas vacías, suelos sin cofre, alejamientos, giros de cámara, tormenta, oclusiones,
aperturas normales y recogida de botín. Debe separarse entrenamiento de evaluación por
sesión/cofre; fotogramas vecinos del mismo vídeo no son validación independiente.
Un conjunto inicial anotado no basta para entrenar y validar un clasificador fiable
ni para activar un contador de destrucciones.
