"""Bandeja de enseñanza y revisión voluntaria con el anotador Tk existente."""
from datetime import datetime
import tkinter as tk
from tkinter import ttk,messagebox

from live_teaching import TeachingStore,annotation_digest
from yolo_annotator import AnnotatorWindow
from yolo_dataset import CLASSES,load
from physical_chest import box_iou


def xywh(box):
    _,cx,cy,w,h=box
    return cx-w/2,cy-h/2,w,h


class SuggestedAnnotator(AnnotatorWindow):
    """Propuestas editables compartidas por enseñanza en vivo y revisión de vídeos."""
    def _draw_boxes(self):
        super()._draw_boxes()
        self.canvas.delete('proposals')
        for proposal in self.proposals:
            box=proposal['box']
            if not any(b[0]==box[0] and box_iou(xywh(b),xywh(box))>.9 for b in self.session.item['boxes']):
                self.canvas.create_rectangle(*self.viewport.bounds(box),outline='#ffad42',width=2,dash=(5,5),tags='proposals')

    def accept_suggestions(self):
        boxes=[list(b) for b in self.session.item['boxes']]
        for p in self.proposals:
            box=p['box']
            if not any(b[0]==box[0] and box_iou(xywh(b),xywh(box))>.9 for b in boxes):boxes.append(list(box))
        if boxes!=self.session.item['boxes']:self._change(boxes)
        self.status_var.set('Propuestas aceptadas como borrador. Corrige y revisa TODOS los objetivos antes de guardar.')


class TeachingAnnotator(SuggestedAnnotator):
    empty_label_hint = 'Sin cajas: confirma negativo en la casilla inferior'

    def _refresh_panel(self):
        super()._refresh_panel()
        created=datetime.fromisoformat(self.requests[0]['created_at']).astimezone()
        self.file_var.set(f'Capturada: {created:%d/%m/%Y %H:%M:%S %z}\n{self.session.item["id"][-16:]}')

    def __init__(self,window,store,image_id,group_id,on_saved=lambda:None):
        self.store,self.image_id,self.group_id=store,image_id,group_id
        stage,self.requests,self.proposals,self.expected_digest=store.review(image_id,group_id)
        self.on_saved=on_saved
        super().__init__(window,stage)
        window.title('Enseñanza — confirmar cajas, no entrenar')
        actions=list(dict.fromkeys(r['action'] for r in self.requests))
        first=next((a for a in actions if a in CLASSES),None)
        if first:self.class_var.set(CLASSES.index(first))
        self.negative=tk.BooleanVar(window,False)
        self.keep_similar=tk.BooleanVar(window,False)
        self.subtype=tk.StringVar(window,'SIN_ESPECIFICAR')
        extra=ttk.Frame(window,padding=8);extra.grid(row=3,column=0,sticky='ew')
        ttk.Label(extra,text='Solicitado: '+', '.join(actions)).grid(row=0,column=0,columnspan=4,sticky='w')
        ttk.Checkbutton(extra,text='Confirmo imagen negativa (sin objetivos)',variable=self.negative).grid(row=1,column=0,sticky='w')
        ttk.Checkbutton(extra,text='Conservar similar: aporta objetos/variación válidos',variable=self.keep_similar).grid(row=1,column=1,columnspan=3,sticky='w')
        ttk.Button(extra,text='Usar sugerencias visibles',command=self.accept_suggestions).grid(row=2,column=0,sticky='w',pady=4)
        event_button=ttk.Button(extra,text='Confirmar evento F10',command=self.confirm_event)
        event_button.grid(row=2,column=1,padx=5)
        if 'destruction_event' not in actions:event_button.configure(state='disabled')
        ttk.Combobox(extra,textvariable=self.subtype,values=('SIN_ESPECIFICAR','DIRECTA','CONTENEDOR','SOPORTE'),state='readonly',width=18).grid(row=2,column=2)
        ttk.Button(extra,text='Descartar pendiente',command=self.discard).grid(row=2,column=3,padx=5)
        self.status_var.set('Naranja discontinuo = propuesta sin aprobar. Revisa TODOS los objetivos antes de Guardar.')

    def save(self):
        def commit():
            item=self.session.item
            self.store.approve(self.image_id,self.group_id,item['boxes'],self.expected_digest,
                               self.negative.get(),self.keep_similar.get())
            current=next(i for i in load(self.store.dataset)['images'] if i['id']==item['id'])
            self.expected_digest=annotation_digest(current)
            self.session.approve()
            self.on_saved()
        self._apply(commit,'Ejemplo confirmado e integrado en el dataset. No se inició entrenamiento.')

    def confirm_event(self):
        def commit():
            self.store.approve_event(self.image_id,self.group_id,None if self.subtype.get()=='SIN_ESPECIFICAR' else self.subtype.get())
            self.on_saved()
        self._apply(commit,'Evento de destrucción manual guardado. No es una clase YOLO ni incrementa contadores.')

    def discard(self):
        self.store.discard(self.image_id,self.group_id)
        self.on_saved();self.close()


def review_pending(dataset):
    store=TeachingStore(dataset)
    window=tk.Tk();window.title('Fortnite Chest Tracker — Bandeja de Enseñanza')
    window.geometry('820x430');window.minsize(650,320)
    window.columnconfigure(0,weight=1);window.rowconfigure(1,weight=1)
    status=tk.StringVar(window)
    ttk.Label(window,text='Capturas pendientes · revisa cuando termines de jugar',font=('Segoe UI',12,'bold'),padding=12).grid(row=0,column=0,sticky='w')
    listing=tk.Listbox(window,font=('Segoe UI',10),exportselection=False)
    listing.grid(row=1,column=0,sticky='nsew',padx=12,pady=4)
    rows=[]
    def refresh():
        rows[:]=store.pending();listing.delete(0,'end')
        for row in rows:
            requests=store.requests(row['id'],row['group_id'])
            actions=', '.join(dict.fromkeys(r['action'] for r in requests if r['state']=='pending'))
            listing.insert('end',f'{row["id"][:10]} · {row["marks"]} marcas · {actions} · {row["group_id"]}')
        status.set(f'{len(rows)} imágenes pendientes. Las capturas idénticas comparten imagen; no se pierden marcas de objetos.')
    def open_selected(event=None):
        chosen=listing.curselection()
        if not chosen:return
        row=rows[chosen[0]]
        child=tk.Toplevel(window)
        try:TeachingAnnotator(child,store,row['id'],row['group_id'],refresh)
        except (OSError,ValueError) as exc:
            child.destroy();messagebox.showerror('No se pudo revisar',str(exc),parent=window)
    def undo():
        try:
            result=store.undo();refresh();status.set('Última marca deshecha: '+str(result or 'ninguna'))
        except (OSError,ValueError) as exc:messagebox.showerror('No se pudo deshacer',str(exc),parent=window)
    buttons=ttk.Frame(window,padding=10);buttons.grid(row=2,column=0,sticky='ew')
    for text,action in (('Revisar captura',open_selected),('Actualizar',refresh),('Deshacer última marca',undo),('Cerrar',window.destroy)):
        ttk.Button(buttons,text=text,command=action).pack(side='left',padx=4)
    ttk.Label(window,textvariable=status,padding=10,wraplength=790).grid(row=3,column=0,sticky='ew')
    listing.bind('<Double-Button-1>',open_selected)
    refresh()
    try:window.mainloop()
    finally:
        try:window.destroy()
        except tk.TclError:pass
