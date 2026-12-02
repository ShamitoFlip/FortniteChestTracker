"""Análisis compartido de las distribuciones por carpeta y de un solo archivo."""
from importlib.util import find_spec
from pathlib import Path
import struct
import sys

from PyInstaller.utils.hooks import collect_dynamic_libs


RESOURCE_FILES = frozenset({
    "GUIA_USO.md", "LICENCIAS.md", "THIRD_PARTY_LICENSES.md",
    "DEPENDENCIES.json", "BUILD_INFO.json", "RESOURCE_MANIFEST.json",
})
EXCLUDES = [
    "torch", "torchvision", "torchaudio", "ultralytics", "cv2", "numpy",
    "scipy", "pandas", "matplotlib", "sklearn", "onnx", "onnxruntime",
    "tensorflow", "pytesseract", "easyocr", "av", "moviepy", "imageio",
    "PyQt5", "PyQt6", "PySide2", "PySide6", "IPython", "jupyter",
    "lxml", "PIL.ImageQt", "pytest",
]


def validate_bundle_resources(folder):
    """La variable de build no autoriza a empaquetar una carpeta arbitraria."""
    folder = Path(folder).resolve()
    if not folder.is_dir():
        raise RuntimeError("FCT_BUNDLE_RESOURCES debe apuntar a los recursos pregenerados del build.")
    for name in RESOURCE_FILES:
        if not (folder / name).is_file():
            raise RuntimeError(f"Falta un recurso de distribución: {name}")
    license_folder = folder / "LICENSES"
    if not license_folder.is_dir() or not any(path.is_file() for path in license_folder.rglob("*")):
        raise RuntimeError("Faltan los textos completos de licencias de terceros.")
    for path in folder.rglob("*"):
        relative = path.relative_to(folder)
        if path.is_symlink() or (relative.parts[0] != "LICENSES" and relative.as_posix() not in RESOURCE_FILES):
            raise RuntimeError(f"Recurso no autorizado en el paquete: {relative}")
    return folder


def make_analysis(analysis_class, root, bundle_resources=None):
    root = Path(root).resolve()
    model = root / "voice_models" / "vosk-model-small-es-0.42"
    if sys.platform != "win32" or struct.calcsize("P") != 8:
        raise RuntimeError("Construye con Python de Windows x64.")
    for required in (root / "voice_counter.py", root / "app_paths.py",
                     root / "assets" / "voice_chest.png", model / "am" / "final.mdl",
                     model / "conf" / "model.conf"):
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
    datas = [(str(root / "assets" / "voice_chest.png"), "assets"),
             (str(model), "voice_models/vosk-model-small-es-0.42")]
    if bundle_resources is not None:
        datas.append((str(validate_bundle_resources(bundle_resources)), "."))
    analysis = analysis_class(
        [str(root / "voice_counter.py")], pathex=[str(root)], binaries=binaries,
        datas=datas,
        hiddenimports=["_cffi_backend", "_sounddevice_data", "PIL.ImageTk", "PIL.PngImagePlugin"],
        hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=list(EXCLUDES),
        noarchive=False, optimize=0,
    )
    # El hook general añade arquitecturas y variantes ASIO que el contador no usa.
    analysis.binaries = [entry for entry in analysis.binaries
                         if not Path(entry[0]).name.lower().startswith("libportaudio")
                         or Path(entry[0]).name.lower() == "libportaudio64bit.dll"]
    return analysis
