"""Tests for Project.farm validation, backward compatibility, machine config, and $VAR portability."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import test_adapters
from soulshot import farm, houdini as h
from soulshot.model import Project, Shot
from soulshot.settings import FARM_DEFAULTS, resolve_farm_settings, validate_farm


class FarmModelTests(unittest.TestCase):
    def test_project_loads_legacy_json_without_farm_field(self):
        legacy = Project(name='Scene01', output_root='$GDRIVE/renders', shots=[Shot(name='Shot_01_A')])
        data = json.loads(legacy.dumps())
        data.pop('farm', None)
        loaded = Project.loads(json.dumps(data))
        self.assertEqual(loaded.farm, {})
        self.assertEqual(resolve_farm_settings(loaded), FARM_DEFAULTS)

    def test_farm_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            validate_farm({'backend': 'unknown_farm'})
        with self.assertRaises(ValueError):
            validate_farm({'chunk_size': 0})
        with self.assertRaises(ValueError):
            validate_farm({'priority': 101})
        with self.assertRaises(ValueError):
            validate_farm({'sync_wait_seconds': -1})
        with self.assertRaises(ValueError):
            validate_farm({'skip_comp_on_farm': 'yes'})
        with self.assertRaises(ValueError):
            validate_farm({'unknown_key': 1})

    def test_machine_config_atomic_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {'HOUDINI_USER_PREF_DIR': tmp}):
                with patch.object(h.hou, 'expandString', side_effect=lambda s: tmp if s == '$HOUDINI_USER_PREF_DIR' else s, create=True):
                    defaults = farm.load_machine_config()
                    self.assertEqual(defaults['hqueue_server'], 'http://localhost:5000')
                    farm.save_machine_config({
                        'hqueue_server': 'http://100.64.0.10:5000',
                        'hqueue_hqroot': '//HOME/hqroot',
                        'hqueue_hfs': '',
                        'shared_soulshot_root': '$GDRIVE/Houdini/SoulShot',
                        'deadline_command': '',
                    })
                    reloaded = farm.load_machine_config()
                    self.assertEqual(reloaded['hqueue_server'], 'http://100.64.0.10:5000')
                    self.assertEqual(reloaded['shared_soulshot_root'], '$GDRIVE/Houdini/SoulShot')

    def test_portable_path_and_chunk_ranges(self):
        with patch.object(farm.paths, 'automatic_alias', return_value='$GDRIVE/projects/shot.hip'):
            self.assertEqual(farm.portable_path('F:\\GDrive\\projects\\shot.hip'), '$GDRIVE/projects/shot.hip')
        self.assertTrue(farm.is_portable_or_shared('$GDRIVE/renders'))
        self.assertTrue(farm.is_portable_or_shared('//SERVER/share/renders'))
        self.assertFalse(farm.is_portable_or_shared('F:/LocalOnly/renders'))
        self.assertEqual(farm.chunk_ranges(1001, 1005, 2), [(1001, 1002), (1003, 1004), (1005, 1005)])


def load_tests(loader, tests, pattern):
    return loader.loadTestsFromTestCase(FarmModelTests)
