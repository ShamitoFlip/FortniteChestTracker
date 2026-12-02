"""Bandeja por lotes: reutiliza el anotador YOLO y las propuestas de enseñanza."""
import math
from pathlib import Path
import tkinter as tk
from tkinter import ttk,messagebox
import cv2

from teach_review import SuggestedAnnotator
from yolo_annotator import AnnotationSession
from yolo_dataset import load,CLASSES,save_annotations
from auto_annotation import priority,xywh
from physical_chest import box_iou
from dataset_lock import dataset_lock
from indicator_tools import save_json
from video_dataset import discard,save_sequence
from media_paths import resolve_source_video
from frame_triage import diverse_sample,token,confirm_negatives,triage_summary


def photo(window,frame,width,height):
    scale=min(width/frame.shape[1],height/frame.shape[0])
    resized=cv2.resize(frame,(max(1,round(frame.shape[1]*scale)),max(1,round(frame.shape[0]*scale))))
    ok,png=cv2.imencode('.png',resized)
    if not ok:raise OSError('No se pudo dibujar miniatura')
    return tk.PhotoImage(master=window,data=png.tobytes(),format='png')


class VideoAnnotationSession(AnnotationSession):
    def __init__(self,root,ids,start_id):
        super().__init__(root)
        selected=set(ids)
        self.items=[i for i in self.document['images'] if i['id'] in selected]
        if not self.items:raise ValueError('No hay imágenes en este lote')
        self.index=next((n for n,i in enumerate(self.items) if i['id']==start_id),0)


