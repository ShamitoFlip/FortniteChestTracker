"""Auditar archivos incluidos en Git sin mostrar posibles secretos en la salida."""
import json
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parent.parent
PRIVATE_FOLDERS = {
    '.venv', '.venv-build', '.venv-yolo', '.tools', '.git', '.aws', '.ssh',
    'reportes', 'reports', 'respaldo', 'backups', 'dataset', 'datasets',
    'capturas', 'captures', 'calibration', 'diagnostics', 'training_videos',
    'voice_models', 'weights', 'models', 'runs', 'checkpoints', 'build', 'dist',
    '__pycache__', '.codex', '.agents',
}
PRIVATE_SUFFIXES = {
    '.xlsx', '.xls', '.csv', '.tsv', '.sqlite', '.sqlite3', '.db', '.mp4',
    '.avi', '.mkv', '.mov', '.wav', '.mp3', '.flac', '.exe', '.dll', '.pyd',
    '.zip', '.pt', '.pth', '.onnx', '.mdl', '.log', '.pem', '.key', '.pfx',
}
TEXT_SUFFIXES = {'.py', '.md', '.txt', '.ps1', '.yml', '.yaml', '.json', '.spec'}
SECRET = re.compile(
    r'gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}'
    r'|AKIA[0-9A-Z]{16}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'
)


def main():
    result = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, check=True,
                            stdout=subprocess.PIPE)
    paths = [Path(name.decode('utf-8')) for name in result.stdout.split(b'\0') if name]
    problems = []
    if not paths:
        problems.append({'path': '.', 'reason': 'No hay archivos preparados en Git.'})
    for relative in paths:
        parts = {part.casefold() for part in relative.parts}
        name = relative.name.casefold()
        private_name = name.startswith('.env') or name == 'voice_shortcuts.json'
        if parts & PRIVATE_FOLDERS or relative.suffix.casefold() in PRIVATE_SUFFIXES or private_name:
            problems.append({'path': relative.as_posix(), 'reason': 'Dato local o archivo excluido de publicación.'})
            continue
        if relative.suffix.casefold() in TEXT_SUFFIXES:
            # Auditar la copia preparada en Git, aunque el archivo de trabajo cambie.
            staged = subprocess.run(['git', 'show', ':' + relative.as_posix()], cwd=ROOT,
                                    check=True, stdout=subprocess.PIPE).stdout.decode('utf-8-sig')
            if SECRET.search(staged):
                problems.append({'path': relative.as_posix(), 'reason': 'Posible credencial; revisar sin publicarla.'})
    print(json.dumps({'checked_files': len(paths), 'problems': problems}, ensure_ascii=False))
    return bool(problems)


if __name__ == '__main__':
    raise SystemExit(main())
