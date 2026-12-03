"""Editor oscuro de partidas y períodos; apertura externa de Excel opcional."""
from datetime import date, datetime, time
import os
import unicodedata
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError

from voice_excel import HEADERS, ExcelMatchLog
from match_timer import format_duration


def _associated_executable(extension='.xlsx'):
    """Consultar una asociación; no registra aplicaciones ni abre el selector.

    API oficial:
    https://learn.microsoft.com/en-us/windows/win32/api/shlwapi/nf-shlwapi-assocquerystringw
    https://learn.microsoft.com/en-us/windows/win32/api/shlwapi/ne-shlwapi-assocstr
    Algunas asociaciones no tienen ejecutable: en ese caso se usa el visor propio.
    """
    if os.name != 'nt':
        return None
    try:
        import ctypes
        query = ctypes.WinDLL('shlwapi', use_last_error=True).AssocQueryStringW
        query.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p, ctypes.c_wchar_p,
                          ctypes.POINTER(ctypes.c_wchar), ctypes.POINTER(ctypes.c_uint32))
        query.restype = ctypes.c_int32
        size = ctypes.c_uint32()
        # ASSOCSTR_EXECUTABLE = 2. NULL solicita la longitud (S_FALSE).
        result = query(0, 2, extension, 'open', None, ctypes.byref(size))
        if result not in (0, 1) or not 1 < size.value <= 32768:
            return None
        buffer = ctypes.create_unicode_buffer(size.value)
        if query(0, 2, extension, 'open', buffer, ctypes.byref(size)) != 0:
            return None
        executable = Path(os.path.expandvars(buffer.value.strip().strip('"')))
        if executable.name.lower() in ('openwith.exe', 'rundll32.exe', 'rundll.exe', 'applicationframehost.exe'):
            return None
        return str(executable) if executable.is_file() else None
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def load_match_rows(path):
    """Copiar únicamente los valores de Partidas y liberar inmediatamente el XLSX."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError('Todavía no hay un Excel guardado. Guarda una partida primero.')
    try:
        import openpyxl
    except ImportError as exc:
        raise RuntimeError('Falta openpyxl para consultar las partidas guardadas.') from exc
    workbook = None
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        if 'Partidas' not in workbook.sheetnames:
            raise ValueError('El archivo no contiene la hoja Partidas esperada.')
        sheet = workbook['Partidas']
        header = next(sheet.iter_rows(min_row=1, max_row=1, max_col=4, values_only=True), ())
        if tuple(header) != HEADERS:
            raise ValueError('Las columnas esperadas son Partida, Cofres, Fecha y Hora.')
        rows = []
        for row in sheet.iter_rows(min_row=2, max_col=4, values_only=True):
            if all(value is None for value in row):
                continue
            label, count, day, clock = row
            day_text = day.strftime('%d/%m/%Y') if isinstance(day, (date, datetime)) else str(day or '')
            clock_text = clock.strftime('%H:%M:%S') if isinstance(clock, (time, datetime)) else str(clock or '')
            rows.append((str(label or ''), '' if count is None else str(count), day_text, clock_text))
        return rows
    except (BadZipFile, openpyxl.utils.exceptions.InvalidFileException, ParseError, SyntaxError) as exc:
        raise ValueError('El archivo Excel no se puede leer; se conserva sin cambios.') from exc
    finally:
        if workbook is not None:
            workbook.close()


def _dark_report_style(parent):
    """Tema propio basado en clam: los temas nativos pueden ignorar los fondos."""
    style = ttk.Style(parent)
    theme = 'voice-report-dark'
    if theme not in style.theme_names():
        style.theme_create(theme, parent='clam', settings={
            'Report.TFrame': {'configure': {'background': '#101923'}},
            'Report.TLabel': {'configure': {'background': '#101923', 'foreground': '#c8d3df', 'font': ('Segoe UI', 9)}},
            'Report.Title.TLabel': {'configure': {'background': '#101923', 'foreground': '#edf3fa', 'font': ('Segoe UI', 12, 'bold')}},
            'Report.TButton': {
                'configure': {'background': '#274055', 'foreground': '#edf4fb', 'bordercolor': '#36536c',
                              'lightcolor': '#274055', 'darkcolor': '#274055', 'padding': (14, 7), 'font': ('Segoe UI', 9)},
                'map': {'background': [('pressed', '#1d3143'), ('active', '#365b75')],
                        'foreground': [('disabled', '#8092a3')]}},
            'Report.Treeview': {
                'configure': {'background': '#15222f', 'fieldbackground': '#15222f', 'foreground': '#e0e8f1',
                              'bordercolor': '#263a4d', 'lightcolor': '#15222f', 'darkcolor': '#15222f',
                              'rowheight': 31, 'borderwidth': 0, 'font': ('Segoe UI', 10)},
                'map': {'background': [('selected', '#365b75')], 'foreground': [('selected', '#ffffff')]}},
            'Report.Treeview.Heading': {
                'configure': {'background': '#223446', 'foreground': '#e7eff7', 'bordercolor': '#223446',
                              'lightcolor': '#223446', 'darkcolor': '#223446', 'padding': (10, 9),
                              'font': ('Segoe UI', 9, 'bold'), 'relief': 'flat'},
                'map': {'background': [('active', '#304a61')], 'foreground': [('active', '#ffffff')]}},
            'Report.Vertical.TScrollbar': {
                'configure': {'background': '#3b5268', 'troughcolor': '#101923', 'arrowcolor': '#c8d3df',
                              'bordercolor': '#101923', 'lightcolor': '#3b5268', 'darkcolor': '#3b5268'},
                'map': {'background': [('active', '#53718c'), ('pressed', '#6789a7')]}},
        })
    style.theme_use(theme)
    return style


def _dark_title_bar(window):
    """Solicitar barra oscura para esta ventana; no cambia el tema de Windows.

    https://learn.microsoft.com/en-us/windows/apps/desktop/modernize/ui/apply-windows-themes
    """
    if os.name != 'nt':return False
    try:
        import ctypes
        window.update_idletasks()
        handle = int(window.wm_frame(), 0)
        enabled = ctypes.c_int(1)
        setter = ctypes.WinDLL('dwmapi').DwmSetWindowAttribute
        setter.argtypes = (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32)
        setter.restype = ctypes.c_long
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20, disponible según la versión de Windows.
        return setter(handle, 20, ctypes.byref(enabled), ctypes.sizeof(enabled)) == 0
    except (AttributeError, OSError, ValueError, tk.TclError):
        return False


def _day_text(value):
    return value.strftime('%d/%m/%Y') if isinstance(value, (date, datetime)) else str(value or '')


def _clock_text(value):
    return value.strftime('%H:%M:%S') if isinstance(value, (time, datetime)) else str(value or '')


class _ReportDialog:
    """Formulario oscuro voluntario; devuelve datos y nunca escribe en el registro."""
    def __init__(self, parent, title, initial='', entry=None, groups=()):
        self.window = tk.Toplevel(parent)
        self.window.title(title)
        self.window.configure(background='#101923')
        self.window.resizable(False, False)
        self.window.transient(parent)
        self.result = None
        self.record = entry
        self.error = tk.StringVar(self.window)
        panel = ttk.Frame(self.window, padding=16, style='Report.TFrame')
        panel.pack(fill='both', expand=True)
        ttk.Label(panel, text=title, style='Report.Title.TLabel').pack(anchor='w')
        if entry is None:
            ttk.Label(panel, text='Nombre del período, por ejemplo Día 1 o Búsqueda 1 (máximo 80 caracteres).',
                      style='Report.TLabel', wraplength=380).pack(anchor='w', pady=10)
            self.name_var = tk.StringVar(self.window, initial)
            self.field = ttk.Entry(panel, textvariable=self.name_var, width=38, style='Report.TEntry')
            self.field.pack(fill='x')
        else:
            ttk.Label(panel, text=f'Partida {entry.number} · {_day_text(entry.day)} · {_clock_text(entry.clock)}',
                      style='Report.TLabel').pack(anchor='w', pady=10)
            ttk.Label(panel, text='Cofres (entero mayor o igual que cero)', style='Report.TLabel').pack(anchor='w')
            self.count_var = tk.StringVar(self.window, str(entry.count))
            self.field = ttk.Entry(panel, textvariable=self.count_var, width=28, style='Report.TEntry')
            self.field.pack(fill='x', pady=(4, 10))
            ttk.Label(panel, text='Período', style='Report.TLabel').pack(anchor='w')
            self.group_var = tk.StringVar(self.window, entry.group)
            ttk.Combobox(panel, textvariable=self.group_var, values=tuple(groups), state='readonly',
                         width=32, style='Report.TCombobox').pack(fill='x', pady=4)
        ttk.Label(panel, textvariable=self.error, style='Report.TLabel', wraplength=380).pack(fill='x', pady=8)
        buttons = ttk.Frame(panel, style='Report.TFrame')
        buttons.pack(fill='x')
        ttk.Button(buttons, text='Cancelar', command=self.window.destroy, style='Report.TButton').pack(side='right')
        ttk.Button(buttons, text='Aceptar', command=self.submit, style='Report.TButton').pack(side='right', padx=6)
        self.window.bind('<Escape>', lambda event: self.window.destroy())
        self.window.bind('<Return>', lambda event: self.submit())

    def submit(self):
        if self.record is None:
            name = unicodedata.normalize('NFC', self.name_var.get().strip())
            if not name or len(name) > 80 or name.startswith(('=', '+', '-', '@')) or any(ord(char) < 32 for char in name):
                self.error.set('Usa un nombre de 1 a 80 caracteres, sin fórmulas ni saltos de línea.')
                return
            self.result = name
        else:
            text = self.count_var.get().strip()
            try:
                if not text or not text.isascii() or not text.isdecimal():
                    raise ValueError
                count = int(text)
            except ValueError:
                self.error.set('La cantidad debe ser un entero mayor o igual que cero.')
                return
            if not self.group_var.get():
                self.error.set('Selecciona un período existente.')
                return
            self.result = count, self.group_var.get()
        self.window.destroy()

    def show(self):
        self.field.focus_set()
        self.window.grab_set()
        self.window.wait_window()
        return self.result


class ReportOpener:
    """Editor no modal: el filtro visual es independiente del grupo de guardado."""
    COLUMNS = HEADERS + ('Período', 'Duración')

    def __init__(self, parent, path, on_changed=None, *, log=None):
        self.parent = parent
        self.path = Path(path).expanduser().resolve()
        if self.path.suffix.lower() != '.xlsx':
            raise ValueError('El registro de partidas debe ser un archivo .xlsx.')
        if log is not None and Path(log.path).expanduser().resolve() != self.path:
            raise ValueError('El registro compartido debe apuntar al mismo archivo Excel.')
        self.log = ExcelMatchLog(self.path) if log is None else log
        self.on_changed = on_changed
        self.window = self.tree = self.groups_tree = self.status = None
        self.snapshot = None
        self._rendered_snapshot = None
        self.selected_group = None
        self._group_ids = {}
        self.totals_var = self.active_var = None

    def _exists(self):
        try:
            return self.window is not None and bool(self.window.winfo_exists())
        except tk.TclError:
            return False

    def open(self):
        # snapshot() ausente es vacío y no crea un XLSX: permite preparar períodos.
        snapshot = self.log.snapshot()
        if self._exists():
            self._populate(snapshot)
            self._notify(snapshot)
            if self.window.state() in ('iconic', 'withdrawn'):
                self.window.deiconify()
            self.window.lift()
            return 'Editor de partidas actualizado.'
        self._create(snapshot)
        self._notify(snapshot)
        return 'Partidas abiertas en el editor integrado.'

    def open_external(self):
        """Apertura externa explícita; nunca se utiliza al abrir el editor normal."""
        if not self.path.is_file():
            raise FileNotFoundError('Todavía no hay un Excel guardado. Guarda una partida primero.')
        executable = _associated_executable(self.path.suffix)
        startfile = getattr(os, 'startfile', None)
        if executable and callable(startfile):
            try:
                startfile(str(self.path))
                return 'Apertura solicitada en la aplicación asociada.'
            except OSError:
                pass
        return self.open()

    def _create(self, snapshot):
        if self.parent is None:
            raise RuntimeError('No hay una ventana del contador para mostrar el editor.')
        # Una ventana nueva necesita sus propias filas, incluso si Tk destruyó
        # la anterior sin pasar por close().
        self._rendered_snapshot = None
        self.window = tk.Toplevel(self.parent)
        window = self.window
        self.style = _dark_report_style(window)
        self.style.configure('Report.TEntry', fieldbackground='#15222f', foreground='#edf4fb',
                             insertcolor='#ffffff', bordercolor='#36536c', padding=6)
        self.style.configure('Report.TCombobox', fieldbackground='#15222f', background='#274055',
                             foreground='#edf4fb', arrowcolor='#c8d3df', padding=5)
        self.style.map('Report.TCombobox', fieldbackground=[('readonly', '#15222f')],
                       foreground=[('readonly', '#edf4fb')])
        window.configure(background='#101923')
        window.option_add('*TCombobox*Listbox.background', '#15222f')
        window.option_add('*TCombobox*Listbox.foreground', '#edf4fb')
        window.title('Cofres por partida — Editor de registro')
        window.geometry('1080x650')
        window.minsize(860, 500)
        window.resizable(True, True)
        window.columnconfigure(0, weight=1)
        window.rowconfigure(1, weight=1)
        header = ttk.Frame(window, padding=(12, 10), style='Report.TFrame')
        header.grid(row=0, column=0, sticky='ew')
        ttk.Label(header, text='Partidas y períodos', style='Report.Title.TLabel').pack(anchor='w')
        self.active_var = tk.StringVar(window)
        ttk.Label(header, textvariable=self.active_var, style='Report.TLabel', wraplength=1000).pack(anchor='w', pady=(5, 0))
        body = ttk.Frame(window, padding=(12, 0), style='Report.TFrame')
        body.grid(row=1, column=0, sticky='nsew')
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        sidebar = ttk.Frame(body, style='Report.TFrame', padding=(0, 0, 12, 0))
        sidebar.grid(row=0, column=0, sticky='nsew')
        sidebar.columnconfigure(0, weight=1)
        sidebar.rowconfigure(1, weight=1)
        ttk.Label(sidebar, text='Períodos · filtro visual', style='Report.TLabel').grid(row=0, column=0, sticky='w', pady=(0, 6))
        self.groups_tree = ttk.Treeview(sidebar, columns=('delete',), show='tree', selectmode='browse', height=7, style='Report.Treeview')
        self.groups_tree.column('#0', width=173, minwidth=120, stretch=True)
        self.groups_tree.column('delete', width=32, minwidth=32, stretch=False, anchor='center')
        self.groups_tree.grid(row=1, column=0, sticky='nsew')
        actions = ttk.Frame(sidebar, style='Report.TFrame')
        actions.grid(row=2, column=0, sticky='ew', pady=(8, 0))
        for row, (text, command) in enumerate((('Nuevo período…', self.create_group), ('Renombrar…', self.rename_group),
                                             ('Usar para guardar', self.use_selected_group), ('Día actual (automático)', self.use_day_group))):
            ttk.Button(actions, text=text, command=command, style='Report.TButton').grid(row=row, column=0, sticky='ew', pady=2)
        panel = ttk.Frame(body, style='Report.TFrame')
        panel.grid(row=0, column=1, sticky='nsew')
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(panel, columns=self.COLUMNS, show='headings', selectmode='browse', style='Report.Treeview')
        for title, width in zip(self.COLUMNS, (110, 65, 105, 85, 175, 100)):
            self.tree.heading(title, text=title)
            self.tree.column(title, width=width, anchor='center', minwidth=65)
        self.tree.grid(row=0, column=0, sticky='nsew')
        scroll = ttk.Scrollbar(panel, orient='vertical', command=self.tree.yview, style='Report.Vertical.TScrollbar')
        scroll.grid(row=0, column=1, sticky='ns')
        self.tree.configure(yscrollcommand=scroll.set)
        self.totals_var = tk.StringVar(window)
        ttk.Label(window, textvariable=self.totals_var, padding=(12, 10), style='Report.Title.TLabel').grid(row=2, column=0, sticky='w')
        footer = ttk.Frame(window, padding=(8, 0, 8, 8), style='Report.TFrame')
        footer.grid(row=3, column=0, sticky='ew')
        for text, command in (('Editar…', self.edit_selected), ('Eliminar…', self.delete_selected),
                              ('Actualizar', self._refresh_clicked), ('Exportar período…', self.export_selected_group),
                              ('Exportar todo…', self.export_all), ('Abrir en Excel', self._open_external_clicked), ('Cerrar', self.close)):
            ttk.Button(footer, text=text, command=command, style='Report.TButton').pack(side='left', padx=3)
        self.status = tk.StringVar(window)
        ttk.Label(window, textvariable=self.status, padding=(12, 0, 12, 10), wraplength=1040,
                  style='Report.TLabel').grid(row=4, column=0, sticky='w')
        self.groups_tree.bind('<<TreeviewSelect>>', self._group_selected)
        self.groups_tree.bind('<ButtonRelease-1>', self._group_clicked)
        self.tree.bind('<Double-Button-1>', lambda event: self.edit_selected())
        window.bind('<Delete>', self._delete_key)
        window.bind('<Control-r>', lambda event: self._refresh_clicked())
        window.protocol('WM_DELETE_WINDOW', self.close)
        window.bind('<Escape>', self._escape)
        self._populate(snapshot)
        self.dark_title_bar = _dark_title_bar(window)

    def _populate(self, snapshot):
        # Una lectura validada idéntica conserva filas, selección y posición.
        if snapshot is self._rendered_snapshot:
            self.status.set(f'{self.path.name} · Fecha y hora de guardado. Duración: — si no se registró el tiempo.')
            return
        self.snapshot = snapshot
        if self.selected_group not in snapshot.groups:
            self.selected_group = None
        self.groups_tree.delete(*self.groups_tree.get_children())
        self._group_ids = {'all': None}
        self.groups_tree.insert('', 'end', iid='all', text='Todas · resumen')
        selected = 'all'
        for number, group in enumerate(snapshot.groups):
            identifier = f'group-{number}'
            self._group_ids[identifier] = group
            self.groups_tree.insert('', 'end', iid=identifier,
                text=group + (' · activo' if group == snapshot.active_group else ''), values=('🗑',))
            if group == self.selected_group:
                selected = identifier
        self.groups_tree.selection_set(selected)
        self.active_var.set(f'Para próximos guardados: {snapshot.active_group or "día actual (automático)"}. Elegir un filtro no cambia este destino.')
        self._populate_matches()
        self.status.set(f'{self.path.name} · Fecha y hora de guardado. Duración: — si no se registró el tiempo.')
        self._rendered_snapshot = snapshot

    def _populate_matches(self):
        if self.snapshot is None or not self._exists():
            return
        selection = self.tree.selection()
        rows = [entry for entry in self.snapshot.matches if self.selected_group is None or entry.group == self.selected_group]
        self.tree.delete(*self.tree.get_children())
        for entry in rows:
            self.tree.insert('', 'end', iid=str(entry.number), values=(f'Partida {entry.number}', str(entry.count),
                _day_text(entry.day), _clock_text(entry.clock), entry.group,
                '—' if entry.elapsed_seconds is None else format_duration(entry.elapsed_seconds)))
        if selection and self.tree.exists(selection[0]):
            self.tree.selection_set(selection[0])
        self.totals_var.set(f'{self.selected_group or "Todas"}: {len(rows)} partidas · {sum(entry.count for entry in rows)} cofres')

    def _notify(self, snapshot):
        if self.on_changed is not None:
            try:
                self.on_changed(snapshot)
            except Exception:
                if self.status is not None:
                    self.status.set('Registro actualizado. No se pudo sincronizar el contador; pulsa Actualizar.')

    def refresh(self):
        snapshot = self.log.snapshot()
        if self._exists():
            self._populate(snapshot)
        self._notify(snapshot)
        return f'{len(snapshot.matches)} partidas guardadas.'

    def _refresh_clicked(self):
        try:
            return self.refresh()
        except (OSError, ValueError, RuntimeError) as exc:
            if self.status is not None:
                self.status.set(str(exc))
            return False

    def _group_selected(self, event=None):
        selected = self.groups_tree.selection()
        if selected:
            self.selected_group = self._group_ids.get(selected[0])
            self._populate_matches()

    def _group_clicked(self, event):
        # La papelera solo pertenece a la fila pulsada; «Todas» no borra nada.
        identifier = self.groups_tree.identify_row(event.y)
        if self.groups_tree.identify_column(event.x) == '#1':
            group = self._group_ids.get(identifier)
            if group is not None:
                self.delete_group(group)
            return 'break'

    def _delete_key(self, event=None):
        if self.window.focus_get() is self.groups_tree:
            self.delete_group()
        else:
            self.delete_selected()
        return 'break'

    def select_group(self, group):
        if self.snapshot is None or group is not None and group not in self.snapshot.groups:
            self.status.set('Ese período ya no está disponible. Pulsa Actualizar.')
            return False
        self.selected_group = group
        for identifier, value in self._group_ids.items():
            if value == group:
                self.groups_tree.selection_set(identifier)
                break
        self._populate_matches()
        return True

    def _selected_entry(self):
        selection = self.tree.selection()
        if not selection or self.snapshot is None:
            self.status.set('Selecciona una partida de la tabla.')
            return None
        return next((entry for entry in self.snapshot.matches if str(entry.number) == selection[0]), None)

    def _mutate(self, operation, message, after=None, expected_revision=None):
        if self.snapshot is None:
            self.status.set('Actualiza el registro antes de editar.')
            return False
        try:
            result = operation(self.snapshot.revision if expected_revision is None else expected_revision)
            if after is not None:
                after()
            snapshot = result if hasattr(result, 'matches') else self.log.snapshot()
            self._populate(snapshot)
            self._notify(snapshot)
        except (OSError, ValueError, RuntimeError) as exc:
            error = str(exc)
            self._refresh_clicked()
            self.status.set(error + ' Revisa el registro actualizado antes de reintentar.')
            return False
        self.status.set(message)
        return True

    def _ask_group_name(self, title, initial=''):
        return _ReportDialog(self.window, title, initial=initial).show()

    def create_group(self):
        revision = self.snapshot.revision
        name = self._ask_group_name('Nuevo período', 'Búsqueda 1')
        if name is None:
            return False
        name = name.strip()
        return self._mutate(lambda revision: self.log.create_group(name, activate=True, expected_revision=revision),
            f'Período {name} creado y seleccionado para próximos guardados.', after=lambda: setattr(self, 'selected_group', name),
            expected_revision=revision)

    def rename_group(self):
        old = self.selected_group
        if old is None:
            self.status.set('Elige un período concreto; Todas es solo un filtro.')
            return False
        revision = self.snapshot.revision
        new = self._ask_group_name('Renombrar período', old)
        if new is None:
            return False
        new = new.strip()
        return self._mutate(lambda revision: self.log.rename_group(old, new, expected_revision=revision),
            f'Período renombrado a {new}.', after=lambda: setattr(self, 'selected_group', new), expected_revision=revision)

    def use_selected_group(self):
        group = self.selected_group
        if group is None:
            self.status.set('Elige un período concreto. Para volver al calendario usa Día actual.')
            return False
        return self._mutate(lambda revision: self.log.set_active_group(group, expected_revision=revision), f'Próximas partidas: {group}.')

    def use_day_group(self):
        return self._mutate(lambda revision: self.log.set_active_group(None, expected_revision=revision), 'Próximas partidas: día actual (automático).')

    def delete_group(self, group=None):
        group = self.selected_group if group is None else group
        if self.snapshot is None or group is None or group not in self.snapshot.groups:
            self.status.set('Elige un día o período concreto; Todas es solo un resumen.')
            return False
        # Conservar la revisión anterior a la confirmación: guardar por voz puede
        # actualizar el libro mientras este diálogo espera la respuesta.
        revision = self.snapshot.revision
        entries = [entry for entry in self.snapshot.matches if entry.group == group]
        total = sum(entry.count for entry in entries)
        description = (f'Eliminar «{group}» y todas sus partidas:\n'
                       f'{len(entries)} partidas · {total} cofres guardados.\n\n'
                       'El contador de la partida en curso no cambia. Los demás períodos se conservan.\n'
                       'Se creará una copia del Excel en reportes/respaldo antes de borrar.\n'
                       'Si era el destino de guardado, se volverá al día actual; ese día puede reaparecer vacío.\n\n'
                       '¿Eliminar este día o período y sus partidas?')
        if not messagebox.askyesno('Eliminar día o período', description, parent=self.window,
                                  icon='warning', default='no'):
            return False
        return self._mutate(lambda revision: self.log.delete_group(group, expected_revision=revision),
                            f'Período {group} eliminado. Copia anterior en reportes/respaldo.',
                            after=lambda: setattr(self, 'selected_group', None), expected_revision=revision)

    def _ask_edit(self, entry):
        return _ReportDialog(self.window, 'Editar partida', entry=entry, groups=self.snapshot.groups).show()

    def edit_selected(self):
        entry = self._selected_entry()
        if entry is None:
            return False
        # Un guardado por voz puede refrescar la ventana mientras el diálogo espera.
        # La edición debe compararse con la revisión que el usuario vio al abrirlo.
        revision = self.snapshot.revision
        values = self._ask_edit(entry)
        if values is None:
            return False
        count, group = values
        return self._mutate(lambda revision: self.log.update_match(entry.number, count, group=group, expected_revision=revision),
                            f'Partida {entry.number} actualizada.', expected_revision=revision)

    def delete_selected(self):
        entry = self._selected_entry()
        if entry is None:
            return False
        revision = self.snapshot.revision
        description = (f'Eliminar Partida {entry.number}: {entry.count} cofres.\n'
                       f'Guardada el {_day_text(entry.day)} a las {_clock_text(entry.clock)}.\nPeríodo: {entry.group}.\n\n'
                       'Se quitará esta fila del registro. Las otras partidas conservarán sus identificadores.\n¿Eliminar esta partida?')
        if not messagebox.askyesno('Eliminar partida', description, parent=self.window):
            return False
        return self._mutate(lambda revision: self.log.delete_match(entry.number, expected_revision=revision),
                            f'Partida {entry.number} eliminada del registro.', expected_revision=revision)

    def export_selected_group(self):
        if self.selected_group is None:
            self.status.set('Selecciona un período en el panel lateral para exportarlo.')
            return None
        return self._export(self.selected_group)

    def export_all(self):
        return self._export(None)

    def _export(self, group):
        destination = filedialog.asksaveasfilename(parent=self.window,
            title='Exportar todo el registro' if group is None else 'Exportar período',
            defaultextension='.xlsx', filetypes=[('Libro Excel', '*.xlsx')],
            initialfile='cofres_todo.xlsx' if group is None else 'cofres_periodo.xlsx', confirmoverwrite=False)
        if not destination:
            return None
        destination = Path(destination).expanduser().resolve()
        if destination == self.path:
            self.status.set('Elige otro archivo: la exportación no sobrescribe el registro principal.')
            return None
        overwrite = False
        if destination.exists():
            overwrite = messagebox.askyesno('Reemplazar exportación', f'Ya existe {destination.name}.\n¿Reemplazar ese archivo por esta exportación?', parent=self.window)
            if not overwrite:
                return None
        try:
            result = self.log.export(destination, group=group, overwrite=overwrite)
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.set(str(exc))
            return None
        self.status.set('Exportación creada: ' + Path(result).name)
        return Path(result)

    def _open_external_clicked(self):
        try:
            self.status.set(self.open_external())
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.set(str(exc))

    def _escape(self, event=None):
        self.close()
        return 'break'

    def close(self):
        window = self.window
        self.window = self.tree = self.groups_tree = self.status = None
        self._rendered_snapshot = None
        self.totals_var = self.active_var = None
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:
                pass


UIReportOpener = ReportOpener