class VideoAnnotator(SuggestedAnnotator):
    empty_label_hint='Sin cajas: confirma negativo en la casilla inferior'

    def __init__(self,window,root,ids,start_id,on_saved=lambda:None):
        self.negative=tk.BooleanVar(window,False);self.on_saved=on_saved
        self.proposals=[];self.saved_ok=False
        session=VideoAnnotationSession(root,ids,start_id)
        super().__init__(window,root,session=session)
        window.title('Vídeos — revisar objetos, no entrenar')
        extra=ttk.Frame(window,padding=8);extra.grid(row=3,column=0,sticky='ew')
        ttk.Button(extra,text='Usar sugerencias',command=self.accept_suggestions).pack(side='left',padx=4)
        ttk.Checkbutton(extra,text='Confirmo negativo sin objetos',variable=self.negative).pack(side='left',padx=8)
        ttk.Button(extra,text='Guardar y siguiente',command=self.save_next).pack(side='left',padx=4)
        ttk.Button(extra,text='Ver segmento / etiquetar evento',command=self.play).pack(side='left',padx=4)
        proposals_panel=ttk.Frame(window,padding=8)
        proposals_panel.grid(row=4,column=0,sticky='ew')
        self.proposal_list=tk.Listbox(proposals_panel,height=4,exportselection=False,width=60)
        self.proposal_list.pack(side='left',padx=4)
        self.proposal_list.bind('<Double-Button-1>',lambda e:self.accept_one())
        ttk.Button(proposals_panel,text='Aceptar seleccionada',command=self.accept_one).pack(side='left')
        ttk.Button(proposals_panel,text='Rechazar seleccionada',command=self.reject_one).pack(side='left')
        self._proposal_panel()
        self.status_var.set('Propuestas naranjas sin aprobar. G guarda; N/P navegan; Ctrl+Enter guarda y avanza.')
        window.bind('<Control-Return>',lambda e:self._shortcut(self.save_next))

    def _load_image(self):
        item=self.session.item
        self.proposals=[p for p in item.get('video_import',{}).get('proposals',[]) if p.get('state')!='rejected']
        self.negative.set(bool(item.get('reviewed') and not item['boxes']))
        super()._load_image()
        if hasattr(self,"proposal_list"):self._proposal_panel()

    def _proposal_panel(self):
        self.proposal_list.delete(0,'end')
        for p in self.proposals:
            self.proposal_list.insert('end',f"{CLASSES[p['box'][0]]} {p['score']:.2f} {p.get('source','visual')}")

    def _press(self,event):
        if self.mode_var.get()=='draw':
            for n,p in enumerate(self.proposals):
                x1,y1,x2,y2=self.viewport.bounds(p['box'])
                if x1<=event.x<=x2 and y1<=event.y<=y2 and not any(b[0]==p['box'][0] and box_iou(xywh(b),xywh(p['box']))>.75 for b in self.session.item['boxes']):
                    self.proposal_list.selection_clear(0,'end')
                    self.proposal_list.selection_set(n)
                    self.accept_one();return
        super()._press(event)

    def accept_one(self):
        selected=self.proposal_list.curselection()
        if not selected:return
        p=self.proposals[selected[0]];boxes=[list(b) for b in self.session.item['boxes']]
        if not any(b[0]==p['box'][0] and box_iou(xywh(b),xywh(p['box']))>.75 for b in boxes):
            self._change(boxes+[list(p['box'])])

    def reject_one(self):
        selected=self.proposal_list.curselection()
        if not selected:return
        p=self.proposals[selected[0]]
        def commit():
            with dataset_lock(self.session.root):
                doc=load(self.session.root)
                item=next(i for i in doc['images'] if i['id']==self.session.item['id'])
                if item.get('reviewed'):raise ValueError('Imagen confirmada; no se modifica')
                for q in item['video_import']['proposals']:
                    if q['box']==p['box'] and q.get('source')==p.get('source'):q['state']='rejected'
                save_json(self.session.root/'yolo_manifest.json',doc)
            self.proposals.remove(p);self._proposal_panel()
        self._apply(commit,'Propuesta rechazada; las cajas aceptadas se eliminan con Supr.')

    def _refresh_panel(self):
        super()._refresh_panel()
        source=self.session.document['sources'][self.session.item['source_id']]
        self.file_var.set(f'{source["session_id"]} · {source["split"]}\nVídeo: {Path(source.get("source", "")).name}\nt = {self.session.item.get("time",0):.2f} s')

    def save(self):
        self.saved_ok=False
        def commit():
            if self.session.item.get('video_import',{}).get('discarded'):raise ValueError('Restaura primero el ejemplo descartado en la bandeja')
            boxes=self.session.item['boxes']
            if not boxes and not self.negative.get():raise ValueError('Dibuja/acepta cajas o confirma explícitamente el negativo')
            if boxes and self.negative.get():raise ValueError('Hay cajas: desmarca negativo')
            self.session.approve();self.saved_ok=True;self.on_saved()
        self._apply(commit,'Revisión guardada. Propuestas sin aceptar no se convierten en etiquetas.')
        return self.saved_ok

    def save_next(self):
        if self.save():self.navigate(1)

    def play(self):
        open_segment(self.window,self.session.root,self.session.item)


def open_segment(parent,root,item):
    child=tk.Toplevel(parent)
    try:SegmentPlayer(child,root,item)
    except (OSError,ValueError,KeyError,cv2.error) as exc:
        if child.winfo_exists():child.destroy()
        messagebox.showerror('Segmento',str(exc),parent=parent)


