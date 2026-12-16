"""Offscreen Qt UI tests for Batch Target selector and FarmSettingsDialog."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import test_adapters
from test_flat_graph import FlatGraphTests
from PySide6 import QtWidgets
from soulshot import farm, farm_ui, houdini as h, ui


class FarmUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        f = FlatGraphTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.root = f.create()
        self.panel = ui.Panel()
        self.addCleanup(self.panel.shutdown)

    def test_target_dropdown_and_preview_lock(self):
        self.assertEqual(self.panel.farm_backend.currentData(), 'local')
        self.assertFalse(self.panel.farm_settings_button.isVisible())

        idx = self.panel.farm_backend.findData('hqueue')
        self.panel.farm_backend.setCurrentIndex(idx)
        self.assertEqual(h._read(self.root).farm['backend'], 'hqueue')

        # Switching Render mode to Preview forces Target to Local and disables selector
        self.panel.render_mode.setCurrentIndex(1)
        self.assertEqual(self.panel.farm_backend.currentData(), 'local')
        self.assertFalse(self.panel.farm_backend.isEnabled())

        # Switching back to Final restores HQueue
        self.panel.render_mode.setCurrentIndex(0)
        self.assertTrue(self.panel.farm_backend.isEnabled())
        self.assertEqual(self.panel.farm_backend.currentData(), 'hqueue')

    def test_farm_settings_dialog_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(farm, 'machine_config_path', return_value=Path(tmp) / 'farm.json'):
                dlg = farm_ui.FarmSettingsDialog(self.panel, self.root)
                dlg.chunk_size.setValue(4)
                dlg.client_group.setText('gpu')
                dlg.comp_client_group.setText('home')
                dlg.skip_comp_on_farm.setChecked(True)
                dlg.hqueue_server.setText('http://100.64.0.8:5000')
                dlg.check_accept()
                self.assertEqual(dlg.result(), QtWidgets.QDialog.DialogCode.Accepted)
                saved_project = h._read(self.root)
                self.assertEqual(saved_project.farm['chunk_size'], 4)
                self.assertEqual(saved_project.farm['comp_client_group'], 'home')
                self.assertTrue(saved_project.farm['skip_comp_on_farm'])
                self.assertEqual(farm.load_machine_config()['hqueue_server'], 'http://100.64.0.8:5000')


def load_tests(loader, tests, pattern):
    return loader.loadTestsFromTestCase(FarmUITests)
