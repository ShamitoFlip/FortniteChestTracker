"""Contador flotante voluntario por voz. No captura el juego ni guarda audio."""
import math
from collections import deque
from collections.abc import Mapping
from voice_diagnostics import command_preview
import tkinter as tk
from overlay_art import DEFAULT_CHEST_ASSET,load_chest_frames
from voice_commands import parse_number_sequence
from voice_shortcuts import binding_label
from match_timer import MatchTimer, format_duration


class VoiceOverlay:
    """Interfaz Tk sin IA: contador y micrófono inyectados; inicio pausado.

    El modo compacto muestra el número, micrófono, «⋯» y un botón para deshacer.
    En Windows el color de fondo se vuelve transparente usando Tk, sin hooks.
    """
    POLL_MS = 50
    IDLE_POLL_MS = 250
    COMPACT_SIZE = (130, 136)
    PLAIN_COMPACT_SIZE = (130, 86)
    EXPANDED_SIZE = (330, 326)
    TRANSPARENT_COLOR = '#010203'
    PANEL_COLOR = '#101923'

    def __init__(self, window, counter, listener=None, opacity=.92, compact=True, chest_asset=DEFAULT_CHEST_ASSET, save_handler=None, open_handler=None, initial_match_number=0, shortcut_controller=None, match_timer=None, timed_save_handler=None):
        if (not isinstance(opacity, (float, int)) or isinstance(opacity, bool)
                or not math.isfinite(opacity) or not .35 <= opacity <= 1):
            raise ValueError('La opacidad debe estar entre 0,35 y 1.')
        if initial_match_number is not None and (type(initial_match_number) is not int or initial_match_number < 0):
            raise ValueError('El número de partida debe ser un entero no negativo o None.')
        self.saved_match_number = initial_match_number
        self.window, self.counter, self.listener = window, counter, listener
        self.closed = False
        self.listening_requested = False
        self.requested_generation = None
        self._after_id = None
        self._drag_origin = None
        self._compact = bool(compact)
        self.shortcuts = shortcut_controller
        self._shortcut_after = None
        self._shortcut_ui_suspended = False
        self.last_error = None
        self.last_recognition = None
        self.recognition_history = deque(maxlen=12)
        self.save_handler = save_handler
        self.timed_save_handler = timed_save_handler
        self.match_timer = MatchTimer() if match_timer is None else match_timer
        self._timer_after = None
        self._saving = False
        if counter.value > 0:self.match_timer.start()
        self.last_saved = None
        self.open_handler = open_handler
        self.last_opened = None
        self.active_period = None
        self.chest_frames = load_chest_frames(window,chest_asset)
        self.has_chest_art = bool(self.chest_frames)
        if self.has_chest_art:
            try:
                # Aplicar el cofre también a las ventanas hijas, sin otro archivo.
                window.iconphoto(True, self.chest_frames[-1])
            except tk.TclError:
                pass
        self._animation_after = None
        self._animation_step = 0
        self.count_var = tk.StringVar(window, str(counter.value))
        self.timer_var = tk.StringVar(window, format_duration(self.match_timer.elapsed_seconds))
        self.match_var = tk.StringVar(window, 'P?' if initial_match_number is None else f'P{initial_match_number}')
        self.status_var = tk.StringVar(window, 'Pausado. Pulsa Escuchar cuando estés listo.')
        self.mode_var = tk.StringVar(window, 'PAUSADO')
        self.listen_var = tk.StringVar(window, 'Escuchar')
        window.title('Fortnite — Contador por voz')
        window.configure(background=self.PANEL_COLOR)
        window.resizable(False, False)
        window.overrideredirect(True)
        window.attributes('-topmost', True)
        try:
            window.attributes('-alpha', float(opacity))
        except tk.TclError:
            pass
        self.transparency_supported = False
        try:
            # Propiedad normal de una ventana Tk; no modifica Fortnite.
            window.attributes('-transparentcolor', self.TRANSPARENT_COLOR)
            self.transparency_supported = True
        except tk.TclError:
            pass  # Fuera de Windows se conserva el fondo y la opacidad disponibles.
        self._compact_background = (self.TRANSPARENT_COLOR if self.transparency_supported
                                    else self.PANEL_COLOR)
        self._build()
        self._mode_trace = self.mode_var.trace_add('write', self._update_mic_indicator)
        self._count_trace = self.count_var.trace_add('write', self._fit_compact_number)
        self._update_mic_indicator()
        self._fit_compact_number()
        self._apply_layout(preserve_position=False)
        window.protocol('WM_DELETE_WINDOW', self.close)
        window.bind('<Escape>', lambda event: self.close())
        window.bind('<Destroy>', self._on_destroy, add='+')
        if listener is None:
            self.listen_button.configure(state='disabled')
            self.listen_var.set('Sin micrófono')
            self.status_var.set('Micrófono no disponible. Puedes usar los botones.')
        self._schedule()
        self._schedule_shortcuts()
        self._refresh_timer()

    @property
    def compact(self):
        return self._compact

    def _build(self):
        bg = self._compact_background
        self.compact_frame = tk.Frame(self.window, background=bg)
        self.compact_frame.columnconfigure(0, weight=1)
        self.compact_frame.rowconfigure((0, 1), weight=1)
        self.compact_number = tk.Label(self.compact_frame, textvariable=self.count_var,
            background=bg, foreground='#f6c85f', font=('Segoe UI', 32, 'bold'),
            borderwidth=0, padx=1, pady=0, anchor='center')
        self.compact_number.grid(row=0, column=0, rowspan=2, sticky='nsew')
        self.compact_mic = tk.Label(self.compact_frame, text='●', background=bg,
            foreground='#8392a2', font=('Segoe UI', 9), borderwidth=0, padx=1, pady=0)
        self.compact_mic.grid(row=0, column=1, sticky='s', padx=(0, 6), pady=(4, 0))
        if self.listener is not None:
            self.compact_mic.configure(cursor='hand2')
            self.compact_mic.bind('<Button-1>', lambda event: self.toggle_listening())
        self.expand_button = tk.Button(self.compact_frame, text='⋯', command=self.toggle_compact,
            background=bg, foreground='#dce5ef', activebackground='#274055',
            activeforeground='white', font=('Segoe UI', 14, 'bold'), borderwidth=0,
            highlightthickness=0, padx=2, pady=0, cursor='hand2')
        self.expand_button.grid(row=1, column=1, sticky='n', padx=(0, 3))
        # Acceso directo sin desplegar los controles ni agrandar el overlay.
        self.compact_undo_button = tk.Button(self.compact_frame, text='↶', command=self.undo,
            background=bg, foreground='#dce5ef', activebackground='#274055',
            activeforeground='white', font=('Segoe UI', 9), borderwidth=0,
            highlightthickness=0, padx=1, pady=0, cursor='hand2', takefocus=True)
        self.compact_undo_button.grid(row=0, column=2, rowspan=2, sticky='n', pady=(5, 0))
        self._bind_drag(self.compact_frame, self.compact_number)
        self.compact_chest = None
        self.compact_delta = None
        if self.has_chest_art:
            # Alfa original y área fija: el pulso no mueve ni agranda la ventana.
            self.compact_frame.rowconfigure(2,minsize=60,weight=0)
            self.compact_chest = tk.Label(self.compact_frame,image=self.chest_frames[0],
                background=bg,borderwidth=0,padx=0,pady=0,width=76,height=60)
            self.compact_chest.grid(row=2,column=0,sticky='n')
            self.compact_delta = tk.Label(self.compact_frame,text='',background=bg,
                foreground='#67dba0',font=('Segoe UI',8,'bold'),borderwidth=0,padx=0,pady=0,width=4)
            self.compact_delta.grid(row=2,column=1,sticky='n',pady=(9,0))
            self._bind_drag(self.compact_chest)

        # Contador de partidas guardadas independiente del total de cofres.
        self.match_badge = tk.Label(self.compact_frame, textvariable=self.match_var,
            background=bg, foreground='#8b9daa', font=('Segoe UI', 8),
            borderwidth=0, padx=0, pady=0, width=4, anchor='center')
        if self.has_chest_art:
            self.match_badge.grid(row=2, column=1, sticky='n', pady=(30, 0))
        else:
            # Reservar el pie de la columna de controles sin tapar el número.
            self.compact_frame.rowconfigure(2, minsize=12, weight=0)
            self.compact_number.grid_configure(rowspan=3)
            self.match_badge.grid(row=2, column=1, sticky='s')
        self.compact_frame.rowconfigure(3, minsize=14, weight=0)
        self.timer_badge = tk.Label(self.compact_frame, textvariable=self.timer_var,
            background=bg, foreground='#9eb6c6', font=('Segoe UI', 8),
            borderwidth=0, padx=0, pady=0)
        self.timer_badge.grid(row=3, column=0, columnspan=3, sticky='s')
        self._bind_drag(self.timer_badge)
        # Los controles completos permanecen creados pero ocultos en modo compacto.
        self.expanded_frame = tk.Frame(self.window, background=self.PANEL_COLOR)
        header = tk.Frame(self.expanded_frame, background='#1a2937', height=37)
        header.pack(fill='x')
        title = tk.Label(header, text='COFRES', background='#1a2937',
                         foreground='#e6edf4', font=('Segoe UI', 11, 'bold'), padx=14, pady=8)
        title.pack(side='left')
        tk.Button(header, text='×', command=self.close, font=('Segoe UI', 14),
                  background='#1a2937', foreground='#e6edf4', borderwidth=0,
                  activebackground='#883f4d', activeforeground='white', width=3).pack(side='right')
        self.shortcut_button = None
        if self.shortcuts is not None:
            self.shortcut_button = tk.Button(header, text='Atajos…', command=self.configure_shortcut,
                background='#1a2937', foreground='#a8c0d1', borderwidth=0,
                activebackground='#274055', activeforeground='white', font=('Segoe UI', 9))
            self.shortcut_button.pack(side='right', padx=4)
        self.collapse_button = tk.Button(header, text='Compactar', command=self.toggle_compact,
            background='#1a2937', foreground='#a8c0d1', borderwidth=0,
            activebackground='#274055', activeforeground='white', font=('Segoe UI', 9))
        self.collapse_button.pack(side='right', padx=5)
        self._bind_drag(header, title)
        body = tk.Frame(self.expanded_frame, background=self.PANEL_COLOR, padx=14, pady=4)
        body.pack(fill='both', expand=True)
        self.expanded_number = tk.Label(body, textvariable=self.count_var, background=self.PANEL_COLOR,
                 foreground='#f6c85f', font=('Segoe UI', 42, 'bold'))
        self.expanded_number.pack()
        self._bind_drag(self.expanded_number)
        tk.Label(body, textvariable=self.timer_var, background=self.PANEL_COLOR,
                 foreground='#9eb6c6', font=('Segoe UI', 10)).pack()
        tk.Label(body, textvariable=self.mode_var, background=self.PANEL_COLOR,
                 foreground='#8bbccc', font=('Segoe UI', 9, 'bold')).pack()
        buttons = tk.Frame(body, background=self.PANEL_COLOR)
        buttons.pack(fill='x', pady=(8, 4))
        self.add_button = self._button(buttons, '+1', self.add)
        self.add_button.pack(side='left', expand=True, fill='x', padx=(0, 4))
        self.undo_button = self._button(buttons, 'Deshacer', self.undo)
        self.undo_button.pack(side='left', expand=True, fill='x')
        self.reset_button = self._button(buttons, 'Reiniciar', self.reset)
        self.reset_button.pack(side='left', expand=True, fill='x', padx=(4,0))
        self.save_button = self._button(buttons, 'Guardar', self.save_match)
        self.save_button.pack(side='left', expand=True, fill='x', padx=(4,0))
        if self.save_handler is None and self.timed_save_handler is None:self.save_button.configure(state='disabled')
        actions = tk.Frame(body, background=self.PANEL_COLOR)
        actions.pack(fill='x', pady=3)
        self.listen_button = self._button(actions, '', self.toggle_listening)
        self.listen_button.configure(textvariable=self.listen_var)
        self.listen_button.pack(side='left', fill='x', expand=True)
        self.open_button = self._button(actions, 'Ver Excel', self.open_report)
        self.open_button.pack(side='left', fill='x', expand=True, padx=(4,0))
        if self.open_handler is None:self.open_button.configure(state='disabled')
        tk.Label(body, textvariable=self.status_var, background=self.PANEL_COLOR,
                 foreground='#c8d1dc', font=('Segoe UI', 9), wraplength=298,
                 justify='center').pack(fill='x', pady=(3, 1))
        self.help_button = tk.Button(body, text='Ayuda y licencias', command=self.show_help,
                 background=self.PANEL_COLOR, foreground='#8294a6',
                 activebackground='#274055', activeforeground='white', borderwidth=0,
                 highlightthickness=0, padx=0, pady=0, cursor='hand2',
                 font=('Segoe UI', 8))
        self.help_button.pack(side='bottom', pady=(2, 0))

    def show_help(self):
        if self.closed:return None
        from bundle_help import show_bundle_help
        return show_bundle_help(self.window)

    def _bind_drag(self, *widgets):
        for widget in widgets:
            widget.bind('<ButtonPress-1>', self._drag_start)
            widget.bind('<B1-Motion>', self._drag_move)

    def _fit_compact_number(self, *args):
        # Reducir texto para cantidades largas sin agrandar el área sobre el juego.
        digits = max(3, len(self.count_var.get()))
        self.compact_number.configure(font=('Segoe UI', max(13, min(32, 96 // digits)), 'bold'))

    def _update_mic_indicator(self, *args):
        color = {'ACTIVANDO': '#f6c85f', 'ESCUCHANDO': '#67dba0', 'ESPERANDO': '#63d5ff'}.get(self.mode_var.get(), '#8392a2')
        self.compact_mic.configure(foreground=color)

    def _apply_layout(self, preserve_position=True):
        compact_size = self.COMPACT_SIZE if self.has_chest_art else self.PLAIN_COMPACT_SIZE
        width, height = compact_size if self._compact else self.EXPANDED_SIZE
        if preserve_position:
            left, top = self.window.winfo_x(), self.window.winfo_y()
        else:
            left, top = max(0, self.window.winfo_screenwidth() - max(width, self.EXPANDED_SIZE[0]) - 40), 70
        self.compact_frame.pack_forget()
        self.expanded_frame.pack_forget()
        background = self._compact_background if self._compact else self.PANEL_COLOR
        self.window.configure(background=background)
        if self.transparency_supported:
            try:
                self.window.attributes('-transparentcolor', self.TRANSPARENT_COLOR if self._compact else '')
            except tk.TclError:
                pass
        frame = self.compact_frame if self._compact else self.expanded_frame
        frame.pack(fill='both', expand=True)
        self.window.geometry(f'{width}x{height}{left:+d}{top:+d}')

    def toggle_compact(self):
        """Cambiar solo presentación: conserva posición, cuenta, escucha y temporizador."""
        if not self.closed:
            self._compact = not self._compact
            if not self._compact:self._stop_add_animation()
            self._apply_layout()

    @staticmethod
    def _button(parent, text, command):
        return tk.Button(parent, text=text, command=command, background='#274055',
                         foreground='#edf4fb', activebackground='#365b75',
                         activeforeground='white', borderwidth=0, pady=5,
                         font=('Segoe UI', 10))

    def _drag_start(self, event):
        self._drag_origin = (event.x_root, event.y_root,
                             self.window.winfo_x(), self.window.winfo_y())

    def _drag_move(self, event):
        if self._drag_origin is None:
            return
        pointer_x, pointer_y, left, top = self._drag_origin
        left += event.x_root - pointer_x
        top += event.y_root - pointer_y
        self.window.geometry(f'{left:+d}{top:+d}')

    def _shortcuts_ready(self):
        controller = self.shortcuts
        if self.closed or controller is None:
            return False
        enabled = getattr(controller, 'has_enabled_bindings', None)
        if isinstance(enabled, bool):
            return controller.available and not controller.capturing and enabled
        binding = controller.binding
        return (controller.available and not controller.capturing
                and binding is not None and binding.enabled)

    def _schedule_shortcuts(self):
        if not self._shortcuts_ready():
            if self._shortcut_after is not None:
                try:self.window.after_cancel(self._shortcut_after)
                except tk.TclError:pass
                self._shortcut_after = None
            return
        if self._shortcut_after is None:
            self._shortcut_after = self.window.after(20, self._shortcut_tick)

    def _shortcut_tick(self):
        self._shortcut_after = None
        if not self._shortcuts_ready():return
        try:
            # No sumar por escribir o pulsar controles de esta misma aplicación.
            focused = self.window.focus_displayof() is not None or self.window.grab_current() is not None
            if focused:
                if not self._shortcut_ui_suspended:self.shortcuts.suspend(True)
                self._shortcut_ui_suspended = True
            else:
                if self._shortcut_ui_suspended:
                    # El diálogo puede haber reanudado el lector; tomar otra línea base.
                    self.shortcuts.suspend(True)
                    self.shortcuts.suspend(False)
                    self._shortcut_ui_suspended = False
                poll_actions = getattr(self.shortcuts, 'poll_actions', None)
                if callable(poll_actions):
                    for event in poll_actions():
                        if event.action == 'add' and type(event.amount) is int and 1 <= event.amount <= 10000:
                            self._show_result(self.counter.add(event.amount))
                            self.status_var.set(f'Atajo: +{event.amount}. Total: {self.counter.value}.')
                        elif event.action == 'undo':
                            self.undo()
                        elif event.action == 'save':
                            self.save_match()
                else:
                    # Compatibilidad con controladores de una única acción.
                    amount = self.shortcuts.poll()
                    if type(amount) is int and 1 <= amount <= 10000:
                        self._show_result(self.counter.add(amount))
                        self.status_var.set(f'Atajo: +{amount}. Total: {self.counter.value}.')
        except Exception as exc:
            self.last_error = str(exc)
            self.status_var.set('No se pudo leer el atajo. Revisa su configuración.')
        self._schedule_shortcuts()

    def configure_shortcut(self):
        if self.closed or self.shortcuts is None:return
        try:
            from voice_shortcut_dialog import show_shortcut_dialog
            show_shortcut_dialog(self.window, self.shortcuts)
            bindings = getattr(self.shortcuts, 'bindings', None)
            if isinstance(bindings, Mapping):
                names = {'add': 'Sumar', 'undo': 'Deshacer', 'save': 'Guardar'}
                labels = [f'{names[action]}: {binding_label(binding)}' for action, binding in bindings.items()
                          if action in names and binding is not None and binding.enabled]
                self.status_var.set(' · '.join(labels) if labels else 'Atajos desactivados. Puedes usar voz y botones.')
                return
            binding = self.shortcuts.binding
            if binding is not None and binding.enabled:
                self.status_var.set(f'Atajo: {binding_label(binding)} (+{binding.amount}). Vuelve al juego para usarlo.')
            else:
                self.status_var.set('Atajo desactivado. Puedes seguir usando voz y botones.')
        except Exception as exc:
            self.last_error = str(exc)
            self.status_var.set('No se pudo configurar el atajo: ' + str(exc))
        finally:
            # La captura tiene su propio sondeo; reanudar el atajo al cerrar,
            # incluso si el usuario cancela o falla el diálogo.
            self._schedule_shortcuts()

    def _schedule(self, reset=False):
        if reset and self._after_id is not None:
            try:self.window.after_cancel(self._after_id)
            except tk.TclError:pass
            self._after_id = None
        if not self.closed and self.listener is not None and self._after_id is None:
            interval = self.POLL_MS if self.listening_requested else self.IDLE_POLL_MS
            self._after_id = self.window.after(interval, self._tick)

    def _tick(self):
        self._after_id = None
        if self.closed:
            return
        self.pump()
        self._schedule()

    def _show_result(self, result):
        previous_text = self.count_var.get()
        previous = int(previous_text)
        current = self.counter.value
        if result.accepted:
            if result.action == 'reset':
                self.match_timer.reset()
            elif current > previous:
                self.match_timer.start()
            self._refresh_timer()
        current_text = str(current)
        if current_text != previous_text:
            self.count_var.set(current_text)
        self.status_var.set(result.reason)
        if result.accepted and current > previous:self._animate_add(current-previous)
        elif result.accepted and (current < previous or result.action=='reset'):self._stop_add_animation()

    def _refresh_timer(self):
        """Un refresco por segundo sólo mientras hay una partida en curso."""
        if self.closed:return
        text = format_duration(self.match_timer.elapsed_seconds)
        if self.timer_var.get() != text:self.timer_var.set(text)
        if not self.match_timer.running:
            if self._timer_after is not None:
                try:self.window.after_cancel(self._timer_after)
                except tk.TclError:pass
                self._timer_after = None
        elif self._timer_after is None:
            self._timer_after = self.window.after(1000, self._timer_tick)

    def _timer_tick(self):
        self._timer_after = None
        self._refresh_timer()

    def _stop_add_animation(self):
        if self._animation_after is not None:
            try:self.window.after_cancel(self._animation_after)
            except tk.TclError:pass
        self._animation_after = None
        self._animation_step = 0
        try:
            self.compact_number.configure(foreground='#f6c85f')
            if self.compact_delta is not None:self.compact_delta.configure(text='')
            if self.compact_chest is not None:self.compact_chest.configure(image=self.chest_frames[0])
        except tk.TclError:pass

    def _animate_add(self,amount):
        self._stop_add_animation()
        if self.closed or not self.compact:return
        if self.compact_delta is not None:
            self.compact_delta.configure(text=f'+{amount}' if amount<=99 else '+')
        self._animation_tick()

    def _animation_tick(self):
        self._animation_after = None
        if self.closed or not self.compact:
            self._stop_add_animation();return
        sequence=(0,1,2,1,0)
        if self._animation_step>=len(sequence):
            self._stop_add_animation();return
        index=sequence[self._animation_step]
        if self.compact_chest is not None:
            self.compact_chest.configure(image=self.chest_frames[min(index,len(self.chest_frames)-1)])
        self.compact_number.configure(foreground='#63d5ff' if self._animation_step in (1,2) else '#f6c85f')
        self._animation_step+=1
        self._animation_after=self.window.after(65,self._animation_tick)

    def add(self):
        if not self.closed:
            self._show_result(self.counter.add())

    def undo(self):
        if not self.closed:
            self._show_result(self.counter.undo())

    def reset(self):
        if not self.closed:
            self._show_result(self.counter.reset())

    def save_match(self):
        """Escribir primero el Excel; un fallo conserva total e historial para reintentar."""
        if self.closed or self._saving:return False
        if self.save_handler is None and self.timed_save_handler is None:
            self.status_var.set('Guardado no configurado. Se conserva el contador.')
            return False
        count = self.counter.value
        # Medir al pedir Guardar: no incluir el tiempo de escritura del Excel.
        elapsed = self.match_timer.elapsed_seconds if self.match_timer.running else None
        self._saving = True
        try:
            if self.timed_save_handler is not None:
                saved = self.timed_save_handler(count, elapsed)
            else:
                saved = self.save_handler(count)
        except Exception as exc:
            self.last_error = str(exc)
            self.status_var.set('No se pudo guardar. Conservas el total; cierra el Excel si está abierto y vuelve a decir «guardar».')
            self._stop_add_animation()
            if self.compact_delta is not None:self.compact_delta.configure(text='!')
            return False
        finally:
            self._saving = False
        # Solo este punto confirma la partida y habilita empezar otra desde cero.
        self.last_saved = {'match_number': saved.match_number, 'count': count, 'path': str(saved.path), 'elapsed_seconds': elapsed}
        registered = getattr(saved, 'match_count', None)
        if type(registered) is not int or registered < 0:registered = saved.match_number
        self.saved_match_number = registered
        self.match_var.set(f'P{registered}')
        self.active_period = getattr(saved, 'group', None) or self.active_period
        self.last_error = None
        self._show_result(self.counter.reset())
        duration_text = f' · {format_duration(elapsed)}' if elapsed is not None else ''
        self.status_var.set(f'Partida {saved.match_number} guardada: {count} cofres{duration_text}. Contador en cero.')
        if self.compact_delta is not None:self.compact_delta.configure(text='✓')
        return True

    def update_register(self, snapshot):
        """Sincronizar partidas/período tras editar el registro; no toca cofres en curso."""
        if self.closed:return
        registered = len(snapshot.matches)
        self.saved_match_number = registered
        self.match_var.set(f'P{registered}')
        self.active_period = snapshot.active_group

    def open_report(self):
        """Consultar el registro sin guardar otra partida ni cambiar el contador."""
        if self.closed:return False
        if self.open_handler is None:
            self.status_var.set('Apertura del registro no configurada.')
            return False
        try:
            message = self.open_handler()
        except Exception as exc:
            self.last_error = str(exc)
            self.status_var.set(str(exc) or 'No se pudo abrir el registro de partidas.')
            return False
        self.last_error = None
        self.last_opened = str(message or 'Registro de partidas abierto.')
        self.status_var.set(self.last_opened)
        return True

    def _pause(self, message='Escucha pausada.'):
        self.listening_requested = False
        self.requested_generation = None
        self.mode_var.set('PAUSADO')
        self.listen_var.set('Escuchar' if self.listener is not None else 'Sin micrófono')
        self.status_var.set(message)
        if self.listener is not None:
            try:
                self.listener.stop()
            except Exception as exc:
                self.last_error = str(exc)
                self.status_var.set('No se pudo detener el micrófono. Cierra la ventana para liberarlo.')
        self._schedule(reset=True)

    def toggle_listening(self):
        if self.closed or self.listener is None:
            return
        if self.listening_requested:
            self._pause()
            return
        try:
            started = self.listener.start()
        except Exception as exc:
            self.last_error = str(exc)
            self._pause('No se pudo activar el micrófono.')
            return
        if not started:
            self._pause('No se pudo activar el micrófono. Revisa su configuración.')
            return
        self.listening_requested = True
        self.requested_generation = self.listener.generation
        self.listen_var.set('Pausar')
        self.mode_var.set('ACTIVANDO')
        self.status_var.set('Preparando escucha. '+self.command_hint())
        self._schedule(reset=True)

    def command_hint(self):
        if getattr(self.counter,'mode','words')=='consecutive':
            return '«Cofre» (+1), «bóveda» (+5), «más dos» o número/tanda. «Deshacer», «guardar», «ver Excel» o «reiniciar contador».'
        return 'Di «cofre», «bóveda» (+5), «más dos», «deshacer», «guardar», «ver Excel» o «reiniciar contador».'

    def pump(self):
        """Drenar eventos una vez, sin crear temporizadores adicionales."""
        if self.closed or self.listener is None:
            return
        try:
            events = self.listener.poll() or []
        except Exception as exc:
            self.last_error = str(exc)
            self._pause('Error leyendo el micrófono. La escucha quedó pausada.')
            return
        for event in events:
            if (not isinstance(event, dict) or not self.listening_requested
                    or event.get('generation') != self.requested_generation):
                continue
            kind = event.get('kind')
            detail = event.get('message') or event.get('detail') or event.get('reason')
            if kind == 'loading':
                self.mode_var.set('ACTIVANDO')
                self.status_var.set(detail or 'Preparando el reconocedor de voz…')
            elif kind == 'listening':
                self.mode_var.set('ESCUCHANDO')
                self.status_var.set(self.command_hint())
            elif kind == 'speech':
                # Actividad parcial informativa: jamás modificar el contador aquí.
                self.mode_var.set('ESPERANDO')
                self.status_var.set('Te oí. Haz una pausa breve al terminar la orden.')
            elif kind == 'speech_end':
                self.mode_var.set('ESCUCHANDO')
                self.status_var.set(self.command_hint())
            elif kind == 'stopped':
                self._pause()
            elif kind == 'error':
                self.last_error = detail or 'Error de micrófono'
                self._pause(self.last_error)
            elif kind == 'notice':
                self.status_var.set(detail or 'Micrófono activo.')
            elif (kind == 'result' and event.get('final', True) is True
                  and event.get('is_final', True) is True):
                self.mode_var.set('ESCUCHANDO')
                previous_count = self.counter.value
                result = self.counter.process(event.get('text', ''),
                    utterance_id=event.get('utterance_id'), confidence=event.get('confidence', 1.0))
                values=parse_number_sequence(event.get('text',''))
                self.last_recognition={
                    'numbers':values if values is not None and len(values)<=16 else None,
                    'heard':command_preview(event.get('text','')),
                    'words':event.get('word_diagnostics',[]),
                    'word_count':event.get('word_count',0),
                    'confidence_min':event.get('confidence',0),
                    'confidence_mean':event.get('mean_confidence',event.get('confidence',0)),
                    'accepted':result.accepted,'reason':result.reason,'action':result.action,
                    'amount':result.count-previous_count if result.accepted and result.action=='add' else None}
                if result.accepted and result.action == 'save':
                    self.last_recognition['saved'] = self.save_match()
                elif result.accepted and result.action == 'open_report':
                    self.last_recognition['opened'] = self.open_report()
                else:
                    self._show_result(result)
                    score=event.get('confidence',0)
                    score_text=f'{score:.2f}' if type(score) in (int,float) and math.isfinite(score) and 0<=score<=1 else '?'
                    self.status_var.set(f'Oído: {self.last_recognition["heard"]} ({score_text}). {result.reason}')
                    if not result.accepted and self.compact_delta is not None and self._animation_after is None:
                        self.compact_delta.configure(text='?')
                self.last_recognition['count_after'] = self.counter.value
                self.recognition_history.append(dict(self.last_recognition))

    def _on_destroy(self, event):
        if event.widget is self.window and not self.closed:
            self._shutdown(destroy=False)

    def _shutdown(self, destroy):
        if self.closed:
            return
        self.closed = True
        if self._timer_after is not None:
            try:self.window.after_cancel(self._timer_after)
            except tk.TclError:pass
            self._timer_after = None
        self._stop_add_animation()
        if self._shortcut_after is not None:
            try:self.window.after_cancel(self._shortcut_after)
            except tk.TclError:pass
            self._shortcut_after = None
        if self.shortcuts is not None:
            try:self.shortcuts.close()
            except Exception as exc:self.last_error=str(exc)
        self.listening_requested = False
        self.requested_generation = None
        if self._after_id is not None:
            try:
                self.window.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        for variable, trace in ((self.mode_var, self._mode_trace), (self.count_var, self._count_trace)):
            try:
                variable.trace_remove('write', trace)
            except tk.TclError:
                pass
        try:
            if self.listener is not None:
                self.listener.close()
        except Exception as exc:
            self.last_error = str(exc)
        finally:
            if destroy:
                try:
                    self.window.destroy()
                except tk.TclError:
                    pass

    def close(self):
        self._shutdown(destroy=True)
