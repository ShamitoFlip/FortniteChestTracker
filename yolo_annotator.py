"""Interfaz Tk para cajas YOLO: imagen sin instrucciones superpuestas.

Las coordenadas se calculan siempre sobre la imagen original, independientemente
del zoom, el desplazamiento o el tamaño de la ventana. Tkinter forma parte de Python.
"""
from collections import defaultdict
from pathlib import Path
import math
import tkinter as tk
from tkinter import ttk, messagebox

import cv2
import numpy as np

from yolo_dataset import load, save_annotations

CLASS_LABELS = ('Cofre cerrado', 'Cofre abierto', 'Indicador de sonido de cofre', 'Cofre resaltado')
COLORS = ('#42d99b', '#5eb5ff', '#f5cb5c', '#e7a1ff')


class Viewport:
    """Transformación reversible entre píxeles originales y coordenadas del lienzo."""
    def __init__(self, width, height):
        if min(width, height) <= 0:
            raise ValueError('La imagen debe tener dimensiones positivas')
        self.image_width, self.image_height = width, height
        self.width = self.height = 1
        self.zoom = 1.
        self.x = self.y = 0.
        self.fit()

    @property
    def scale(self):
        return min(self.width / self.image_width, self.height / self.image_height) * self.zoom

    def fit(self):
        self.zoom = 1.
        self._clamp()

    def _clamp(self):
        w, h = self.image_width * self.scale, self.image_height * self.scale
        self.x = (self.width-w)/2 if w <= self.width else max(self.width-w, min(0., self.x))
        self.y = (self.height-h)/2 if h <= self.height else max(self.height-h, min(0., self.y))

    def resize(self, width, height):
        center = self.to_image(self.width/2, self.height/2, clip=True)
        self.width, self.height = max(1, width), max(1, height)
        self.x = self.width/2 - center[0]*self.scale
        self.y = self.height/2 - center[1]*self.scale
        self._clamp()

    def to_image(self, x, y, clip=False):
        px, py = (x-self.x)/self.scale, (y-self.y)/self.scale
        if not clip and not (0 <= px <= self.image_width and 0 <= py <= self.image_height):
            return None
        return (max(0., min(self.image_width, px)), max(0., min(self.image_height, py)))

    def to_canvas(self, x, y):
        return self.x + x*self.scale, self.y + y*self.scale

    def zoom_at(self, x, y, factor):
        if not math.isfinite(factor) or factor <= 0:
            raise ValueError('Factor de zoom inválido')
        anchor = self.to_image(x, y, clip=True)
        self.zoom = max(1., min(32., self.zoom*factor))
        self.x, self.y = x-anchor[0]*self.scale, y-anchor[1]*self.scale
        self._clamp()

    def pan(self, dx, dy):
        self.x += dx
        self.y += dy
        self._clamp()

    def box(self, start, end, cls):
        """Caja normalizada; recortar al borde incluso si el ratón sale del lienzo."""
        a, b = self.to_image(*start, clip=True), self.to_image(*end, clip=True)
        left, right = sorted((a[0], b[0]))
        top, bottom = sorted((a[1], b[1]))
        if right-left < 3 or bottom-top < 3:
            return None
        return [cls, (left+right)/2/self.image_width, (top+bottom)/2/self.image_height,
                (right-left)/self.image_width, (bottom-top)/self.image_height]

    def bounds(self, box):
        _, cx, cy, w, h = box
        return (*self.to_canvas((cx-w/2)*self.image_width, (cy-h/2)*self.image_height),
                *self.to_canvas((cx+w/2)*self.image_width, (cy+h/2)*self.image_height))


class AnnotationSession:
    """Conserva el manifiesto existente y usa el mismo escritor de etiquetas YOLO."""
    def __init__(self, root, start=0):
        self.root = Path(root)
        self.document = load(self.root)
        self.items = self.document['images']
        if not self.items:
            raise ValueError('Extrae primero fotogramas')
        self.index = max(0, min(start, len(self.items)-1))
        self.history = defaultdict(list)

    @property
    def item(self):
        return self.items[self.index]

    @property
    def progress(self):
        return {'total': len(self.items), 'reviewed': sum(bool(i.get('reviewed')) for i in self.items),
                'labeled': sum(bool(i.get('boxes')) for i in self.items)}

    def change(self, boxes):
        previous = [list(box) for box in self.item['boxes']]
        save_annotations(self.root, self.document, self.item, boxes, False)
        self.history[self.item['id']].append(previous)

    def approve(self):
        save_annotations(self.root, self.document, self.item, self.item['boxes'], True)

    def undo(self):
        stack = self.history[self.item['id']]
        if stack:
            save_annotations(self.root, self.document, self.item, stack[-1], False)
            stack.pop()


