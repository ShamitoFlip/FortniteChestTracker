# -*- mode: python ; coding: utf-8 -*-
"""Contador por voz: distribución existente por carpeta, sin consola."""
from pathlib import Path
import sys

ROOT = Path(SPECPATH).resolve()
sys.path.insert(0, str(ROOT))
from packaging_config import make_analysis

a = make_analysis(Analysis, ROOT)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True,
          name="FortniteChestTracker", debug=False, bootloader_ignore_signals=False,
          icon=str(ROOT / "assets" / "voice_chest.png"),
          strip=False, upx=False, console=False, disable_windowed_traceback=False,
          argv_emulation=False, target_arch=None, codesign_identity=None,
          entitlements_file=None, contents_directory="_internal")
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="FortniteChestTracker")
