"""Fusión conservadora. Ninguna desaparición genera eventos de destrucción."""
from collections import deque
from dataclasses import asdict, replace
import json
import copy

from chest_indicator import ChestIndicatorDetector, INDICATOR_ROI
from visual_detector import VisualDetector
from physical_chest import PhysicalChestDetector,PHYSICAL_ROI
from detector import ChestEvent
from hud_rules import Candidate
from hud_rules import reward_signal
from destruction_detector import DestructionVision
from chest_indicator import load_templates


class HybridStateMachine:
    def __init__(self, loss_seconds=1.0):
        self.loss_seconds = loss_seconds
        self.cases = {}
        self.used_tracks = set()
        self.openings = deque(maxlen=30)
        self.changes = []
        self.last_observation = None

    def _state(self, case, state, reason, timestamp, **extra):
        changed = case.get('state') != state or case.get('reason') != reason or any(case.get(k)!=v for k,v in extra.items())
        case.update(state=state, reason=reason, updated=timestamp, **extra)
        if changed:
            self.changes.append(copy.deepcopy(case))

    def observe(self, observation):
        self.changes = []
        self.last_observation = observation
        timestamp = observation['timestamp']
        tracks = observation['tracks']
        stable = [t for t in tracks if t['stable']]
        for track in tracks:
            if not track['stable']:
                case = self.cases.setdefault(track['id'], {'track_id':track['id'], 'state':'nuevo',
                    'first_seen':track['first_seen'],'damage_times':[], 'additional':[], 'proposed_kind':None})
                self._state(case,'indeterminado' if not track['visible'] else 'observado',
                            'Indicador sin estabilidad temporal suficiente; no confirma eventos',timestamp)
        for track in stable:
            case = self.cases.setdefault(track['id'], {'track_id':track['id'], 'state':'nuevo',
                'first_seen':track['first_seen'],'damage_times':[], 'additional':[], 'proposed_kind':None})
            case['box'] = track['box']
            case['last_seen'] = track['last_seen']
            case['uncertain'] = track['uncertain'] or observation['camera_motion']
            # Sin localización de daño entrenada, solo asociar cuando hay una pista única.
            if len(stable)==1:
                kinds = {signal['kind'] for signal in observation['signals']}
                if kinds & {'impact','breakage'}:
                    case['damage_times'].append(timestamp)
                    case['damage_times'] = case['damage_times'][-20:]
                for kind in kinds & {'breakage','loot'}:
                    case['additional'].append((timestamp,kind))
                case['additional'] = case['additional'][-20:]
            if case['state']=='confirmado':
                continue
            if track['visible']:
                self._state(case,'visible','Símbolo de cofre estable; distancia física desconocida',timestamp)
                continue
            lost = timestamp - track['missing_since']
            if lost < .6:
                self._state(case,'perdido','Tolerando oclusión/movimiento breve',timestamp)
                continue
            matching = [event for event in self.openings if abs(event[0]-track['missing_since']) <= 2]
            ambiguous = len([t for t in stable if not t['visible'] and
                             abs(t['missing_since']-track['missing_since']) <= 2]) > 1
            if matching and not ambiguous and not case['uncertain']:
                self.used_tracks.add(track['id'])
                self._state(case,'confirmado','Apertura OCR confirmada asociada a pista única perdida',timestamp,
                            resolved_event=matching[-1][1], proposed_kind='abierto')
                continue
            damage = [t for t in case['damage_times'] if track['missing_since']-2 <= t <= timestamp]
            extra = [kind for t,kind in case['additional'] if track['missing_since']-2 <= t <= timestamp]
            sufficient_candidate = len(damage)>=2 and bool(extra) and not case['uncertain'] and not ambiguous
            if sufficient_candidate and lost < max(2,self.loss_seconds):
                self._state(case,'posible_destruccion',
                    'Indicador previo + daño repetido + pérdida + señal adicional; falta validación real',timestamp,
                    proposed_kind='destruido')
            elif lost >= self.loss_seconds:
                reason = ('Señales de posible rotura NO validadas; no convertir en destrucción' if sufficient_candidate else
                          'Desaparición sin prueba suficiente: rango, cámara u oclusión siguen siendo posibles')
                self._state(case,'indeterminado',reason,timestamp,
                            proposed_kind='destruido' if sufficient_candidate else None)
            else:
                self._state(case,'perdido','Esperando pérdida persistente y evidencia independiente',timestamp)
        for transition in observation.get('transitions',[]):
            case=self.cases.get(transition['track_id'])
            if transition['state']=='retirado' and case and case['state']!='confirmado':
                self._state(case,'indeterminado','Pista retirada sin observaciones concluyentes; no se infiere rotura',timestamp)
        self._observe_physical(observation)
        # Una pista retirada conserva su caso en SQLite, pero no ocupa memoria indefinidamente.
        for key in list(self.cases):
            if timestamp-self.cases[key].get('updated',timestamp)>30:
                del self.cases[key]
        return self.changes

    def _observe_physical(self,observation):
        timestamp=observation['timestamp']
        tracks=[t for t in observation.get('physical',{}).get('tracks',[]) if t['stable']]
        for track in tracks:
            case=self.cases.setdefault(track['id'],{'track_id':track['id'],'state':'nuevo',
                'source':'physical','first_seen':track['first_seen'],'damage_times':[],
                'additional':[],'closed_observed':False,'proposed_kind':None})
            case.update(box=track['box'],last_seen=track['last_seen'])
            case['closed_observed']=case['closed_observed'] or track.get('closed_seen_at') is not None
            if case['state']=='confirmado':
                continue
            if len(tracks)==1:
                kinds={s['kind'] for s in observation['signals']}
                if kinds & {'impact','breakage'}:
                    case['damage_times']=(case['damage_times']+[timestamp])[-20:]
                case['additional']=(case['additional']+[(timestamp,k) for k in kinds&{'breakage','loot'}])[-20:]
            if track['visible']:
                transition=track.get('transition')
                matching=[e for e in self.openings if transition and abs(e[0]-transition['open_at'])<=2]
                if matching and len(tracks)==1 and not track['uncertain']:
                    self.used_tracks.add(track['id'])
                    self._state(case,'confirmado','Objeto cerrado→abierto y apertura OCR confirmada',timestamp,
                                proposed_kind='abierto',resolved_event=matching[-1][1])
                else:
                    self._state(case,'posible_apertura' if transition else 'visible',
                        f'Objeto físico: {track.get("physical_state","indeterminate")}; aún sin evento confirmado',timestamp)
            elif timestamp-track['missing_since']>=self.loss_seconds:
                damage=[t for t in case['damage_times'] if track['missing_since']-2<=t<=timestamp]
                extra=[k for t,k in case['additional'] if track['missing_since']-2<=t<=timestamp]
                proposed=case['closed_observed'] and len(damage)>=2 and bool(extra) and not track['uncertain']
                state='posible_destruccion' if proposed and timestamp-track['missing_since']<2 else 'indeterminado'
                self._state(case,state,
                    'Objeto cerrado previo + señales de daño; destrucción SIN VALIDAR' if proposed else
                    'Objeto fuera de vista: cámara, pared u oclusión; no demuestra destrucción',timestamp,
                    proposed_kind='destruido' if proposed else None)
            else:
                self._state(case,'perdido','Objeto físico perdido brevemente; esperando evidencia',timestamp)
        for transition in observation.get('physical',{}).get('transitions',[]):
            case=self.cases.get(transition['track_id'])
            if case and transition['state']=='retirado' and case['state']!='confirmado':
                self._state(case,'indeterminado','Se retiró la pista física sin conclusión temporal',timestamp)

    def physical_opening_proof(self,candidate,observation):
        if candidate is None or observation['camera_motion']:
            return None
        tracks=[t for t in observation.get('physical',{}).get('tracks',[]) if t['stable'] and t['visible']]
        if len(tracks)!=1:
            return None
        track=tracks[0]
        transition=track.get('transition')
        if (not transition or track['uncertain'] or track.get('score',0)<.82 or track['id'] in self.used_tracks
                or transition['closed_at']>candidate.created
                or not candidate.created-1<=transition['open_at']<=observation['timestamp']
                or observation['timestamp']-transition['open_at']>3):
            return None
        return {'kind':'physical_open_transition','candidate_id':candidate.id,'track_id':track['id'],
            'stable':True,'ambiguous':False,'camera_motion':False,'first_seen':track['first_seen'],
            'closed_at':transition['closed_at'],'open_at':transition['open_at'],
            'observed_at':observation['timestamp'],'reason':'Misma pista física, cerrado previo y abierto repetido'}

    def visual_opening(self, observation):
        """Transición repetida del mismo objeto, nunca una simple desaparición."""
        timestamp = observation['timestamp']
        if observation['camera_motion']:
            return None
        tracks = [t for t in observation.get('physical',{}).get('tracks',[])
                  if t['stable'] and t['visible']]
        if len(tracks) != 1:
            return None
        track = tracks[0]
        transition = track.get('transition')
        if (track['id'] in self.used_tracks or track['uncertain'] or not transition
                or track.get('physical_state') != 'open' or track.get('score',0) < .82
                or not 0 < transition['open_at']-transition['closed_at'] <= 5
                or not 0 <= timestamp-transition['open_at'] <= 3):
            return None
        # Una recompensa ya confirmada y su transición son un solo evento.
        if any(abs(t-transition['open_at']) <= 3 for t,_ in self.openings):
            self.used_tracks.add(track['id'])
            return None
        self.used_tracks.add(track['id'])
        return {'kind':'physical_open_transition','track_id':track['id'],**transition,
                'observed_at':timestamp,'stable':True,'ambiguous':False,'camera_motion':False}

    def opening_proof(self, candidate, observation):
        if candidate is None or not observation['enabled'] or observation['camera_motion']:
            return None
        timestamp=observation['timestamp']
        stable=[t for t in observation['tracks'] if t['stable'] and timestamp-t['last_seen']<=4]
        # Varios símbolos impiden asignar el aviso de XP a un cofre concreto con seguridad.
        if len(stable)!=1:
            return None
        track=stable[0]
        case=self.cases.get(track['id'],{})
        if (track['visible'] or track['uncertain'] or track['id'] in self.used_tracks
                or track['first_seen']>candidate.created-.3 or track['missing_since'] is None
                or (track.get('stable_since') or track['first_seen'])>candidate.created
                or not candidate.created-.5 <= track['missing_since'] <= candidate.created+2
                or timestamp-track['missing_since']<.6-1e-6
                or any(timestamp-t<=2 for t in case.get('damage_times',[]))):
            return None
        return {'kind':'indicator_loss','candidate_id':candidate.id,'track_id':track['id'],
                'stable':True,'ambiguous':False,'camera_motion':False,
                'first_seen':track['first_seen'],'missing_since':track['missing_since'],
                'observed_at':timestamp,'reason':'Pista única calibrada, estable antes del aviso y perdida sin cámara brusca'}

    def associate(self, events, prediction, observation):
        timestamp=observation['timestamp']
        for event in events:
            if event.kind!='abierto':
                continue
            self.openings.append((timestamp,event.chest_id))
            proof=prediction.corroboration
            if proof and proof.get('track_id') in self.cases:
                case=self.cases[proof['track_id']]
                self.used_tracks.add(case['track_id'])
                reason=('OCR fuerte + interacción + transición del objeto cerrado→abierto'
                        if proof['kind']=='physical_open_transition' else 'OCR fuerte + interacción + pérdida de indicador independiente')
                self._state(case,'confirmado',reason,timestamp,
                            resolved_event=event.chest_id,proposed_kind='abierto')
        if prediction.state=='pendiente':
            possible=[t for t in observation['tracks'] if t['stable'] and not t['uncertain']]
            if len(possible)==1:
                case=self.cases.get(possible[0]['id'])
                if case and case['state'] not in ('confirmado','indeterminado'):
                    self._state(case,'posible_apertura','Candidato OCR asociado provisionalmente; aún no suma',timestamp,
                                ocr_candidate=prediction.candidate_id)

    def finish(self):
        self.changes=[]
        if self.last_observation:
            timestamp=self.last_observation['timestamp']
            for case in self.cases.values():
                if case['state'] in ('perdido','posible_destruccion','posible_apertura'):
                    self._state(case,'indeterminado','Sesión finalizada sin evidencia concluyente',timestamp)


