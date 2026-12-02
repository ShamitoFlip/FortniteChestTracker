# -*- mode: python ; coding: utf-8 -*-
"""Solo el contador de voz: carpeta portable de Windows x64, sin consola."""
from importlib.util import find_spec
from pathlib import Path
import struct
import sys

from PyInstaller.utils.hooks import collect_dynamic_libs

ROOT = Path(SPECPATH).resolve()
MODEL = ROOT / "voice_models" / "vosk-model-small-es-0.42"
if sys.platform != "win32" or struct.calcsize("P") != 8:
    raise RuntimeError("Construye con Python de Windows x64.")
for required in (ROOT / "voice_counter.py", ROOT / "app_paths.py",
                 ROOT / "assets" / "voice_chest.png", MODEL / "am" / "final.mdl",
                 MODEL / "conf" / "model.conf"):
    if not required.is_file():
        raise RuntimeError(f"Falta un recurso para distribuir: {required}")

sound_data = find_spec("_sounddevice_data")
sound_roots = list(sound_data.submodule_search_locations or ()) if sound_data else []
portaudio = next((Path(folder) / "portaudio-binaries" / "libportaudio64bit.dll"
                  for folder in sound_roots
                  if (Path(folder) / "portaudio-binaries" / "libportaudio64bit.dll").is_file()), None)
if portaudio is None:
    raise RuntimeError("Falta PortAudio x64 en el wheel de sounddevice.")

binaries = collect_dynamic_libs("vosk")
if not any(Path(source).name.lower() == "libvosk.dll" for source, _ in binaries):
    raise RuntimeError("Falta libvosk.dll en el wheel de Vosk.")
binaries.append((str(portaudio), "_sounddevice_data/portaudio-binaries"))

a = Analysis(
    [str(ROOT / "voice_counter.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=[(str(ROOT / "assets" / "voice_chest.png"), "assets"),
           (str(MODEL), "voice_models/vosk-model-small-es-0.42")],
    hiddenimports=["_cffi_backend", "_sounddevice_data", "PIL.ImageTk", "PIL.PngImagePlugin"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["torch", "torchvision", "torchaudio", "ultralytics", "cv2", "numpy",
              "scipy", "pandas", "matplotlib", "sklearn", "onnx", "onnxruntime",
              "tensorflow", "pytesseract", "easyocr", "av", "moviepy", "imageio",
              "PyQt5", "PyQt6", "PySide2", "PySide6", "IPython", "jupyter",
              "lxml", "PIL.ImageQt", "pytest"],
    noarchive=False,
    optimize=0,
)
# El hook general de sounddevice recoge todas las arquitecturas y ASIO.
# Este producto utiliza solo PortAudio normal de 64 bits.
a.binaries = [entry for entry in a.binaries
              if not Path(entry[0]).name.lower().startswith("libportaudio")
              or Path(entry[0]).name.lower() == "libportaudio64bit.dll"]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True,
          name="FortniteChestTracker", debug=False, bootloader_ignore_signals=False,
          icon=str(ROOT / "assets" / "voice_chest.png"),
          strip=False, upx=False, console=False, disable_windowed_traceback=False,
          argv_emulation=False, target_arch=None, codesign_identity=None,
          entitlements_file=None, contents_directory="_internal")
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="FortniteChestTracker")
