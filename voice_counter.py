"""Contador flotante: números consecutivos, tandas habladas y deshacer."""
import argparse
import json
from pathlib import Path
import tkinter as tk
from voice_commands import VoiceCounter
from voice_excel import DEFAULT_EXCEL_PATH
from voice_microphone import MicrophoneRecognizer
from voice_setup import DEFAULT_MODEL,model_ready
from voice_shortcuts import ShortcutController, DEFAULT_SETTINGS_PATH, binding_label


def device_value(value):
    try:return int(value)
    except (TypeError,ValueError):return value


def save_to_register(match_log, report_opener, count, elapsed_seconds=None):
    """Confirmar el registro antes de actualizar la vista; jamás repetir el guardado."""
    saved=match_log.save(count, elapsed_seconds=elapsed_seconds) if elapsed_seconds is not None else match_log.save(count)
    if report_opener._exists():
        try:report_opener._refresh_clicked()
        except Exception:pass  # Un fallo de interfaz no deshace un Excel ya confirmado.
    return saved


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model',type=Path,default=DEFAULT_MODEL)
    parser.add_argument('--device',type=device_value,help='Nombre parcial o índice del micrófono')
    parser.add_argument('--opacity',type=float,default=.92)
    parser.add_argument('--min-confidence',type=float,default=.8)
    parser.add_argument('--manual',action='store_true',help='Abrir solo botones, sin micrófono')
    parser.add_argument('--mode',choices=('consecutive','words'),default='consecutive',help='Números consecutivos o palabra cofre')
    parser.add_argument('--listen',action='store_true',help='Activar escucha al abrir para una prueba voluntaria')
    parser.add_argument('--status-file',type=Path,help='Diagnóstico local opcional, sin audio')
    parser.add_argument('--voice-diagnostics',action='store_true',help='Incluir números candidatos y puntuaciones; nunca audio ni texto libre')
    parser.add_argument('--excel-file',type=Path,default=DEFAULT_EXCEL_PATH,help='Archivo Excel de partidas; se crea al decir guardar')
    parser.add_argument('--show-report',action='store_true',help='Mostrar el visor de partidas al iniciar')
    parser.add_argument('--shortcut-settings',type=Path,default=DEFAULT_SETTINGS_PATH,help='Archivo de configuración del atajo voluntario')
    parser.add_argument('--configure-shortcut',action='store_true',help='Mostrar el selector de tecla o botón al iniciar')
    parser.add_argument('--no-shortcuts',action='store_true',help='Desactivar atajos durante esta ejecución')
    parser.add_argument('--expanded',action='store_true',help='Mostrar controles desde el inicio')
    parser.add_argument('--position',nargs=2,type=int,metavar=('X','Y'),help='Posición inicial de la ventana')
    parser.add_argument('--initial-count',type=int,default=0,help='Total inicial explícito; no carga estadísticas históricas')
    parser.add_argument('--list-devices',action='store_true')
    parser.add_argument('--check',action='store_true',help='Comprobar modelo y dispositivo sin grabar')
    parser.add_argument('--self-test-json',type=Path,help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.self_test_json is not None:
        from bundle_smoke import run_self_test
        return run_self_test(args.self_test_json,args.model)
    if args.configure_shortcut and args.no_shortcuts:parser.error('--configure-shortcut no se puede combinar con --no-shortcuts')
    if not .35<=args.opacity<=1:parser.error('--opacity debe estar entre 0.35 y 1')
    if not 0<=args.initial_count<=100000:parser.error('--initial-count debe estar entre 0 y 100000')
    try:
        if args.list_devices:
            import sounddevice as sd
            print(sd.query_devices());return 0
        if args.check:
            import sounddevice as sd
            import vosk
            info=sd.query_devices(args.device,'input')
            print(json.dumps({'model_ready':model_ready(args.model),'microphone':info['name'],
                              'sample_rate':info['default_samplerate'],'audio_recorded':False},ensure_ascii=False))
            return 0 if model_ready(args.model) else 1
        from voice_overlay import VoiceOverlay
        counter=VoiceCounter(args.min_confidence,mode=args.mode,initial_count=args.initial_count)
        listener=None if args.manual else MicrophoneRecognizer(args.model,args.device,mode=args.mode)
        from voice_excel import ExcelMatchLog
        match_log=ExcelMatchLog(args.excel_file)
        initial_match_number=None
        match_read_error=None
        initial_snapshot=None
        try:
            initial_snapshot=match_log.snapshot()
            initial_match_number=len(initial_snapshot.matches)
        except (ImportError,OSError,ValueError,RuntimeError) as exc:match_read_error=str(exc)
        from voice_report_view import ReportOpener
        shortcuts=None if args.no_shortcuts else ShortcutController(args.shortcut_settings)
        window=tk.Tk()
        report_opener=ReportOpener(window,match_log.path,log=match_log)
        def save_and_refresh(count, elapsed_seconds=None):return save_to_register(match_log,report_opener,count,elapsed_seconds)
        app=VoiceOverlay(window,counter,listener,args.opacity,compact=not args.expanded,save_handler=save_and_refresh,timed_save_handler=save_and_refresh,open_handler=report_opener.open,initial_match_number=initial_match_number,shortcut_controller=shortcuts)
        report_opener.on_changed=app.update_register
        if shortcuts is not None and shortcuts.last_error:
            app.last_error=shortcuts.last_error
            app.status_var.set(shortcuts.last_error)
        if initial_snapshot is not None:app.update_register(initial_snapshot)
        if match_read_error:
            app.last_error=match_read_error
            app.status_var.set(match_read_error)
        if args.position:window.geometry(f'{args.position[0]:+d}{args.position[1]:+d}')
        last_status=None
        def publish_status(running=True):
            nonlocal last_status
            if args.status_file is None:return
            state={'running':running,'count':counter.value,'mode':counter.mode,
                   'listening_requested':app.listening_requested,'microphone_state':app.mode_var.get(),
                   'compact':app.compact,'error':app.last_error,
                   'last_saved':app.last_saved,'last_opened':app.last_opened,
                   'saved_match_number':app.saved_match_number,
                   'active_period':app.active_period,
                   'elapsed_seconds':round(app.match_timer.elapsed_seconds, 3),
                   'timer_running':app.match_timer.running,
                   'report_open':report_opener._exists(),
                   'report_theme':'dark',
                   'excel_file':str(match_log.path)}
            binding=shortcuts.binding if shortcuts is not None else None
            state['shortcut'] = ({'key':binding_label(binding),'amount':binding.amount,'enabled':binding.enabled,
                                   'available':shortcuts.available} if binding is not None else None)
            state['shortcut_capturing'] = bool(shortcuts is not None and shortcuts.capturing)
            state['shortcuts'] = ({action: ({'key':binding_label(item),'amount':item.amount,'enabled':item.enabled}
                                            if item is not None else None)
                                   for action,item in shortcuts.bindings.items()} if shortcuts is not None else {})
            if args.voice_diagnostics:
                state['recognition']=app.last_recognition
                state['recognition_history']=list(app.recognition_history)
                state['microphone_device']=getattr(listener,'device_name',None)
                state['microphone_sample_rate']=getattr(listener,'sample_rate',None)
                state['audio_resets']=getattr(listener,'audio_resets',0)
                state['queue_overflows']=getattr(listener,'queue_overflows',0)
                state['last_decode_ms']=round(getattr(listener,'last_decode_ms',0.),2)
            if running:
                state['position']=[window.winfo_x(),window.winfo_y()]
                state['size']=[window.winfo_width(),window.winfo_height()]
            encoded=json.dumps(state,ensure_ascii=False,sort_keys=True)
            if encoded!=last_status:
                try:
                    args.status_file.parent.mkdir(parents=True,exist_ok=True)
                    temporary=args.status_file.with_suffix('.tmp')
                    temporary.write_text(encoded,encoding='utf-8');temporary.replace(args.status_file)
                    last_status=encoded
                except OSError:pass  # Un diagnóstico opcional nunca impide contar.
        def status_tick():
            if app.closed:return
            publish_status()
            window.after(250,status_tick)
        if args.status_file is not None:window.after(100,status_tick)
        if args.listen and listener is not None:window.after(300,app.toggle_listening)
        if args.show_report:window.after(500,app.open_report)
        if args.configure_shortcut:window.after(600,app.configure_shortcut)
        print(f'Contador de sesión: {counter.value}. Abre los controles y pulsa Escuchar. No se graba audio ni se modifica el tracker histórico.',flush=True)
        try:window.mainloop()
        finally:
            try:report_opener.close()
            finally:
                app.close()
                publish_status(running=False)
        return 0
    except KeyboardInterrupt:return 0
    except (ImportError,OSError,ValueError,tk.TclError) as exc:
        print('Contador de voz: '+str(exc));return 1

if __name__=='__main__':raise SystemExit(main())
