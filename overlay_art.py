"""Arte opcional para el contador: original intacto, sin audio ni dependencias pesadas."""
from fractions import Fraction
import math
from pathlib import Path
import tkinter as tk

from app_paths import resource_root


DEFAULT_CHEST_ASSET = resource_root() / 'assets' / 'voice_chest.png'
_FRAME_BOXES = ((64, 56), (68, 58), (72, 60))


def _pillow_frames(window, path, Image, ImageTk):
    with Image.open(path) as opened:
        image = opened.convert('RGBA')
    bounds = image.getchannel('A').getbbox()
    if bounds is None:
        return ()
    image = image.crop(bounds)
    frames = []
    resampling = getattr(Image, 'Resampling', Image).LANCZOS
    for width, height in _FRAME_BOXES:
        scale = min(width / image.width, height / image.height)
        size = (max(1, min(width, round(image.width * scale))),
                max(1, min(height, round(image.height * scale))))
        resized = image.resize(size, resample=resampling)
        canvas = Image.new('RGBA', (width, height), (0, 0, 0, 0))
        # Conservar alfa parcial; una máscara en paste multiplicaría innecesariamente el alfa.
        canvas.alpha_composite(resized, ((width - size[0]) // 2, (height - size[1]) // 2))
        frames.append(ImageTk.PhotoImage(canvas, master=window))
    return tuple(frames)


def _alpha_bounds(image):
    left, top = image.width(), image.height()
    right, bottom = -1, -1
    for y in range(image.height()):
        for x in range(image.width()):
            if not image.transparency_get(x, y):
                left, top = min(left, x), min(top, y)
                right, bottom = max(right, x), max(bottom, y)
    return None if right < 0 else (left, top, right + 1, bottom + 1)


def _tk_frames(window, path):
    source = tk.PhotoImage(master=window, file=str(path))
    # Fallback sin Pillow: acotar el trabajo antes de examinar transparencia en Tcl.
    reduction = max(1, math.ceil(max(source.width(), source.height()) / 192))
    sampled = source.subsample(reduction, reduction) if reduction > 1 else source
    bounds = _alpha_bounds(sampled)
    if bounds is None:
        return ()
    left, top, right, bottom = bounds
    cropped = tk.PhotoImage(master=window, width=right - left, height=bottom - top)
    cropped.tk.call(str(cropped), 'copy', str(sampled), '-from', left, top, right, bottom,
                    '-to', 0, 0, '-compositingrule', 'set')
    frames = []
    for width, height in _FRAME_BOXES:
        scale = min(width / cropped.width(), height / cropped.height())
        # Aproximación racional que cabe en la caja, manteniendo la misma escala en ambos ejes.
        factor = Fraction(max(1, math.floor(scale * 32)), 32)
        scaled = cropped.zoom(factor.numerator, factor.numerator).subsample(
            factor.denominator, factor.denominator)
        canvas = tk.PhotoImage(master=window, width=width, height=height)
        canvas.tk.call(str(canvas), 'copy', str(scaled), '-to',
                       (width - scaled.width()) // 2, (height - scaled.height()) // 2,
                       '-compositingrule', 'set')
        frames.append(canvas)
    return tuple(frames)


def load_chest_frames(window, path=DEFAULT_CHEST_ASSET):
    """Hasta tres cuadros transparentes, o ninguno si el arte no está disponible.

    El recorte del padding y el escalado solo ocurren en memoria. La imagen en disco
    nunca se guarda ni modifica. Pillow es opcional y se importa solo al cargar.
    """
    try:
        if window is None or path is None:
            return ()
        path = Path(path)
        if not path.is_file() or not window.winfo_exists():
            return ()
        try:
            from PIL import Image, ImageTk
        except ImportError:
            return _tk_frames(window, path)
        return _pillow_frames(window, path, Image, ImageTk)
    except Exception:
        # El arte es opcional: un PNG ilegible o una ventana cerrada no detiene el contador.
        return ()
