# -*- mode: python ; coding: utf-8 -*-
"""Contador completo de Windows x64 dentro de un solo ejecutable."""
from pathlib import Path
import os
import sys

ROOT = Path(SPECPATH).resolve()
sys.path.insert(0, str(ROOT))
from packaging_config import make_analysis

resources = os.environ.get("FCT_BUNDLE_RESOURCES")
if not resources:
    raise RuntimeError("Ejecuta build_singlefile.ps1 para preparar recursos y licencias antes de PyInstaller.")
a = make_analysis(Analysis, ROOT, bundle_resources=resources)
pyz = PYZ(a.pure)
# En onefile los binarios y datos van dentro de EXE; no hay etapa COLLECT.
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [],
          name="FortniteChestTracker", debug=False, bootloader_ignore_signals=False,
          icon=str(ROOT / "assets" / "voice_chest.png"),
          strip=False, upx=False, console=False, disable_windowed_traceback=False,
          argv_emulation=False, target_arch=None, codesign_identity=None,
          entitlements_file=None)