class HybridDetector(VisualDetector):
    def __init__(self, template_dir, indicator_roi=INDICATOR_ROI, hud_scale=1,
                 indicator_low=(15,100,130),indicator_high=(42,255,255),indicator_radii=(.045,.43),
                 physical_roi=PHYSICAL_ROI,destruction_templates=None,**options):
        self.indicators=ChestIndicatorDetector(template_dir,indicator_roi,hud_scale,
                                              hsv_low=indicator_low,hsv_high=indicator_high,
                                              inner_radius=indicator_radii[0],outer_radius=indicator_radii[1])
        extra_templates = load_templates(destruction_templates) if destruction_templates else []
        self.physical=PhysicalChestDetector(template_dir,physical_roi,
            templates=load_templates(template_dir)+extra_templates)
        self.machine=HybridStateMachine()
        self.destruction=DestructionVision(destruction_templates or template_dir)
        self.observation=None
        super().__init__(**options)

    def _attach(self):
        if self.observation is not None:
            active=[]
            for track in self.observation['tracks']:
                case=self.machine.cases.get(track['id'],{})
                active.append({**track,'state':case.get('state','visible' if track['visible'] else 'perdido'),
                               'reason':case.get('reason','Esperando estabilidad temporal')})
            self.last_prediction.visual={**self.observation,'tracks':active,
                                         'case_updates':list(self.machine.changes)}
            destruction = self.observation.get('destruction',{})
            self.last_prediction.visual['case_updates'].extend(
                {**case,'track_id':'destruction-'+case['track_id'],'source':'destruction'}
                for case in destruction.get('case_updates',[])
                if case.get('proposed_kind') or case['state']=='indeterminado')
            physical=self.observation.get('physical',{})
            self.last_prediction.visual['physical']={**physical,'tracks':[
                {**track,'state':self.machine.cases.get(track['id'],{}).get('state','visible')}
                for track in physical.get('tracks',[])]}

    def update(self,frame,timestamp):
        self.observation=self.indicators.update(frame,timestamp)
        self.observation['physical']=self.physical.update(frame,timestamp,self.observation['camera_motion'])
        self.machine.observe(self.observation)
        proof=(self.machine.physical_opening_proof(self.rules.candidate,self.observation)
               or self.machine.opening_proof(self.rules.candidate,self.observation))
        events=super().update(frame,timestamp,corroboration=proof)
        reward,_ = reward_signal(self.last_prediction.regions.get('reward',{}).get('lines',[]))
        self.observation['destruction'] = self.destruction.update(frame,self.observation,
            opening_notice=bool(events) or reward is not None)
        conflicts = [case for case in self.observation['destruction']['cases']
                     if case.get('proposed_kind')=='destruido' and case['evidence']['prior_chest']]
        if events and conflicts:
            # No resolver evidencia contradictoria a favor de una apertura por defecto.
            events = []
            self.last_prediction.accepted = False
            self.last_prediction.state = 'indeterminado'
            self.last_prediction.reason = 'OCR de apertura y daño asociado contradictorios; revisar, no contar'
            for transition in self.last_prediction.transitions:
                if transition['state']=='confirmado':
                    transition.update(state='indeterminado',reason=self.last_prediction.reason)
        self.machine.associate(events,self.last_prediction,self.observation)
        visual_proof = self.machine.visual_opening(self.observation) if not events and not conflicts else None
        if visual_proof:
            identifier = 'vision-' + visual_proof['track_id']
            self.last_prediction.accepted = True
            self.last_prediction.label = 'abierto'
            self.last_prediction.state = 'confirmado'
            self.last_prediction.candidate_id = identifier
            self.last_prediction.confidence = 1.0
            self.last_prediction.reason = 'Visión: mismo cofre cerrado repetido → abierto repetido, sin cámara ambigua'
            self.last_prediction.corroboration = visual_proof
            self.last_prediction.transitions.append({'candidate_id':identifier,'state':'confirmado',
                                                      'reason':self.last_prediction.reason})
            self.rules.candidate = None
            self.rules.last_confirmed = Candidate(identifier,timestamp,0,self.rules.prompt_epoch,[timestamp],'vision')
            self.rules.consumed_epoch = self.rules.prompt_epoch
            self.machine.openings.append((timestamp,identifier))
            case = self.machine.cases.get(visual_proof['track_id'])
            if case:
                self.machine._state(case,'confirmado',self.last_prediction.reason,timestamp,
                                    resolved_event=identifier,proposed_kind='abierto')
            events = [ChestEvent(identifier,'abierto',1.0,'')]
        pending_destructions = [case for case in self.observation['destruction']['cases']
                                if case.get('proposed_kind') or case['state']=='indeterminado']
        if not events and pending_destructions and self.last_prediction.state!='pendiente':
            case = pending_destructions[-1]
            self.last_prediction.label = 'indeterminado'
            self.last_prediction.state = 'indeterminado'
            self.last_prediction.reason = f'Destrucción {case.get("subtype") or "sin asociación"}: {case["reason"]}'
            self.last_prediction.accepted = False
        self._attach()
        details = asdict(self.last_prediction)
        details['origin'] = ('vision' if visual_proof else 'combinada' if self.last_prediction.corroboration else 'ocr')
        return [replace(event,evidence=json.dumps(details,ensure_ascii=False)) for event in events]

    def finish(self):
        super().finish()
        self.machine.finish()
        if self.observation is not None and 'destruction' in self.observation:
            self.observation['destruction']['case_updates'] = self.destruction.machine.finish()
            self.observation['destruction']['cases'] = list(self.destruction.machine.cases.values())
        self._attach()
