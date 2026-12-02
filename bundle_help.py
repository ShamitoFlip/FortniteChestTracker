"""Ayuda y avisos incluidos: lectura local y visor hijo sin bloquear el contador."""
from dataclasses import dataclass
from pathlib import Path
import sys
import tkinter as tk

from app_paths import resource_root


@dataclass(frozen=True)
class Documentation:
    guide: str
    licenses: str
    available: bool


def _read_text(path):
    try:
        return path.read_text(encoding='utf-8-sig', errors='replace').strip()
    except OSError:
        return ''


def load_documentation(root=None):
    """Leer solo guía, avisos y licencias; los títulos usan nombres relativos."""
    root = resource_root() if root is None else Path(root)
    guide = _read_text(root / 'GUIA_USO.md')
    summary = _read_text(root / 'THIRD_PARTY_LICENSES.md')
    frozen = bool(getattr(sys, 'frozen', False))
    if not summary and not frozen:
        summary = _read_text(root / 'docs' / 'LICENCIAS.md')
    texts = []
    folder = root / 'LICENSES'
    if folder.is_dir():
        for path in sorted(folder.rglob('*')):
            if path.is_file():
                text = _read_text(path)
                if text:
                    texts.append(path.relative_to(folder).as_posix() + '\n\n' + text)
    licenses = '\n\n'.join(part for part in (summary, *texts) if part)
    return Documentation(guide, licenses, bool(guide and summary and (texts or not frozen)))


class BundleHelpWindow:
    """Ventana no modal: cerrar la ayuda conserva la aplicación principal."""
    BG = '#101923'
    FG = '#e6edf4'

    def __init__(self, parent, visible=True):
        self.window = tk.Toplevel(parent)
        self.window.withdraw()
        self.window.title('Ayuda y licencias')
        self.window.configure(background=self.BG)
        self.window.geometry('740x560')
        self.window.minsize(460, 320)
        self.window.transient(parent)
        self.window.attributes('-topmost', True)
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        self.window.bind('<Escape>', self.close)
        documentation = load_documentation()
        tabs = tk.Frame(self.window, background=self.BG)
        tabs.pack(fill='x', padx=12, pady=(12, 8))
        self.body = tk.Frame(self.window, background=self.BG)
        self.body.pack(fill='both', expand=True, padx=12)
        self.pages, self.buttons, self.texts = {}, {}, {}
        for label, content in (
                ('Ayuda', documentation.guide or 'La guía de uso no está disponible en esta copia.'),
                ('Licencias', documentation.licenses or 'Los avisos de licencia no están disponibles en esta copia.')):
            button = tk.Button(tabs, text=label, command=lambda name=label: self.select(name),
                background='#1a2937', foreground=self.FG, activebackground='#365b75',
                activeforeground='white', borderwidth=0, padx=14, pady=6,
                font=('Segoe UI', 10), cursor='hand2')
            button.pack(side='left', padx=(0, 4))
            page = tk.Frame(self.body, background=self.BG)
            scrollbar = tk.Scrollbar(page, orient='vertical')
            scrollbar.pack(side='right', fill='y')
            text = tk.Text(page, wrap='word', background=self.BG, foreground=self.FG,
                selectbackground='#365b75', selectforeground='white', relief='flat',
                font=('Segoe UI', 10), padx=10, pady=8, borderwidth=0,
                yscrollcommand=scrollbar.set)
            text.insert('1.0', content)
            text.configure(state='disabled')
            text.pack(fill='both', expand=True)
            scrollbar.configure(command=text.yview)
            self.pages[label], self.buttons[label], self.texts[label] = page, button, text
        tk.Button(self.window, text='Cerrar', command=self.close, background='#274055',
            foreground=self.FG, activebackground='#365b75', activeforeground='white',
            borderwidth=0, padx=18, pady=5, font=('Segoe UI', 10)).pack(anchor='e', padx=12, pady=10)
        self.select('Ayuda')
        if visible:
            self.window.deiconify()

    def select(self, name):
        for label, page in self.pages.items():
            page.pack_forget()
            self.buttons[label].configure(background='#274055' if label == name else '#1a2937')
        self.pages[name].pack(fill='both', expand=True)

    def close(self, event=None):
        self.window.destroy()
        return 'break'


def show_bundle_help(parent):
    current = getattr(parent, '_bundle_help', None)
    if current is not None and current.window.winfo_exists():
        current.window.deiconify()
        current.window.lift()
        return current
    parent._bundle_help = BundleHelpWindow(parent)
    return parent._bundle_help