class SegmentPlayer:
    """Reproducción local sin audio, con contexto y anotación temporal explícita."""
    def __init__(self,window,root,item):
        self.window,self.root,self.item=window,Path(root),item
        source=load(root)['sources'][item['source_id']]
        self.cap=cv2.VideoCapture(str(resolve_source_video(root,item['source_id'],source)))
        self.closed=False;self.job=None;self.playing=False
        self.fps=self.cap.get(cv2.CAP_PROP_FPS);self.total=int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not self.cap.isOpened() or not math.isfinite(self.fps) or self.fps<=0 or self.total<=0:
            self.close();raise ValueError('No se puede reproducir el vídeo archivado')
        self.first=max(0,item['time']-3);self.last=min(self.total/self.fps,item['time']+3)
        self.current=self.first;self.picture=None
        window.title('Segmento original — sin audio');window.geometry('1000x720');window.minsize(760,520)
        window.columnconfigure(0,weight=1);window.rowconfigure(0,weight=1)
        self.image=ttk.Label(window,anchor='center');self.image.grid(row=0,column=0,sticky='nsew')
        panel=ttk.Frame(window,padding=8);panel.grid(row=1,column=0,sticky='ew')
        self.time=tk.StringVar(window);self.event_time=tk.StringVar(window,f'{item["time"]:.3f}')
        self.kind=tk.StringVar(window,'abierto');self.subtype=tk.StringVar(window,'SIN_ESPECIFICAR')
        self.status=tk.StringVar(window,'La etiqueta temporal no crea cajas YOLO ni cambia contadores.')
        ttk.Button(panel,text='Reproducir / Pausar',command=self.toggle).grid(row=0,column=0,padx=4)
        ttk.Button(panel,text='−1s',command=lambda:self.seek(self.current-1)).grid(row=0,column=1)
        ttk.Button(panel,text='+1s',command=lambda:self.seek(self.current+1)).grid(row=0,column=2)
        ttk.Button(panel,text='Repetir',command=lambda:self.seek(self.first)).grid(row=0,column=3,padx=4)
        ttk.Label(panel,textvariable=self.time).grid(row=0,column=4,padx=8)
        ttk.Label(panel,text='Evento en segundo:').grid(row=1,column=0,pady=8)
        ttk.Entry(panel,textvariable=self.event_time,width=10).grid(row=1,column=1,columnspan=2)
        ttk.Combobox(panel,textvariable=self.kind,values=('abierto','destruido','indeterminado','negativo'),state='readonly',width=15).grid(row=1,column=3)
        ttk.Combobox(panel,textvariable=self.subtype,values=('SIN_ESPECIFICAR','DIRECTA','CONTENEDOR','SOPORTE'),state='readonly',width=18).grid(row=1,column=4)
        ttk.Button(panel,text='Guardar secuencia ±3s',command=self.save).grid(row=1,column=5,padx=8)
        ttk.Label(window,textvariable=self.status,padding=8,wraplength=950).grid(row=2,column=0,sticky='ew')
        window.protocol('WM_DELETE_WINDOW',self.close)
        window.bind('<space>',lambda e:self.toggle());self.seek(self.first)

    def draw(self,frame):
        self.picture=photo(self.window,frame,max(640,self.window.winfo_width()-20),max(360,self.window.winfo_height()-170))
        self.image.configure(image=self.picture)
        self.time.set(f'{self.current:.2f}s / {self.total/self.fps:.2f}s')

    def seek(self,at):
        self.current=min(max(self.first,at),max(self.first,self.last-1/self.fps))
        self.cap.set(cv2.CAP_PROP_POS_FRAMES,round(self.current*self.fps))
        ok,frame=self.cap.read()
        if ok:self.draw(frame)

    def toggle(self):
        self.playing=not self.playing
        if self.playing and self.job is None:self.tick()

    def tick(self):
        self.job=None
        if self.closed or not self.playing:return
        ok,frame=self.cap.read()
        self.current=(self.cap.get(cv2.CAP_PROP_POS_FRAMES)-1)/self.fps
        if not ok or self.current>=self.last:
            self.playing=False;return
        self.draw(frame)
        self.job=self.window.after(max(1,round(1000/self.fps)),self.tick)

    def save(self):
        try:
            result=save_sequence(self.root,self.item['source_id'],float(self.event_time.get()),self.kind.get(),
                subtype=None if self.subtype.get()=='SIN_ESPECIFICAR' else self.subtype.get())
            self.status.set('Secuencia manual guardada: '+str(result))
        except (OSError,ValueError,KeyError,cv2.error) as exc:messagebox.showerror('Secuencia',str(exc),parent=self.window)

    def close(self):
        if self.closed:return
        self.closed=True
        if self.job is not None:self.window.after_cancel(self.job)
        self.cap.release();self.window.destroy()


