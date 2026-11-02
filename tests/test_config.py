import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from soulshot.model import Project, Shot
from soulshot import config


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'project.json'
        self.shot = Shot(description='A description with unicode: café')
        self.project = Project('Demo', '$HIP/renders', shots=[self.shot], active=self.shot.id)

    def test_project_roundtrip(self):
        config.export_project(self.path, self.project)
        self.assertEqual(config.read(self.path), self.project)

    def test_shots_roundtrip(self):
        config.export_shots(self.path, [self.shot])
        self.assertEqual(config.read(self.path), [self.shot])

    def test_import_collision_and_independence(self):
        copies = config.import_copies(self.project, [self.shot, self.shot])
        self.assertEqual([s.name for s in copies], ['Shot_01_A_import1','Shot_01_A_import2'])
        self.assertNotEqual(copies[0].id, self.shot.id)
        self.assertEqual(len(self.project.shots), 1)

    def test_atomic_failure_preserves_previous_file(self):
        config.export_project(self.path, self.project)
        previous = self.path.read_bytes()
        with patch('soulshot.config.os.replace', side_effect=OSError('locked')):
            with self.assertRaises(OSError):
                config.export_shots(self.path, [self.shot])
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertEqual(len(list(self.path.parent.iterdir())), 1)

    def test_unknown_schema(self):
        self.path.write_text(json.dumps(dict(format=config.FORMAT,version=99,kind='shots',shots=[])))
        with self.assertRaises(ValueError):
            config.read(self.path)

    def test_bad_numeric_types(self):
        for value in (True, '24', float('nan'), float('inf')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                replace(self.project, fps=value).validate()
        for value in (True, 1.5, '10'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                replace(self.shot, duration=value).validate()

    def test_invalid_project_identity(self):
        for changes in ({'id':'bad'}, {'key':'../escape'}, {'output_root':'`pythonexpr`'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.project, **changes).validate()

    def test_size_limit(self):
        self.path.write_bytes(b' ' * (config.MAX_BYTES + 1))
        with self.assertRaises(ValueError):
            config.read(self.path)
