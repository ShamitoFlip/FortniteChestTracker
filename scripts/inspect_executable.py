"""Inspección estática del exe único; no equivale a probar su ejecución."""
import argparse
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def inspect(executable):
    import pefile
    from PyInstaller.archive.readers import CArchiveReader

    executable = Path(executable)
    result = {'success': False, 'file': executable.name, 'kind': 'static_inspection',
              'execution_tested': False, 'problems': []}
    pe = pefile.PE(str(executable), fast_load=False)
    try:
        result['windows_x64'] = pe.FILE_HEADER.Machine == 0x8664
        result['gui_without_console'] = pe.OPTIONAL_HEADER.Subsystem == 2
        types = {entry.id for entry in getattr(getattr(pe, 'DIRECTORY_ENTRY_RESOURCE', None), 'entries', ())}
        result['icon_embedded'] = 3 in types and 14 in types
    finally:
        pe.close()
    archive = CArchiveReader(str(executable))
    names = {name.replace('\\', '/'): name for name in archive.toc}
    result['archive_entries'] = len(names)
    required = {
        'python312.dll', '_tkinter.pyd', 'tcl86t.dll', 'tk86t.dll',
        'vosk/libvosk.dll', 'vosk/libgcc_s_seh-1.dll',
        'vosk/libstdc++-6.dll', 'vosk/libwinpthread-1.dll',
        '_sounddevice_data/portaudio-binaries/libportaudio64bit.dll',
        'assets/voice_chest.png', 'GUIA_USO.md', 'THIRD_PARTY_LICENSES.md',
        'LICENSES/Apache-2.0.txt', 'BUILD_INFO.json', 'PYZ.pyz',
    }
    missing = sorted(required - names.keys())
    for pattern in ('PIL/_imaging', '_cffi_backend'):
        if not any(name.startswith(pattern) and name.endswith('.pyd') for name in names):
            missing.append(pattern + '*.pyd')
    result['missing_resources'] = missing
    forbidden_folders = {'dataset', 'capturas', 'training_videos', 'reportes',
                         '.venv', '.venv-build', '.venv-yolo', '.tools'}
    forbidden_suffixes = {'.xlsx', '.sqlite3', '.db', '.mp4', '.pt', '.onnx'}
    private_files = [name for name in names if forbidden_folders & set(name.lower().split('/'))
                     or Path(name).suffix.lower() in forbidden_suffixes
                     or Path(name).name.lower() == 'voice_shortcuts.json']
    result['private_files'] = private_files
    modules = set(archive.open_embedded_archive(names['PYZ.pyz']).toc)
    expected_modules = {
        'app_paths', 'bundle_help', 'bundle_smoke', 'match_timer', 'overlay_art', 'voice_commands',
        'voice_diagnostics', 'voice_excel', 'voice_microphone', 'voice_overlay',
        'voice_report_view', 'voice_shortcut_dialog', 'voice_shortcuts', 'voice_setup',
        'vosk', 'sounddevice', 'openpyxl', 'PIL.ImageTk',
    }
    result['missing_modules'] = sorted(expected_modules - modules)
    result['heavy_modules'] = sorted(module for module in modules
                                      if module.split('.')[0] in {'torch', 'ultralytics', 'cv2'})
    # Verificar los recursos originales contra los bytes realmente empaquetados.
    source_files = [ROOT / 'assets' / 'voice_chest.png']
    source_files += sorted(path for path in (ROOT / 'voice_models' / 'vosk-model-small-es-0.42').rglob('*') if path.is_file())
    verified = 0
    mismatches = []
    for source in source_files:
        relative = source.relative_to(ROOT).as_posix()
        if relative not in names:
            mismatches.append(relative)
            continue
        expected = hashlib.sha256(source.read_bytes()).digest()
        actual = hashlib.sha256(archive.extract(names[relative])).digest()
        if expected != actual:
            mismatches.append(relative)
        else:
            verified += 1
    result['resource_files_verified'] = verified
    result['resource_mismatches'] = mismatches
    result['bytes'] = executable.stat().st_size
    result['sha256'] = hashlib.sha256(executable.read_bytes()).hexdigest()
    for flag in ('windows_x64', 'gui_without_console', 'icon_embedded'):
        if not result[flag]:
            result['problems'].append(flag)
    for flag in ('missing_resources', 'missing_modules', 'private_files', 'heavy_modules', 'resource_mismatches'):
        if result[flag]:
            result['problems'].append(flag)
    result['success'] = not result['problems']
    result['summary'] = {
        'windows_x64': result['windows_x64'],
        'gui_without_console': result['gui_without_console'],
        'icon_embedded': result['icon_embedded'],
        'archive_entries': result['archive_entries'],
        'resource_files_verified': verified,
        'runtime_and_resources_present': not missing and not result['missing_modules'],
        'private_data_excluded': not private_files,
        'single_file_contains_runtime': not missing,
        'execution_tested': False,
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = inspect(args.exe)
    except Exception as exc:
        result = {'success': False, 'kind': 'static_inspection', 'execution_tested': False,
                  'error_type': type(exc).__name__}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['success'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