class NegativePreview:
    """No confirma nada al abrir: exige recorrer todas las páginas y declarar revisión."""
    PAGE=12

    def __init__(self,parent,root,items):
        self.root=Path(root);self.items=items;self.result=None;self.page=0;self.visited=set();self.photos=[];self.valid=True
        self.expected={i['id']:token(i) for i in items}
        self.window=tk.Toplevel(parent);self.window.title('Vista previa obligatoria de negativos')
        self.window.geometry('1140x820');self.window.transient(parent)
        self.window.columnconfigure(0,weight=1);self.window.rowconfigure(1,weight=1)
        ttk.Label(self.window,text='Examina TODAS las imágenes: un clic amplía. No se confirmarán imágenes similares ocultas. Si hay algún cofre/indicador, cancela y corrige la selección.',wraplength=1050,padding=10).grid(row=0,column=0)
        self.grid=ttk.Frame(self.window,padding=8);self.grid.grid(row=1,column=0,sticky='nsew')
        for c in range(4):self.grid.columnconfigure(c,weight=1)
        for r in range(3):self.grid.rowconfigure(r,weight=1)
        actions=ttk.Frame(self.window,padding=8);actions.grid(row=2,column=0,sticky='ew')
        ttk.Button(actions,text='Anterior',command=lambda:self.turn(-1)).pack(side='left')
        ttk.Button(actions,text='Siguiente',command=lambda:self.turn(1)).pack(side='left')
        self.info=tk.StringVar(self.window);ttk.Label(actions,textvariable=self.info).pack(side='left',padx=10)
        self.confirmed=tk.BooleanVar(self.window,False)
        ttk.Checkbutton(self.window,text='He revisado cada imagen y confirmo que NO contiene cofres ni indicadores.',variable=self.confirmed,command=self.update_button).grid(row=3,column=0,sticky='w',padx=10)
        self.commit=ttk.Button(actions,text='Confirmar negativos',command=self.accept);self.commit.pack(side='right')
        ttk.Button(actions,text='Cancelar',command=self.window.destroy).pack(side='right',padx=8)
        self.render()

    def update_button(self):
        complete=len(self.visited)==math.ceil(len(self.items)/self.PAGE)
        self.commit.configure(state='normal' if self.valid and complete and self.confirmed.get() else 'disabled')

    def render(self):
        for child in self.grid.winfo_children():child.destroy()
        self.photos=[]
        for n,item in enumerate(self.items[self.page*self.PAGE:(self.page+1)*self.PAGE]):
            frame=cv2.imread(str(self.root/item['image']))
            if frame is None:self.valid=False
            picture=photo(self.window,frame,250,165) if frame is not None else None
            self.photos.append(picture)
            ttk.Button(self.grid,image=picture,text=f'{item["id"][:22]} · {item.get("time",0):.2f}s',compound='top',command=lambda i=item:self.enlarge(i)).grid(row=n//4,column=n%4,sticky='nsew',padx=4,pady=4)
        self.visited.add(self.page)
        self.info.set(f'Página {self.page+1}/{max(1,math.ceil(len(self.items)/self.PAGE))} · vistas {len(self.visited)} · {len(self.items)} imágenes')
        self.update_button()

    def turn(self,delta):
        self.page=max(0,min(max(0,math.ceil(len(self.items)/self.PAGE)-1),self.page+delta));self.render()

    def enlarge(self,item):
        frame=cv2.imread(str(self.root/item['image']))
        if frame is None:return
        child=tk.Toplevel(self.window);child.title(item['id'])
        picture=photo(child,frame,1100,700)
        label=ttk.Label(child,image=picture);label.image=picture;label.pack()

    def accept(self):
        if not self.confirmed.get() or not self.valid or len(self.visited)!=math.ceil(len(self.items)/self.PAGE):return
        self.result=self.expected;self.window.destroy()

    def show(self):
        self.window.grab_set();self.window.wait_window();return self.result


class BatchReview:
    PAGE=12

    def __init__(self,window,root,include_all=False):
        self.window,self.root,self.include_all=window,Path(root),include_all
        self.page=0;self.selected=0;self.rows=[];self.photos=[];self.buttons=[];self.checked=set()
        window.title('Fortnite — Revisión por lotes de vídeos');window.geometry('1230x820');window.minsize(900,650)
        window.columnconfigure(0,weight=1);window.rowconfigure(1,weight=1)
        top=ttk.Frame(window,padding=10);top.grid(row=0,column=0,sticky='ew')
        self.filter=tk.StringVar(window,'Pendientes');self.status=tk.StringVar(window)
        ttk.Label(top,text='Lote:').pack(side='left')
        chooser=ttk.Combobox(top,textvariable=self.filter,values=('Pendientes','Posibles cofres','Dudosos','Posibles negativos','Inválidas','Revisadas','Descartadas','Todas'),state='readonly',width=19)
        chooser.pack(side='left',padx=8);chooser.bind('<<ComboboxSelected>>',lambda e:self.refresh(reset=True))
        for label,command in (('Actualizar',self.refresh),('Anterior página',lambda:self.turn(-1)),('Siguiente página',lambda:self.turn(1))):
            ttk.Button(top,text=label,command=command).pack(side='left',padx=4)
        self.class_filter=tk.StringVar(window,'Todas')
        self.confidence=tk.StringVar(window,'0')
        selector=ttk.Combobox(top,textvariable=self.class_filter,values=('Todas',*CLASSES),state='readonly',width=19)
        selector.pack(side='left');selector.bind('<<ComboboxSelected>>',lambda e:self.refresh(reset=True))
        ttk.Spinbox(top,textvariable=self.confidence,from_=0,to=1,increment=.1,width=5,command=lambda:self.refresh(reset=True)).pack(side='left')
        self.show_similar=tk.BooleanVar(window,False)
        ttk.Checkbutton(top,text='Ver similares',variable=self.show_similar,command=lambda:self.refresh(reset=True)).pack(side='left')
        self.grid=ttk.Frame(window,padding=8);self.grid.grid(row=1,column=0,sticky='nsew')
        for c in range(4):self.grid.columnconfigure(c,weight=1)
        for r in range(3):self.grid.rowconfigure(r,weight=1)
        bottom=ttk.Frame(window,padding=8);bottom.grid(row=2,column=0,sticky='ew')
        for label,command in (('Anotar (Enter)',self.open),('Ver segmento (Espacio)',self.play),
                              ('Descartar (Supr)',lambda:self.discard(True)),('Restaurar',lambda:self.discard(False))):
            ttk.Button(bottom,text=label,command=command).pack(side='left',padx=4)
        ttk.Button(bottom,text='Aprobar seleccionadas',command=lambda:self.approve_checked(False)).pack(side='left')
        ttk.Button(bottom,text='Negativos revisados',command=lambda:self.approve_checked(True)).pack(side='left')
        ttk.Button(bottom,text='Muestra diversa (12)',command=self.select_diverse).pack(side='left')
        ttk.Label(window,textvariable=self.status,padding=10,wraplength=1150).grid(row=3,column=0,sticky='ew')
        window.bind('<Return>',lambda e:self.open());window.bind('<space>',lambda e:self.play())
        window.bind('<Delete>',lambda e:self.discard(True))
        for key,amount in (('Left',-1),('Right',1),('Up',-4),('Down',4)):
            window.bind('<'+key+'>',lambda e,n=amount:self.move(n))
        window.bind('<Prior>',lambda e:self.turn(-1));window.bind('<Next>',lambda e:self.turn(1))
        self.refresh()

    @property
    def item(self):return self.rows[self.selected] if self.rows else None

    def refresh(self,reset=False):
        doc=load(self.root);choice=self.filter.get();self.sources=doc['sources']
        self.triage_stats=triage_summary(self.root,document=doc)
        category={'Posibles cofres':'possible_chest','Dudosos':'uncertain','Posibles negativos':'negative_candidate','Inválidas':'invalid'}.get(choice)
        self.rows=[i for i in doc['images'] if (self.include_all or 'video_import' in i) and
            (choice=='Todas' or choice=='Descartadas' and i.get('video_import',{}).get('discarded') or
             choice=='Revisadas' and i.get('reviewed') or
             (choice=='Pendientes' or category and i.get('video_import',{}).get('triage',{}).get('group','uncertain')==category) and not i.get('reviewed') and not i.get('video_import',{}).get('discarded'))]
        try:minimum=float(self.confidence.get())
        except ValueError:minimum=0
        cls=self.class_filter.get()
        if cls!='Todas' or minimum>0:
            self.rows=[i for i in self.rows if any(p.get('state')!='rejected' and p['score']>=minimum and (cls=='Todas' or CLASSES[p['box'][0]]==cls) for p in i.get('video_import',{}).get('proposals',[]))]
        self.rows=priority(self.rows,doc['images'])
        order={'possible_chest':0,'uncertain':1,'negative_candidate':2,'invalid':3}
        self.rows.sort(key=lambda i:(order.get(i.get('video_import',{}).get('triage',{}).get('group','uncertain'),1),-i.get('video_import',{}).get('triage',{}).get('quality',{}).get('hard_negative_score',0)))
        available={i['id'] for i in self.rows}
        before=len(self.rows)
        if not self.show_similar.get() and choice not in ('Descartadas','Revisadas'):
            self.rows=[i for i in self.rows if i.get('video_import',{}).get('triage',{}).get('duplicate_of') not in available or i['id'] in self.checked or i.get('reviewed')]
        self.hidden_similar=before-len(self.rows)
        if reset:self.page=0;self.selected=0
        self.selected=min(self.selected,max(0,len(self.rows)-1));self.page=self.selected//self.PAGE
        self.render()

    def render(self):
        for child in self.grid.winfo_children():child.destroy()
        self.photos=[];self.buttons=[]
        for index,item in enumerate(self.rows[self.page*self.PAGE:(self.page+1)*self.PAGE],self.page*self.PAGE):
            frame=cv2.imread(str(self.root/item['image']))
            if frame is not None:
                h,w=frame.shape[:2]
                for p in item.get('video_import',{}).get('proposals',[]):
                    if p.get('state')=='rejected':continue
                    x,y,bw,bh=xywh(p['box'])
                    cv2.rectangle(frame,(round(x*w),round(y*h)),(round((x+bw)*w),round((y+bh)*h)),(0,170,255),2)
                    cv2.putText(frame,f"{CLASSES[p['box'][0]]} {p['score']:.2f}",(round(x*w),max(15,round(y*h))),cv2.FONT_HERSHEY_SIMPLEX,.5,(0,170,255),1)
            picture=photo(self.window,frame,265,145) if frame is not None else None
            self.photos.append(picture)
            state='DESCARTADA' if item.get('video_import',{}).get('discarded') else 'REVISADA' if item.get('reviewed') else 'PENDIENTE'
            proposed=len(item.get('video_import',{}).get('proposals',[]))
            triage=item.get('video_import',{}).get('triage',{})
            group=triage.get('group','sin analizar')
            reason=item.get('video_import',{}).get('discard_reason',{}).get('reason','')
            name=Path(self.sources[item['source_id']].get('source','')).name
            if len(name)>28:name=name[:25]+'…'
            button=tk.Button(self.grid,image=picture,text=f'{name}\n{index+1} · {item.get("time",0):.2f}s · {state}\n{group} · {proposed} propuestas\n{reason or item["id"][:20]}',
                compound='top',background='#d6f0e5' if index==self.selected else '#f0f2f4',relief='solid',borderwidth=2 if index==self.selected else 1,
                command=lambda n=index:self.select(n))
            button.grid(row=(index%self.PAGE)//4,column=index%4,sticky='nsew',padx=4,pady=4)
            button.bind('<Control-Button-1>',lambda e,n=index:self.toggle_checked(n))
            if item['id'] in self.checked:button.configure(background='#ffdc99')
            button.bind('<Double-Button-1>',lambda e,n=index:self.open(n))
            self.buttons.append(button)
        self._update_selection()

    def _update_selection(self):
        # Seleccionar no cambia píxeles: conservar miniaturas y actualizar solo estilos.
        for offset,button in enumerate(self.buttons):
            index=self.page*self.PAGE+offset
            checked=self.rows[index]['id'] in self.checked
            button.configure(background='#ffdc99' if checked else '#d6f0e5' if index==self.selected else '#f0f2f4',
                             borderwidth=2 if index==self.selected else 1)
        stats=self.triage_stats
        self.status.set(f'{len(self.rows)} imágenes · Página {self.page+1}/{max(1,math.ceil(len(self.rows)/self.PAGE))} · {self.hidden_similar} similares agrupadas · {len(self.checked)} seleccionadas. Ctrl+clic: selección múltiple. Grupos pendientes: {stats["groups_pending"]}. Negativos confirmados: {stats["negatives_confirmed"]}; descartes reversibles: {stats["discarded_reversible"]}.')

    def select_diverse(self):
        doc=load(self.root)
        self.checked={i['id'] for i in diverse_sample(doc['images'],12)}
        self.filter.set('Posibles negativos');self.class_filter.set('Todas');self.confidence.set('0');self.refresh(reset=True)

    def preview_negatives(self,items):
        return NegativePreview(self.window,self.root,items).show()

    def toggle_checked(self,index):
        key=self.rows[index]['id']
        if key in self.checked:self.checked.remove(key)
        else:self.checked.add(key)
        self._update_selection();return 'break'

    def approve_checked(self,negative):
        ids=set(self.checked)
        if not ids:return
        if negative:
            try:
                items=[i for i in load(self.root)['images'] if i['id'] in ids]
                if len(items)!=len(ids):raise ValueError('El lote cambió')
                if any(i.get('reviewed') or i.get('boxes') or i.get('video_import',{}).get('discarded') or i.get('video_import',{}).get('triage',{}).get('group','negative_candidate')!='negative_candidate' for i in items):raise ValueError('Selecciona candidatos negativos sin cajas; los dudosos requieren revisión individual')
                expected=self.preview_negatives(items)
                if expected is None:return
                confirm_negatives(self.root,expected,preview_confirmed=True)
                self.checked.clear();self.refresh()
            except (OSError,ValueError,KeyError) as exc:messagebox.showerror('Negativos',str(exc),parent=self.window)
            return
        if not messagebox.askyesno('Confirmar revision',f'Revisaste TODOS los objetos en {len(ids)} imagenes? '+('Se guardaran como negativos.' if negative else 'Se aceptaran TODAS sus propuestas no rechazadas, incluso fuera del filtro.'),parent=self.window):return
        try:
            doc=load(self.root)
            for item in doc['images']:
                if item['id'] not in ids or item.get('reviewed') or item.get('video_import',{}).get('discarded'):continue
                if negative:
                    if item['boxes']:raise ValueError('Elimina primero las cajas de los negativos')
                    boxes=[]
                else:
                    boxes=[list(b) for b in item['boxes']]
                    for p in item.get('video_import',{}).get('proposals',[]):
                        if p.get('state')=='rejected':continue
                        if not any(b[0]==p['box'][0] and box_iou(xywh(b),xywh(p['box']))>.75 for b in boxes):boxes.append(list(p['box']))
                    if not boxes:continue
                save_annotations(self.root,doc,item,boxes,True)
            self.checked.clear();self.refresh()
        except (OSError,ValueError) as exc:messagebox.showerror('Revision',str(exc),parent=self.window)

    def select(self,index):
        previous_page=self.page
        self.selected=index;self.page=index//self.PAGE
        if self.page!=previous_page:self.render()
        else:self._update_selection()

    def move(self,amount):
        if self.rows:self.select(min(len(self.rows)-1,max(0,self.selected+amount)))

    def turn(self,amount):
        if self.rows:self.select(min(len(self.rows)-1,max(0,(self.page+amount)*self.PAGE)))

    def open(self,index=None):
        if index is not None:self.select(index)
        if not self.item:return
        if self.item.get('video_import',{}).get('discarded'):
            messagebox.showinfo('Ejemplo descartado','Pulsa Restaurar antes de editar.',parent=self.window);return
        child=tk.Toplevel(self.window)
        try:VideoAnnotator(child,self.root,[i['id'] for i in self.rows],self.item['id'],self.refresh)
        except (OSError,ValueError) as exc:child.destroy();messagebox.showerror('Revisión',str(exc),parent=self.window)

    def play(self):
        if not self.item:return
        open_segment(self.window,self.root,self.item)

    def discard(self,value):
        if not self.item:return
        try:discard(self.root,self.item['id'],value);self.refresh()
        except (OSError,ValueError) as exc:messagebox.showerror('Descartar',str(exc),parent=self.window)


def run_review(root,include_all=False):
    window=tk.Tk()
    try:
        BatchReview(window,root,include_all);window.mainloop()
    finally:
        try:window.destroy()
        except tk.TclError:pass
