"""Configuración voluntaria de los atajos del contador; sin hooks propios."""
from dataclasses import replace
from time import monotonic
import tkinter as tk
from tkinter import ttk

from voice_report_view import _dark_report_style, _dark_title_bar
from voice_shortcuts import ACTIONS, ACTION_LABELS, binding_label


class ShortcutDialog:
    """Conserva los cambios en memoria hasta Guardar o Desactivar."""

    POLL_MS = 20
    CAPTURE_SECONDS = 15

    def __init__(self, parent, controller):
        self.parent = parent
        self.controller = controller
        self.action = getattr(controller, 'action', 'add')
        self.proposed = controller.binding
        self.result = None
        self.window = None
        self._closed = False
        self._suspended = False
        self._capture_active = False
        self._capture_after = None
        self._capture_started = None
        self._previous_grab = None
        controller.suspend(True)
        self._suspended = True
        try:
            self._create()
        except Exception:
            self.close()
            raise

    def _create(self):
        self.window = window = tk.Toplevel(self.parent)
        action_label = ACTION_LABELS.get(self.action, ACTION_LABELS['add'])
        window.title('Atajos — ' + action_label)
        window.configure(background='#101923')
        window.resizable(False, False)
        window.transient(self.parent)
        self.style = _dark_report_style(window)
        self.style.configure('Shortcut.TSpinbox', fieldbackground='#15222f', foreground='#edf4fb',
                             background='#274055', arrowcolor='#c8d3df', insertcolor='#ffffff',
                             bordercolor='#36536c', padding=6)
        self.style.map('Shortcut.TSpinbox', fieldbackground=[('disabled', '#15222f')],
                       foreground=[('disabled', '#8092a3')])
        self.style.configure('Shortcut.TCheckbutton', background='#101923', foreground='#c8d3df',
                             font=('Segoe UI', 9), padding=(0, 4))
        self.style.map('Shortcut.TCheckbutton', background=[('active', '#101923')],
                       foreground=[('disabled', '#8092a3')])
        self.style.configure('Shortcut.Binding.TLabel', background='#15222f', foreground='#edf4fb',
                             font=('Segoe UI', 11, 'bold'), padding=10)
        self.style.configure('Shortcut.Error.TLabel', background='#101923', foreground='#ffb4ad',
                             font=('Segoe UI', 9))
        self.binding_var = tk.StringVar(window, self._label())
        self.amount_var = tk.StringVar(window, str(self.proposed.amount if self.proposed and self.action == 'add' else 1))
        self.enabled_var = tk.BooleanVar(window, self.proposed.enabled if self.proposed else True)
        self.status_var = tk.StringVar(window)
        self.error_var = tk.StringVar(window)
        self.summary_var = tk.StringVar(window)
        panel = ttk.Frame(window, padding=20, style='Report.TFrame')
        panel.pack(fill='both', expand=True)
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text='Atajo: ' + action_label, style='Report.Title.TLabel').grid(
            row=0, column=0, sticky='w')
        ttk.Label(panel, text='El atajo funciona sin bloquear los controles del juego. '
                  'Elige uno que no uses para otra acción.', style='Report.TLabel', wraplength=440).grid(
            row=1, column=0, sticky='ew', pady=(8, 14))
        ttk.Label(panel, textvariable=self.binding_var, style='Shortcut.Binding.TLabel',
                  wraplength=420).grid(row=2, column=0, sticky='ew')
        self.capture_button = ttk.Button(panel, text='Capturar tecla o botón del mouse',
                                         command=self.start_capture, style='Report.TButton')
        self.capture_button.grid(row=3, column=0, sticky='ew', pady=(8, 6))
        ttk.Label(panel, text='Puedes añadir Ctrl, Alt o Shift. Mouse: izquierdo, derecho, '
                  'central, X1 o X2.', style='Report.TLabel', wraplength=440).grid(
            row=4, column=0, sticky='ew')
        ttk.Label(panel, textvariable=self.status_var, style='Report.TLabel', wraplength=440).grid(
            row=5, column=0, sticky='ew', pady=(6, 10))
        amount_row = ttk.Frame(panel, style='Report.TFrame')
        if self.action == 'add':
            amount_row.grid(row=6, column=0, sticky='ew')
        ttk.Label(amount_row, text='Cofres por pulsación', style='Report.TLabel').pack(side='left')
        self.amount_field = ttk.Spinbox(amount_row, from_=1, to=10000, increment=1, width=8,
                                        textvariable=self.amount_var, style='Shortcut.TSpinbox')
        self.amount_field.pack(side='left', padx=(12, 0))
        self.enabled_check = ttk.Checkbutton(panel, text='Atajo activado', variable=self.enabled_var,
                                             style='Shortcut.TCheckbutton')
        self.enabled_check.grid(row=7, column=0, sticky='w', pady=(8, 0))
        ttk.Label(panel, textvariable=self.summary_var, style='Report.TLabel', wraplength=440).grid(
            row=8, column=0, sticky='ew', pady=(2, 0))
        ttk.Label(panel, textvariable=self.error_var, style='Shortcut.Error.TLabel', wraplength=440).grid(
            row=9, column=0, sticky='ew', pady=(8, 10))
        actions = ttk.Frame(panel, style='Report.TFrame')
        actions.grid(row=10, column=0, sticky='ew')
        self.disable_button = ttk.Button(actions, text='Desactivar', command=self.disable,
                                         style='Report.TButton')
        self.disable_button.pack(side='left')
        ttk.Button(actions, text='Cancelar', command=self.close, style='Report.TButton').pack(side='right')
        self.save_button = ttk.Button(actions, text='Guardar', command=self.save, style='Report.TButton')
        self.save_button.pack(side='right', padx=(0, 6))
        self.amount_var.trace_add('write', self._update_summary)
        self.enabled_var.trace_add('write', self._update_summary)
        self._update_summary()
        self._set_controls()
        if not self.controller.available:
            self.status_var.set(self.controller.last_error or 'La captura de atajos no está disponible en este equipo.')
        elif self.controller.last_error:
            self.error_var.set(self.controller.last_error)
        window.protocol('WM_DELETE_WINDOW', self.close)
        window.bind('<Escape>', self._escape)
        window.bind('<Return>', self._return)
        window.bind('<Destroy>', self._on_destroy, add='+')
        _dark_title_bar(window)

    def _label(self):
        return binding_label(self.proposed) if self.proposed is not None else 'Sin asignar'

    def _update_summary(self, *_):
        if self.action != 'add':
            text = ('Cada pulsación deshace la última acción.' if self.action == 'undo'
                    else 'Cada pulsación guarda la partida y reinicia su contador.')
            if not self.enabled_var.get():
                text += ' El atajo quedará desactivado.'
            self.summary_var.set(text)
            return
        try:
            amount = self._amount()
        except ValueError:
            self.summary_var.set('Usa una cantidad de 1 a 10.000 cofres.')
            return
        noun = 'cofre' if amount == 1 else 'cofres'
        suffix = '' if self.enabled_var.get() else ' El atajo quedará desactivado.'
        self.summary_var.set(f'Cada pulsación suma {amount} {noun}.{suffix}')

    def _amount(self):
        if self.action != 'add':
            return 1
        text = self.amount_var.get().strip()
        if not text or not text.isascii() or not text.isdecimal() or not 1 <= int(text) <= 10000:
            raise ValueError('La cantidad debe ser un entero de 1 a 10.000.')
        return int(text)

    def _set_controls(self):
        capturing = self._capture_active
        self.capture_button.configure(state='disabled' if capturing or not self.controller.available else 'normal')
        for widget in (self.save_button, self.amount_field, self.enabled_check):
            widget.configure(state='disabled' if capturing else 'normal')
        self.disable_button.configure(state='disabled' if capturing or self.controller.binding is None else 'normal')

    def start_capture(self):
        if self._closed or self._capture_active:
            return
        self.error_var.set('')
        try:
            started = self.controller.start_capture()
        except Exception as exc:
            self.error_var.set(str(exc))
            return
        if started is False or not self.controller.capturing:
            self.error_var.set(self.controller.last_error or 'No se pudo iniciar la captura del atajo.')
            return
        self._capture_active = True
        self._capture_started = monotonic()
        self._set_controls()
        self.status_var.set('Pulsa una tecla/combinación o un botón del mouse. Esc cancela. Tienes 15 segundos.')
        self.window.focus_set()
        self._capture_after = self.window.after(self.POLL_MS, self._poll_capture)

    def _cancel_capture_timer(self):
        if self._capture_after is not None:
            try:
                self.window.after_cancel(self._capture_after)
            except tk.TclError:
                pass
            self._capture_after = None

    def _stop_capture(self):
        self._cancel_capture_timer()
        was_capturing = self._capture_active
        self._capture_active = False
        if was_capturing:
            self.controller.stop_capture()
        if not self._closed:
            self._set_controls()

    def _poll_capture(self):
        self._capture_after = None
        if self._closed or not self._capture_active:
            return
        if monotonic() - self._capture_started >= self.CAPTURE_SECONDS:
            self._stop_capture()
            self.status_var.set('Captura agotada. Pulsa Capturar para intentarlo de nuevo.')
            return
        try:
            candidate = self.controller.poll_capture()
        except Exception as exc:
            self._stop_capture()
            self.error_var.set(str(exc))
            return
        if candidate is not None:
            self.proposed = candidate
            self.binding_var.set(self._label())
            self.enabled_var.set(True)
            self._stop_capture()
            self.status_var.set('Atajo elegido. Pulsa Guardar para aplicarlo.')
            return
        if self.controller.capture_cancelled:
            self._stop_capture()
            self.status_var.set('Captura cancelada. Se conserva el atajo anterior.')
            return
        if not self.controller.capturing:
            self._stop_capture()
            self.error_var.set(self.controller.last_error or 'No se pudo capturar el atajo. Inténtalo de nuevo.')
            return
        self._capture_after = self.window.after(self.POLL_MS, self._poll_capture)

    def save(self):
        if self._closed or self._capture_active:
            return
        self.error_var.set('')
        if self.proposed is None:
            self.error_var.set('Captura primero una tecla o un botón del mouse.')
            return
        try:
            binding = replace(self.proposed, amount=self._amount(), enabled=bool(self.enabled_var.get()))
            if self.controller.configure(binding) is False:
                self.error_var.set(self.controller.last_error or 'No se pudo guardar el atajo.')
                return
        except Exception as exc:
            self.error_var.set(str(exc))
            return
        self.result = binding
        self.close()

    def disable(self):
        if self._closed or self._capture_active:
            return
        self.error_var.set('')
        try:
            if self.controller.disable() is False:
                self.error_var.set(self.controller.last_error or 'No se pudo desactivar el atajo.')
                return
        except Exception as exc:
            self.error_var.set(str(exc))
            return
        self.result = self.controller.binding
        self.close()

    def _escape(self, event=None):
        if self._capture_active:
            self._stop_capture()
            self.status_var.set('Captura cancelada. Se conserva el atajo anterior.')
        else:
            self.close()
        return 'break'

    def _return(self, event=None):
        # Intro sostenido al capturarlo puede repetir después de terminar la captura.
        # Solo el foco explícito en Guardar permite confirmar con esta tecla.
        if not self._capture_active and event is not None and event.widget is self.save_button:
            self.save()
        return 'break'

    def _on_destroy(self, event):
        if event.widget is self.window:
            self.close(destroy=False)

    def close(self, destroy=True):
        if self._closed:
            return
        self._closed = True
        try:
            self._stop_capture()
        finally:
            try:
                if self._suspended:
                    self.controller.suspend(False)
                    self._suspended = False
            finally:
                if self.window is not None:
                    try:
                        if self.window.grab_current() is self.window:
                            self.window.grab_release()
                        if destroy:
                            self.window.destroy()
                    except tk.TclError:
                        pass
                if self._previous_grab is not None:
                    try:
                        self._previous_grab.grab_set()
                    except tk.TclError:
                        pass

    def show(self):
        if self._closed:
            return self.result
        try:
            self.window.update_idletasks()
            self._previous_grab = self.window.grab_current()
            self.window.grab_set()
            self.window.lift()
            self.capture_button.focus_set()
            self.window.wait_window()
        finally:
            self.close()
        return self.result


