"""Traslado de archivos y comprobación de identidad; no métricas de detección."""
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

from media_paths import resolve_source_video


CONTENT = b'unit fixture for media path identity, not a playable game video'
DIGEST = hashlib.sha256(CONTENT).hexdigest()


def put(path, content=CONTENT):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


class SourceVideoPathsTests(unittest.TestCase):
    def test_existing_explicit_path_is_preserved_and_source_metadata_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / 'dataset'
            explicit = put(base / 'provided' / 'clip.mp4')
            put(root / 'yolo_sources/media' / (DIGEST + '.mp4'))
            source = {'video': str(explicit), 'session_id': 'independent-session'}
            before = copy.deepcopy(source)
            self.assertEqual(resolve_source_video(root, DIGEST, source), explicit.resolve())
            self.assertEqual(source, before)

    def test_relative_path_uses_dataset_instead_of_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'dataset'
            actual = put(root / 'media' / 'named-clip.mp4')
            self.assertEqual(resolve_source_video(root, DIGEST, {'video': 'media/named-clip.mp4'}), actual)

    def test_relocated_source_finds_current_archive_without_rewriting_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / 'moved-project' / 'dataset'
            actual = put(root / 'yolo_sources/media' / (DIGEST + '.mp4'))
            source = {'video': str(base / 'old-project/dataset/yolo_sources/media' / (DIGEST + '.mp4'))}
            before = copy.deepcopy(source)
            self.assertEqual(resolve_source_video(root, DIGEST, source), actual.resolve())
            self.assertEqual(source, before)

    def test_legacy_destruction_reference_and_other_known_archives(self):
        for folder in ('destruction/media', 'references/media', 'media'):
            with self.subTest(folder=folder), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / 'dataset'
                actual = put(root / folder / (DIGEST + '.mp4'))
                self.assertEqual(resolve_source_video(root, DIGEST, {'video': 'missing.mp4'}), actual.resolve())

    def test_missing_video_does_not_search_sibling_projects(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            put(base / 'other-project/dataset/yolo_sources/media' / (DIGEST + '.mp4'))
            with self.assertRaises(FileNotFoundError):
                resolve_source_video(base / 'dataset', DIGEST, {'video': 'missing.mp4'})

    def test_altered_explicit_video_is_rejected_even_when_archive_is_valid(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'dataset'
            explicit = put(root / 'wrong.mp4', b'changed bytes')
            put(root / 'yolo_sources/media' / (DIGEST + '.mp4'))
            with self.assertRaisesRegex(ValueError, 'cambió'):
                resolve_source_video(root, DIGEST, {'video': str(explicit)})
            self.assertEqual(explicit.read_bytes(), b'changed bytes')

    def test_altered_archive_is_rejected_without_modifying_the_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'dataset'
            actual = put(root / 'yolo_sources/media' / (DIGEST + '.mp4'), b'damaged archive')
            with self.assertRaisesRegex(ValueError, 'integridad'):
                resolve_source_video(root, DIGEST, {'video': 'missing.mp4'})
            self.assertEqual(actual.read_bytes(), b'damaged archive')

    def test_invalid_identity_and_relative_traversal_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            actual = put(base / 'outside.mp4')
            with self.assertRaises(ValueError):
                resolve_source_video(base / 'dataset', '../outside', {'video': str(actual)})
            with self.assertRaisesRegex(ValueError, 'sale del dataset'):
                resolve_source_video(base / 'dataset', DIGEST, {'video': '../outside.mp4'})

    def test_uppercase_identity_and_video_extension_are_supported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'dataset'
            actual = put(root / 'yolo_sources/media' / (DIGEST + '.MP4'))
            self.assertEqual(resolve_source_video(root, DIGEST.upper(), {}), actual.resolve())


if __name__ == '__main__':
    unittest.main()