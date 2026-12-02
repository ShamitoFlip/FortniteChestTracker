"""Resolver vídeos tras mover el proyecto sin modificar el dataset ni sus metadatos."""
import hashlib
from pathlib import Path
import re


_VIDEO_SUFFIXES = frozenset(('.mp4', '.avi', '.mkv', '.mov', '.webm'))


def _matches(path, digest):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() == digest


def resolve_source_video(dataset_root, source_id, source):
    """Respetar una ruta vigente; recuperar por hash solo en archivos del dataset.

    Las rutas relativas se interpretan dentro del dataset, nunca sobre el CWD.
    No se recorren otras carpetas del equipo ni se reescriben rutas históricas.
    Cada archivo devuelto se comprueba contra la identidad de contenido esperada.
    """
    if not isinstance(source_id, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', source_id):
        raise ValueError('La identidad del vídeo debe ser un SHA-256 válido')
    digest = source_id.lower()
    root = Path(dataset_root).resolve()
    stored = source.get('video')
    if stored:
        explicit = Path(stored)
        if not explicit.is_absolute():
            explicit = (root / explicit).resolve()
            if not explicit.is_relative_to(root):
                raise ValueError('La ruta relativa del vídeo sale del dataset')
        if explicit.is_file():
            if not _matches(explicit, digest):
                raise ValueError('El vídeo indicado cambió; no se puede usar otra grabación')
            return explicit.resolve()

    # Archivos conocidos y acotados: no buscar por nombre en discos ni carpetas ajenas.
    archives = ('yolo_sources/media', 'destruction/media', 'references/media', 'media')
    altered = False
    for relative in archives:
        folder = root / relative
        if not folder.is_dir() or not folder.resolve().is_relative_to(root):
            continue
        for candidate in sorted(folder.glob(digest + '.*')):
            if candidate.suffix.lower() not in _VIDEO_SUFFIXES or not candidate.is_file():
                continue
            actual = candidate.resolve()
            if not actual.is_relative_to(root):
                continue
            if _matches(actual, digest):
                return actual
            altered = True
    if altered:
        raise ValueError('La copia archivada del vídeo cambió; comprueba su integridad')
    raise FileNotFoundError('No se encontró el vídeo ni una copia por hash en el dataset actual')