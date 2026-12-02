"""Verificación local del paquete: carga dependencias sin abrir ni grabar audio."""
import json
from pathlib import Path
import sys
import tempfile


def run_self_test(report_path, model_path):
    """Comprobar recursos reales; el único archivo permanente es el informe solicitado."""
    report = {
        'success': False,
        'frozen': bool(getattr(sys, 'frozen', False)),
        'model_loaded': False,
        'vault_in_grammar': False,
        'art_frames': 0,
        'ui_loaded': False,
        'overlay_loaded': False,
        'overlay_undo': False,
        'report_loaded': False,
        'bundled_documentation': False,
        'audio_backend_loaded': False,
        'workbook_roundtrip': False,
        'audio_recorded': False,
    }
    window = None
    overlay = None
    stage = 'dependencias'
    try:
        import vosk
        import sounddevice as sd
        from PIL import Image, ImageTk
        import openpyxl
        import tkinter as tk

        from overlay_art import load_chest_frames
        from voice_commands import VoiceCounter, normalize_command
        from voice_excel import ExcelMatchLog
        from voice_microphone import decoder_grammar
        from voice_setup import model_ready
        from voice_overlay import VoiceOverlay
        from voice_report_view import ReportOpener
        from bundle_help import load_documentation

        stage = 'modelo de voz'
        if not model_ready(model_path):
            raise ValueError('Modelo incompleto.')
        model = vosk.Model(str(model_path))
        report['model_loaded'] = True
        grammar = decoder_grammar(model, 'consecutive')
        report['vault_in_grammar'] = any(normalize_command(phrase) == 'boveda' for phrase in grammar)
        if not report['vault_in_grammar']:
            raise ValueError('Falta el comando de bóveda.')

        stage = 'biblioteca de audio'
        # Consultar dispositivos carga PortAudio; una lista vacía también es válida.
        sd.query_devices()
        report['audio_backend_loaded'] = True

        stage = 'interfaz y arte'
        window = tk.Tk()
        window.withdraw()
        window.update_idletasks()
        report['ui_loaded'] = True
        frames = load_chest_frames(window)
        report['art_frames'] = len(frames)
        if len(frames) != 3:
            raise ValueError('No se cargaron los cuadros del cofre.')

        stage = 'contador visual'
        counter = VoiceCounter(mode='consecutive')
        overlay = VoiceOverlay(window, counter, listener=None, shortcut_controller=None)
        report['overlay_loaded'] = not overlay.closed and overlay.has_chest_art
        overlay._show_result(counter.process('bóveda'))
        added = counter.value == 5 and overlay.count_var.get() == '5'
        overlay.compact_undo_button.invoke()
        report['overlay_undo'] = added and counter.value == 0 and overlay.count_var.get() == '0'
        report['report_loaded'] = callable(ReportOpener)
        if not all(report[key] for key in ('overlay_loaded', 'overlay_undo', 'report_loaded')):
            raise ValueError('No se pudo comprobar el contador visual.')

        stage = 'ayuda y licencias'
        report['bundled_documentation'] = load_documentation().available
        if not report['bundled_documentation']:
            raise ValueError('Falta documentación incluida.')

        stage = 'registro Excel temporal'
        with tempfile.TemporaryDirectory(prefix='fortnite-self-test-') as temporary:
            log = ExcelMatchLog(Path(temporary) / 'partidas.xlsx')
            saved = log.save(5)
            snapshot = log.snapshot()
            report['workbook_roundtrip'] = (
                saved.match_number == 1 and saved.count == 5
                and len(snapshot.matches) == 1
                and snapshot.matches[0].number == 1 and snapshot.matches[0].count == 5
                and snapshot.last_match_number == 1
            )
            if not report['workbook_roundtrip']:
                raise ValueError('El registro temporal no coincide.')
        report['success'] = True
    except Exception as exc:
        # No incluir mensajes de librerías: pueden contener rutas personales absolutas.
        report['error'] = f'{stage}: {type(exc).__name__}'
    finally:
        if overlay is not None:
            try:
                overlay.close()
            except Exception:
                pass
        if window is not None:
            try:
                window.destroy()
            except Exception:
                pass

    try:
        path = Path(report_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except (OSError, TypeError, ValueError):
        return 1
    return 0 if report['success'] else 1