class AnnotatorWindow:
    empty_label_hint = 'Sin cajas + Guardar = negativo revisado'

    def __init__(self, window, root, start=0, session=None):
        self.window = window
        self.session = session if session is not None else AnnotationSession(root, start)
        self.frame = self.photo = self.viewport = None
        self.render_job = None
        self.closed = False
        self.drawing = self.panning = None
        self.drag_class = 0
        self.selected = None
        self.class_var = tk.IntVar(window, 0)
        self.mode_var = tk.StringVar(window, 'draw')
        self.status_var = tk.StringVar(window, 'Listo. Dibuja una caja o selecciona una clase.')
        self.zoom_var = tk.StringVar(window)
        self.progress_var = tk.StringVar(window)
        self.count_var = tk.StringVar(window)
        self.position_var = tk.StringVar(window)
        self.review_var = tk.StringVar(window)
        self.file_var = tk.StringVar(window)
        self._build()
        self._bindings()
        self._load_image()
        self.window.protocol('WM_DELETE_WINDOW', self.close)

    def _build(self):
        w = self.window
        w.title('Fortnite Chest Tracker — Etiquetado YOLO')
        width, height = min(1450, w.winfo_screenwidth()-80), min(900, w.winfo_screenheight()-110)
        w.geometry(f'{max(900,width)}x{max(620,height)}')
        w.minsize(min(1000,width), min(700,height))
        w.resizable(True, True)
        style = ttk.Style(w)
        if 'clam' in style.theme_names():
            style.theme_use('clam')
        style.configure('TButton', padding=(9, 7))
        style.configure('TLabel', font=('Segoe UI', 10))
        style.configure('Title.TLabel', font=('Segoe UI', 12, 'bold'))
        style.configure('Save.TButton', foreground='white', background='#246d58', font=('Segoe UI', 10, 'bold'))
        style.map('Save.TButton', background=[('active', '#185443')])
        w.columnconfigure(0, weight=1)
        w.rowconfigure(1, weight=1)
        toolbar = ttk.Frame(w, padding=(10, 8))
        toolbar.grid(row=0, column=0, sticky='ew')
        self.previous_button = ttk.Button(toolbar, text='← Anterior', command=lambda: self.navigate(-1))
        self.previous_button.pack(side='left', padx=(0, 5))
        self.next_button = ttk.Button(toolbar, text='Siguiente →', command=lambda: self.navigate(1))
        self.next_button.pack(side='left', padx=(0, 12))
        ttk.Button(toolbar, text='Guardar y revisar', style='Save.TButton', command=self.save).pack(side='left')
        ttk.Separator(toolbar, orient='vertical').pack(side='left', fill='y', padx=12)
        ttk.Button(toolbar, text='Ajustar (0)', command=self.fit).pack(side='left')
        ttk.Label(toolbar, textvariable=self.zoom_var, width=20, anchor='center').pack(side='left', padx=8)
        ttk.Button(toolbar, text='Maximizar / restaurar', command=self.maximize).pack(side='right')
        body = ttk.Frame(w)
        body.grid(row=1, column=0, sticky='nsew')
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(body, background='#111820', highlightthickness=0, cursor='crosshair')
        self.canvas.grid(row=0, column=0, sticky='nsew')
        side = ttk.Frame(body, padding=14, width=320)
        side.grid(row=0, column=1, sticky='ns')
        side.grid_propagate(False)
        side.columnconfigure(0, weight=1)
        side.rowconfigure(7, weight=1)
        ttk.Label(side, textvariable=self.position_var, style='Title.TLabel').grid(row=0, column=0, sticky='w')
        ttk.Label(side, textvariable=self.progress_var).grid(row=1, column=0, sticky='w', pady=(8, 2))
        self.progress_bar = ttk.Progressbar(side, maximum=len(self.session.items))
        self.progress_bar.grid(row=2, column=0, sticky='ew')
        ttk.Label(side, textvariable=self.count_var).grid(row=3, column=0, sticky='w', pady=(3, 10))
        classes = ttk.LabelFrame(side, text='Clase activa · teclas 1–4', padding=(8, 5))
        classes.grid(row=4, column=0, sticky='ew')
        for cls, name in enumerate(CLASS_LABELS):
            radio = ttk.Radiobutton(classes, text=f'{cls+1}  {name}', value=cls, variable=self.class_var,
                                    command=self._cancel_gesture)
            radio.grid(row=cls, column=0, sticky='w', pady=5)
            tk.Label(classes, background=COLORS[cls], width=2).grid(row=cls, column=1, padx=(4, 0))
        modes = ttk.Frame(side)
        modes.grid(row=5, column=0, sticky='ew', pady=10)
        for mode, text in (('draw', 'Dibujar'), ('pan', 'Mover imagen')):
            ttk.Radiobutton(modes, text=text, value=mode, variable=self.mode_var,
                            command=self._change_mode).pack(side='left', padx=(0, 12))
        ttk.Label(side, text='Cajas de esta imagen', style='Title.TLabel').grid(row=6, column=0, sticky='w')
        listing = ttk.Frame(side)
        listing.grid(row=7, column=0, sticky='nsew', pady=5)
        listing.columnconfigure(0, weight=1)
        listing.rowconfigure(0, weight=1)
        self.box_list = tk.Listbox(listing, height=4, exportselection=False, font=('Segoe UI', 10),
                                  relief='flat', highlightthickness=1, selectbackground='#246d58')
        self.box_list.grid(row=0, column=0, sticky='nsew')
        scroll = ttk.Scrollbar(listing, orient='vertical', command=self.box_list.yview)
        scroll.grid(row=0, column=1, sticky='ns')
        self.box_list.configure(yscrollcommand=scroll.set)
        actions = ttk.Frame(side)
        actions.grid(row=8, column=0, sticky='ew', pady=(0, 6))
        actions.columnconfigure((0, 1), weight=1)
        ttk.Button(actions, text='Eliminar (Supr)', command=self.delete_selected).grid(row=0, column=0, sticky='ew', padx=(0, 3))
        ttk.Button(actions, text='Deshacer', command=self.undo).grid(row=0, column=1, sticky='ew')
        ttk.Button(actions, text='Aplicar clase activa', command=self.relabel).grid(row=1, column=0, sticky='ew', padx=(0, 3), pady=(4, 0))
        ttk.Button(actions, text='Limpiar cajas (C)', command=self.clear).grid(row=1, column=1, sticky='ew', pady=(4, 0))
        ttk.Label(side, textvariable=self.review_var).grid(row=9, column=0, sticky='w', pady=(4, 2))
        ttk.Label(side, textvariable=self.file_var, wraplength=285, foreground='#506070').grid(row=10, column=0, sticky='w', pady=(0, 8))
        ttk.Label(side, justify='left', foreground='#506070', text=(
            'Arrastrar: dibujar caja\nRueda: zoom sobre el cursor\nBotón derecho/central: desplazar\n'
            'N/P: navegar · G/Ctrl+S: revisar\nCtrl+Z: deshacer · U: quitar última\nEsc: cancelar dibujo · Q: salir\n'
            + self.empty_label_hint)).grid(row=11, column=0, sticky='w')
        ttk.Label(w, textvariable=self.status_var, padding=(10, 6), anchor='w').grid(row=2, column=0, sticky='ew')

    def _bindings(self):
        self.canvas.bind('<Configure>', self._resize)
        self.canvas.bind('<MouseWheel>', self._wheel)
        self.canvas.bind('<Button-4>', lambda e: self._wheel(e, 1))
        self.canvas.bind('<Button-5>', lambda e: self._wheel(e, -1))
        self.canvas.bind('<ButtonPress-1>', self._press)
        self.canvas.bind('<B1-Motion>', self._drag)
        self.canvas.bind('<ButtonRelease-1>', self._release)
        for button in (2, 3):
            self.canvas.bind(f'<ButtonPress-{button}>', self._pan_start)
            self.canvas.bind(f'<B{button}-Motion>', self._pan_move)
            self.canvas.bind(f'<ButtonRelease-{button}>', self._pan_end)
        self.box_list.bind('<<ListboxSelect>>', self._select_box)
        self.window.bind('<KeyPress>', self._key)
        self.window.bind('<Control-s>', lambda e: self._shortcut(self.save))
        self.window.bind('<Control-S>', lambda e: self._shortcut(self.save))
        self.window.bind('<Control-z>', lambda e: self._shortcut(self.undo))
        self.window.bind('<Control-Z>', lambda e: self._shortcut(self.undo))

    @staticmethod
    def _shortcut(action):
        action()
        return 'break'

    def _key(self, event):
        if event.state & 4:  # Ctrl: no activar también los atajos sin modificadores.
            return
        key = event.keysym.lower()
        actions = {'n': lambda: self.navigate(1), 'p': lambda: self.navigate(-1), 'g': self.save,
                   'u': self.remove_last, 'c': self.clear, '0': self.fit, 'delete': self.delete_selected,
                   'escape': self._cancel_gesture, 'q': self.close}
        if key in ('1', '2', '3', '4'):
            self.class_var.set(int(key)-1)
            self._cancel_gesture()
            return 'break'
        if key in actions:
            return self._shortcut(actions[key])

    def _load_image(self):
        frame = cv2.imread(str(self.session.root/self.session.item['image']))
        if frame is None:
            raise ValueError('Imagen ilegible: '+self.session.item['image'])
        self.frame = frame
        self.viewport = Viewport(frame.shape[1], frame.shape[0])
        self.viewport.resize(self.canvas.winfo_width(), self.canvas.winfo_height())
        self.selected = None
        self._refresh_panel()
        self._schedule_render()

    def _refresh_panel(self):
        progress = self.session.progress
        self.position_var.set(f'Imagen {self.session.index+1} de {progress["total"]}')
        self.progress_var.set(f'Revisadas: {progress["reviewed"]} / {progress["total"]}')
        self.progress_bar['value'] = progress['reviewed']
        self.count_var.set(f'Con cajas: {progress["labeled"]} / {progress["total"]} · Pendientes: {progress["total"]-progress["reviewed"]}')
        self.review_var.set('✓ Revisión guardada' if self.session.item.get('reviewed') else 'Borrador · pendiente de revisión')
        self.file_var.set(f'{self.session.item["id"][-22:]}\nt = {self.session.item.get("time", 0):.2f} s')
        self.previous_button.configure(state='normal' if self.session.index else 'disabled')
        self.next_button.configure(state='normal' if self.session.index<len(self.session.items)-1 else 'disabled')
        self.box_list.delete(0, 'end')
        for index, (cls, _, _, width, height) in enumerate(self.session.item['boxes']):
            self.box_list.insert('end', f'{index+1}. {CLASS_LABELS[cls]} · {round(width*self.frame.shape[1])}×{round(height*self.frame.shape[0])}')
        if self.selected is not None and self.selected < self.box_list.size():
            self.box_list.selection_set(self.selected)
        else:
            self.selected = None

    def _schedule_render(self):
        if self.render_job is not None:
            self.window.after_cancel(self.render_job)
        self.render_job = self.window.after(16, self._render)

    def _render(self):
        self.render_job = None
        if self.closed or self.frame is None:
            return
        view = self.viewport
        # Renderizar solo el lienzo visible: el zoom no crea imágenes gigantes.
        matrix = np.array([[view.scale, 0, view.x], [0, view.scale, view.y]], dtype=np.float64)
        pixels = cv2.warpAffine(self.frame, matrix, (view.width, view.height),
                                flags=cv2.INTER_LINEAR, borderValue=(32, 24, 17))
        ok, png = cv2.imencode('.png', pixels, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        if not ok:
            raise RuntimeError('No se pudo dibujar la imagen')
        self.photo = tk.PhotoImage(master=self.window, data=png.tobytes(), format='png')
        self.canvas.delete('image')
        self.canvas.create_image(0, 0, anchor='nw', image=self.photo, tags='image')
        self.canvas.tag_lower('image')
        self.zoom_var.set(f'{view.scale*100:.0f}% · {view.zoom:.1f}× ajuste')
        self._draw_boxes()

    def _draw_boxes(self):
        self.canvas.delete('boxes')
        for index, box in enumerate(self.session.item['boxes']):
            self.canvas.create_rectangle(*self.viewport.bounds(box), outline=COLORS[box[0]],
                                         width=3 if index==self.selected else 2, tags='boxes')

    def _resize(self, event):
        if self.viewport is not None:
            self._cancel_gesture()
            self.viewport.resize(event.width, event.height)
            self._schedule_render()

    def _wheel(self, event, direction=None):
        direction = direction if direction is not None else (event.delta/120 if event.delta else 0)
        self._cancel_gesture()
        self.viewport.zoom_at(event.x, event.y, 1.2**max(-4, min(4, direction)))
        self._schedule_render()
        return 'break'

    def _press(self, event):
        self._cancel_gesture()
        self.canvas.focus_set()
        if self.mode_var.get()=='pan':
            self._pan_start(event)
        elif self.viewport.to_image(event.x, event.y) is not None:
            self.drawing = (event.x, event.y)
            self.drag_class = self.class_var.get()

    def _drag(self, event):
        if self.panning is not None:
            self._pan_move(event)
        elif self.drawing is not None:
            self.canvas.delete('draft')
            self.canvas.create_rectangle(*self.drawing, event.x, event.y,
                                         outline=COLORS[self.drag_class], width=2, dash=(6, 3), tags='draft')

    def _release(self, event):
        if self.panning is not None:
            self._pan_end(event)
            return
        if self.drawing is not None:
            box = self.viewport.box(self.drawing, (event.x, event.y), self.drag_class)
            self._cancel_gesture()
            if box is not None:
                self._change(self.session.item['boxes']+[box])

    def _pan_start(self, event):
        self._cancel_gesture()
        self.panning = (event.x, event.y)
        self.canvas.configure(cursor='fleur')

    def _pan_move(self, event):
        if self.panning is not None:
            self.viewport.pan(event.x-self.panning[0], event.y-self.panning[1])
            self.panning = (event.x, event.y)
            self._schedule_render()

    def _pan_end(self, event):
        self.panning = None
        self._change_mode()

    def _cancel_gesture(self):
        self.drawing = self.panning = None
        self.canvas.delete('draft')
        self.canvas.configure(cursor='fleur' if self.mode_var.get()=='pan' else 'crosshair')

    def _change_mode(self):
        self._cancel_gesture()

    def _select_box(self, event):
        selected = self.box_list.curselection()
        self.selected = selected[0] if selected else None
        self._draw_boxes()

    def _apply(self, action, message):
        self._cancel_gesture()
        try:
            action()
        except (OSError, ValueError) as exc:
            self.status_var.set('No se pudo guardar: '+str(exc))
            messagebox.showerror('Error de guardado', str(exc), parent=self.window)
            return
        self._refresh_panel()
        self._draw_boxes()
        self.status_var.set(message)

    def _change(self, boxes):
        self._apply(lambda: self.session.change(boxes), 'Borrador guardado en YOLO. Usa Guardar y revisar cuando hayas terminado.')

    def save(self):
        self._apply(self.session.approve, 'Etiquetas YOLO y revisión guardadas.')

    def undo(self):
        if self.session.history[self.session.item['id']]:
            self._apply(self.session.undo, 'Cambio deshecho y borrador guardado.')

    def delete_selected(self):
        if self.selected is not None:
            self._change([list(b) for i, b in enumerate(self.session.item['boxes']) if i!=self.selected])

    def remove_last(self):
        if self.session.item['boxes']:
            self._change([list(b) for b in self.session.item['boxes'][:-1]])

    def clear(self):
        if self.session.item['boxes']:
            self._change([])

    def relabel(self):
        if self.selected is not None:
            boxes = [list(b) for b in self.session.item['boxes']]
            boxes[self.selected][0] = self.class_var.get()
            self._change(boxes)

    def navigate(self, step):
        self._cancel_gesture()
        old = self.session.index
        self.session.index = max(0, min(len(self.session.items)-1, old+step))
        if self.session.index==old:
            return
        try:
            self._load_image()
        except ValueError as exc:
            self.session.index = old
            messagebox.showerror('Error de imagen', str(exc), parent=self.window)
        self.status_var.set('Los cambios se guardan como borrador. Guardar y revisar aprueba la imagen actual.')

    def fit(self):
        self._cancel_gesture()
        self.viewport.fit()
        self._schedule_render()

    def maximize(self):
        self.window.state('normal' if self.window.state()=='zoomed' else 'zoomed')

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.render_job is not None:
            self.window.after_cancel(self.render_job)
            self.render_job = None
        self.window.destroy()


def run_annotator(root, start=0):
    try:
        window = tk.Tk()
    except tk.TclError as exc:
        raise RuntimeError('No se pudo abrir Tkinter: ejecuta annotate en una sesión gráfica de Windows.') from exc
    try:
        app = AnnotatorWindow(window, root, start)
        try:
            window.mainloop()
        except KeyboardInterrupt:
            app.close()
    finally:
        try:
            if window.winfo_exists():
                window.destroy()
        except tk.TclError:
            pass