class ShortcutsDialog:
    """Resumen de tres acciones; cada editor guarda solamente su propio atajo."""

    def __init__(self, parent, controller):
        self.controller = controller
        self.window = None
        self.result = None
        self._closed = False
        self._editor = None
        self._previous_grab = None
        self._guard = controller.for_action('add')
        self._guard.suspend(True)
        self._rows = {}
        try:
            self.window = window = tk.Toplevel(parent)
            window.title('Atajos')
            window.configure(background='#101923')
            window.resizable(False, False)
            window.transient(parent)
            _dark_report_style(window)
            panel = ttk.Frame(window, padding=20, style='Report.TFrame')
            panel.pack(fill='both', expand=True)
            panel.columnconfigure(0, weight=1)
            ttk.Label(panel, text='Atajos del contador', style='Report.Title.TLabel').grid(
                row=0, column=0, sticky='w')
            ttk.Label(panel, text='Configura cada acción por separado. Puedes usar teclado o mouse '
                      'con Ctrl, Alt y Shift. Elige combinaciones distintas.', style='Report.TLabel',
                      wraplength=470).grid(row=1, column=0, sticky='ew', pady=(8, 12))
            for index, action in enumerate(ACTIONS, start=2):
                row = ttk.Frame(panel, padding=(0, 8), style='Report.TFrame')
                row.grid(row=index, column=0, sticky='ew')
                row.columnconfigure(0, weight=1)
                ttk.Label(row, text=ACTION_LABELS[action], style='Report.TLabel',
                          font=('Segoe UI', 10, 'bold')).grid(row=0, column=0, sticky='w')
                value = tk.StringVar(window)
                self._rows[action] = value
                ttk.Label(row, textvariable=value, style='Report.TLabel', wraplength=335).grid(
                    row=1, column=0, sticky='w', pady=(3, 0))
                ttk.Button(row, text='Configurar…', command=lambda chosen=action: self.edit_action(chosen),
                           style='Report.TButton').grid(row=0, column=1, rowspan=2, padx=(14, 0))
            ttk.Label(panel, text='Guardar en cada editor aplica solo ese atajo. Si pulsas dos atajos '
                      'al mismo tiempo, no se ejecuta ninguno.', style='Report.TLabel', wraplength=470).grid(
                row=5, column=0, sticky='ew', pady=(12, 0))
            self.error_var = tk.StringVar(window, controller.last_error or '')
            ttk.Label(panel, textvariable=self.error_var, style='Report.TLabel', wraplength=470).grid(
                row=6, column=0, sticky='ew', pady=(8, 0))
            self.close_button = ttk.Button(panel, text='Cerrar', command=self.close, style='Report.TButton')
            self.close_button.grid(row=7, column=0, sticky='e', pady=(14, 0))
            window.protocol('WM_DELETE_WINDOW', self.close)
            window.bind('<Escape>', lambda event: self._escape())
            window.bind('<Destroy>', self._on_destroy, add='+')
            _dark_title_bar(window)
            self._refresh_rows()
        except Exception:
            self.close()
            raise

    def _refresh_rows(self):
        for action, value in self._rows.items():
            binding = self.controller.bindings[action]
            text = binding_label(binding)
            if binding is not None:
                if action == 'add':
                    text += f' · +{binding.amount}'
                text += ' · Activado' if binding.enabled else ' · Desactivado'
            value.set(text)

    def edit_action(self, action):
        if self._closed or self._editor is not None:
            return
        try:
            self._editor = ShortcutDialog(self.window, self.controller.for_action(action))
            result = self._editor.show()
            if result is not None:
                self.result = self.controller.bindings
            self.error_var.set('')
        except Exception as exc:
            if not self._closed:
                self.error_var.set(str(exc))
        finally:
            self._editor = None
            if not self._closed:
                self._refresh_rows()

    def _escape(self):
        self.close()
        return 'break'

    def _on_destroy(self, event):
        if event.widget is self.window:
            self.close(destroy=False)

    def close(self, destroy=True):
        if self._closed:
            return
        self._closed = True
        try:
            if self._editor is not None:
                self._editor.close()
            self.controller.stop_capture()
        finally:
            self._guard.suspend(False)
            if self.window is not None:
                try:
                    if self.window.grab_current() is self.window:
                        self.window.grab_release()
                    if destroy:
                        self.window.destroy()
                except tk.TclError:
                    pass
            if self._previous_grab is not None:
                try:
                    self._previous_grab.grab_set()
                except tk.TclError:
                    pass

    def show(self):
        if self._closed:
            return self.result
        try:
            self.window.update_idletasks()
            self._previous_grab = self.window.grab_current()
            self.window.grab_set()
            self.window.lift()
            self.close_button.focus_set()
            self.window.wait_window()
        finally:
            self.close()
        return self.result


def show_shortcut_dialog(parent, controller):
    """Abrir el resumen nuevo; conservar el editor único para clientes anteriores."""
    if callable(getattr(controller, 'for_action', None)) and hasattr(controller, 'bindings'):
        return ShortcutsDialog(parent, controller).show()
    return ShortcutDialog(parent, controller).show()
