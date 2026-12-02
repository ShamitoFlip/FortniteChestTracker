"""Rutas del código fuente y del ejecutable, sin crear ni migrar archivos."""
import os
from pathlib import Path
import sys


APP_NAME = 'FortniteChestTracker'


def resource_root():
    """Recursos incluidos por PyInstaller, o la raíz del proyecto en fuente."""
    if getattr(sys, 'frozen', False):
        return Path(getattr(sys, '_MEIPASS', Path(sys.executable).resolve().parent)).resolve()
    return Path(__file__).resolve().parent


def user_data_root():
    """Datos editables del usuario; nunca se escriben dentro del paquete."""
    if getattr(sys, 'frozen', False):
        local = os.environ.get('LOCALAPPDATA')
        root = Path(local) if local else Path.home() / 'AppData' / 'Local'
        return root / APP_NAME
    return Path(__file__).resolve().parent
