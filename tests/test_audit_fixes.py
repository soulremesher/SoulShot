"""Regression tests covering fixes from the full SoulShot UI/UX, correctness, and perf audit."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import test_adapters
from test_flat_graph import FlatGraphTests
from PySide6 import QtCore, QtGui, QtWidgets
from soulshot import (
    csv_import,
    dependencies,
    farm,
    houdini as h,
    hud,
    model,
    paths,
    settings,
    settings_houdini as sh,
    status,
    theme,
    ui_style,
)
from soulshot.model import Project, Shot
from soulshot.ui import Panel


class AuditFixesDataTests(unittest.TestCase):
    def test_slug_rejects_punctuation_only_and_node_slug_strips_hyphens(self):
        with self.assertRaises(ValueError):
            model.slug('---')
        self.assertEqual(model.node_slug('Shot-01-A'), 'Shot_01_A')

    def test_empty_project_validates_min_samples_exceeds_samples(self):
        proj = Project('Empty', '$HIP/render', karma={'samples': 8, 'min_samples': 16})
        with self.assertRaisesRegex(ValueError, 'Minimum samples'):
            proj.validate()

    def test_cross_section_inheritance_is_not_a_cycle(self):
        a = Shot(name='Shot_01_A')
        b = Shot(name='Shot_02_A')
        a.inherit = {'layout': b.id}
        b.inherit = {'lighting': a.id}
        proj = Project('Cross', '$HIP/render', shots=[a, b], active=a.id)
        proj.validate()

    def test_status_helpers_handle_none_and_case(self):
        self.assertEqual(status.label(None), 'Pending')
        self.assertTrue(status.is_omitted('omitted'))
        self.assertTrue(status.is_omitted('OMITTED'))

    def test_csv_delimiter_picks_majority_and_reads_utf16(self):
        text = 'Scene;Shot #;Frames;Notes, Comments\n1;1;24;Hello\n'
        parsed = csv_import.parse_csv_text(text)
        self.assertEqual(len(parsed.shots), 1)
        self.assertEqual(parsed.shots[0].duration, 24)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'utf16.csv'
            p.write_text('Shot #,Frames\n1,48\n', encoding='utf-16')
            res = csv_import.parse_csv(p)
            self.assertEqual(res.shots[0].duration, 48)

    def test_dependencies_udim_case_insensitive_and_outputs_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            tex = Path(tmp) / 'albedo.1001.exr'
            tex.write_bytes(b'x')
            self.assertEqual(dependencies.availability(str(Path(tmp) / 'albedo.<Udim>.exr')), 'Pattern matches')
            self.assertEqual(dependencies.availability(str(Path(tmp) / 'missing.<Udim>.exr')), 'Missing pattern')
        class _StubTemplate:
            def tags(self): return {}
            def stringType(self): return h.hou.stringParmType.FileReference
        class _StubType:
            def name(self): return 'copnet'
        class _StubNode:
            def isInsideLockedHDA(self): return False
            def type(self): return _StubType()
        class _StubParm:
            def __init__(self, name): self._name = name
            def name(self): return self._name
            def node(self): return _StubNode()
            def parmTemplate(self): return _StubTemplate()
        for out_name in ('copoutput', 'lopoutput', 'cryptopicture'):
            self.assertFalse(dependencies.production_input(_StubParm(out_name), 'C:/show/out.exr'))
        self.assertTrue(dependencies.production_input(_StubParm('filename'), 'C:/show/tex.exr'))

    def test_farm_portable_path_excludes_hip_and_rejects_local_vars(self):
        self.assertFalse(farm.is_portable_or_shared('$HIP/renders'))
        self.assertFalse(farm.is_portable_or_shared('$TEMP/renders'))
        self.assertFalse(farm.is_portable_or_shared('$USERPROFILE/renders'))
        self.assertTrue(farm.is_portable_or_shared('$GDRIVE/renders'))
        self.assertTrue(farm.is_portable_or_shared('//SERVER/share/renders'))
        with patch.object(paths, 'variable_roots', side_effect=lambda exclude=(): [
            r for r in [('HIP', 'G:/My Drive/Show', True), ('GDRIVE', 'G:/My Drive', True)]
            if r[0].upper() not in {e.upper() for e in exclude}
        ]):
            self.assertEqual(farm.portable_path('G:/My Drive/Show/snap.hip'), '$GDRIVE/Show/snap.hip')

    def test_settings_reject_newlines_in_single_line_fields(self):
        with self.assertRaises(ValueError):
            settings.validate_farm({'client_group': 'gpu\nbad'})
        with self.assertRaises(ValueError):
            settings.validate_karma({'denoiser': 'optix\nbad'})

    def test_project_loads_rejects_none_cleanly(self):
        with self.assertRaises(ValueError):
            Project.loads(None)


class AuditFixesQtTests(FlatGraphTests):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        for widget in self.app.topLevelWidgets():
            widget.close()
            widget.deleteLater()
        self.app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        self.app.processEvents()
        super().tearDown()

    def test_qss_contains_vector_icons_combobox_menu_and_chromatic_danger(self):
        widget = QtWidgets.QWidget()
        pal = QtGui.QPalette()
        pal.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor(46, 46, 46))
        pal.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor(224, 224, 224))
        pal.setColor(QtGui.QPalette.ColorRole.BrightText, QtGui.QColor(255, 255, 255))
        pal.setColor(QtGui.QPalette.ColorRole.Highlight, QtGui.QColor(234, 130, 0))
        pal.setColor(QtGui.QPalette.ColorRole.HighlightedText, QtGui.QColor(20, 20, 20))
        self.app.setPalette(pal)
        c = ui_style._host_colors(widget)
        self.assertGreaterEqual(c['danger'].saturationF(), 0.3)
        qss = ui_style.stylesheet(widget, c)
        self.assertIn('QCheckBox::indicator:checked', qss)
        self.assertIn('image: url(', qss)
        self.assertIn('QSpinBox::up-arrow', qss)
        self.assertIn('QComboBox::down-arrow', qss)
        self.assertIn('QMenu::item:selected', qss)
        self.assertIn('QTreeWidget#soulshotTable::item', qss)
        light_pal = QtGui.QPalette()
        light_pal.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor(235, 235, 235))
        light_pal.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor(28, 28, 28))
        light_pal.setColor(QtGui.QPalette.ColorRole.BrightText, QtGui.QColor(255, 255, 255))
        light_pal.setColor(QtGui.QPalette.ColorRole.Highlight, QtGui.QColor(24, 114, 210))
        light_pal.setColor(QtGui.QPalette.ColorRole.HighlightedText, QtGui.QColor(255, 255, 255))
        self.app.setPalette(light_pal)
        lc = ui_style._host_colors(widget)
        light_danger_ink = ui_style._chromatic_readable(lc['window'], lc['danger'])
        self.assertGreaterEqual(light_danger_ink.saturationF(), 0.4)
        self.assertGreaterEqual(ui_style._contrast_ratio(lc['window'], light_danger_ink), 4.5)

    def test_tabbar_and_sidebar_fit_characters_without_clipping(self):
        root = self.create()
        panel = Panel()
        panel.resize(1380, 620)
        panel.show()
        self.app.processEvents()
        tabbar = panel.tabs.tabBar()
        needed = sum(tabbar.tabSizeHint(i).width() for i in range(tabbar.count()))
        self.assertGreaterEqual(tabbar.sizeHint().width(), needed)
        self.assertGreaterEqual(panel.splitter.sizes()[1], needed)
        self.assertEqual(panel._sidebar.minimumWidth(), 0)
        self.assertTrue(panel.splitter.isCollapsible(1))
        self.assertLessEqual(panel.minimumSizeHint().height(), 180)
        panel.splitter.toggle_sidebar()
        self.app.processEvents()
        self.assertEqual(panel.splitter.sizes()[1], 0)
        panel.splitter.toggle_sidebar()
        self.app.processEvents()
        self.assertGreaterEqual(panel.splitter.sizes()[1], needed)
        panel.close()

    def test_hud_opaque_pill_and_hides_during_parent_resize(self):
        root = self.create()
        parent = QtWidgets.QWidget()
        parent.resize(700, 120)
        parent.show()
        vh = hud.ViewportHUD(None, parent)
        vh.refresh()
        self.app.processEvents()
        self.assertTrue(vh.testAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent))
        self.assertEqual(vh._bg_color.alpha(), 255)
        self.assertEqual(vh._border_color.alpha(), 255)
        self.assertTrue(vh.isVisible())
        parent.resize(520, 100)
        self.app.processEvents()
        self.assertFalse(vh.isVisible())
        self.assertTrue(vh._resize_timer.isActive())
        vh._finish_resize()
        self.app.processEvents()
        self.assertTrue(vh.isVisible())
        parent.close()

    def test_theme_binding_skips_polling_on_dialogs(self):
        dlg = QtWidgets.QDialog()
        binding = ui_style.install(dlg)
        self.assertFalse(binding._poll_enabled)
        self.assertFalse(binding.timer.isActive())
        dlg.close()

    def test_hud_caches_mask_size_and_size_key(self):
        root = self.create()
        parent = QtWidgets.QWidget()
        parent.resize(700, 120)
        parent.show()
        vh = hud.ViewportHUD(None, parent)
        vh.refresh()
        self.app.processEvents()
        first_mask_size = vh._mask_size
        self.assertIsNotNone(first_mask_size)
        with patch.object(vh, 'setMask') as set_mask:
            vh._update_mask()
            set_mask.assert_not_called()
        parent.close()

    def test_adopt_clamps_min_samples_without_crashing(self):
        root = self.create()
        shot = h.load(root).shots[0]
        native = h.tagged(root, 'render_native:' + shot.id)
        sh.adopt(root, [shot.id])
        native.parm('pathtracedsamples').set(8)
        native.parm('oracle_minsamples').set(32)
        adopted = sh.adopt(root, [shot.id])
        resolved = settings.resolve_shot_settings(adopted, adopted.shot(shot.id))
        self.assertLessEqual(resolved['karma']['min_samples'], resolved['karma']['samples'])


if __name__ == '__main__':
    unittest.main()
