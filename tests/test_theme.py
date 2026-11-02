"""Active palette fallbacks, shared graph/radial resources and contrast."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import test_adapters
from soulshot import theme,pipeline

class ThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets
        cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_missing_resources_follow_current_palette(self):
        from PySide6 import QtGui
        import hou
        before=self.app.palette()
        try:
            palette=QtGui.QPalette(before)
            for rgb in ((.17,.23,.31),(.74,.65,.46)):
                palette.setColor(QtGui.QPalette.ColorRole.Mid,QtGui.QColor.fromRgbF(*rgb))
                self.app.setPalette(palette)
                with patch.object(hou,'ui',SimpleNamespace(),create=True):
                    self.assertEqual(theme.color('layout'),theme.color('batch'))
                    for actual,expected in zip(theme.color('layout'),rgb):self.assertAlmostEqual(actual,expected,places=3)
        finally:self.app.setPalette(before)

    def test_accent_and_graph_use_identical_native_resources(self):
        import hou
        values={entry[0]:(.15+i*.08,.3,.55) for i,entry in enumerate(theme._RESOURCES.values())}
        with patch.object(hou,'ui',SimpleNamespace(colorFromName=lambda name:SimpleNamespace(rgb=lambda:values[name])),create=True):
            for section in pipeline.SECTIONS:
                self.assertEqual(section.color,values[theme._RESOURCES[section.key][0]])
                self.assertEqual(pipeline.accent(section.label),section.color)

    def test_radial_text_has_contrast_on_all_section_and_hover_colors(self):
        from PySide6 import QtGui
        def luminance(rgb):
            return sum((c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4)*w for c,w in zip(rgb,(.2126,.7152,.0722)))
        for key in theme._RESOURCES:
            base=QtGui.QColor.fromRgbF(*theme.color(key))
            for fill in (base,base.lighter(125)):
                rgb=(fill.redF(),fill.greenF(),fill.blueF())
                a,b=sorted((luminance(rgb),luminance(theme.contrast_text(rgb))))
                self.assertGreaterEqual((b+.05)/(a+.05),4.5)

    def test_widget_colors_are_centralized(self):
        from pathlib import Path
        folder=Path(theme.__file__).parent
        for name in ('ui.py','asset_ui.py','radial.py'):
            source=(folder/name).read_text()
            self.assertNotIn('setStyleSheet(',source)
            self.assertNotIn("QColor('white')",source)
            self.assertNotIn('QGraphicsDropShadowEffect',source)
