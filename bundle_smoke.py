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
        'audio_backend_loaded': False,
        'workbook_roundtrip': False,
        'audio_recorded': False,
    }
    window = None
    stage = 'dependencias'
    try:
        import vosk
        import sounddevice as sd
        from PIL import Image, ImageTk
        import openpyxl
        import tkinter as tk

        from overlay_art import load_chest_frames
        from voice_commands import normalize_command
        from voice_excel import ExcelMatchLog
        from voice_microphone import decoder_grammar
        from voice_setup import model_ready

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
