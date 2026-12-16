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

    def test_soulstory_dynamic_ramp_contrast_and_pills(self):
        from PySide6 import QtGui, QtWidgets
        from soulshot import ui_style
        before=self.app.palette()
        try:
            for win_rgb,btn_rgb,hl_rgb in (
                ((20,20,20),(32,32,36),(234,130,0)),
                ((245,245,248),(232,232,238),(42,130,218)),
            ):
                palette=QtGui.QPalette(before)
                palette.setColor(QtGui.QPalette.ColorRole.Window,QtGui.QColor(*win_rgb))
                palette.setColor(QtGui.QPalette.ColorRole.Button,QtGui.QColor(*btn_rgb))
                palette.setColor(QtGui.QPalette.ColorRole.WindowText,QtGui.QColor(255,255,255) if win_rgb[0]<128 else QtGui.QColor(9,9,9))
                palette.setColor(QtGui.QPalette.ColorRole.Text,QtGui.QColor(255,255,255) if win_rgb[0]<128 else QtGui.QColor(9,9,9))
                palette.setColor(QtGui.QPalette.ColorRole.ButtonText,QtGui.QColor(235,235,235) if win_rgb[0]<128 else QtGui.QColor(20,20,20))
                palette.setColor(QtGui.QPalette.ColorRole.Highlight,QtGui.QColor(*hl_rgb))
                self.app.setPalette(palette)
                widget=QtWidgets.QWidget()
                c=ui_style._host_colors(widget)
                for key in ('surface_canvas','surface_panel','surface_elevated','surface_hover','surface_top_edge','contrast_pill_bg','contrast_pill_fg'):
                    self.assertIn(key,c)
                self.assertGreaterEqual(ui_style._contrast_ratio(c['contrast_pill_bg'],c['contrast_pill_fg']),4.5)
                self.assertGreaterEqual(ui_style._contrast_ratio(c['surface_panel'],c['muted']),4.5)
                btn=QtWidgets.QPushButton('Import')
                ui_style.contrast(btn)
                self.assertEqual(btn.property('soulshotAction'),'contrast')
                qss=ui_style.stylesheet(widget,c)
                self.assertIn('soulshotAction="contrast"',qss)
                self.assertNotIn('#6251a8',qss.lower())
        finally:
            self.app.setPalette(before)

    def test_compact_and_browse_button_geometry_no_overlap(self):
        from PySide6 import QtCore, QtWidgets
        from soulshot import ui_style
        container=QtWidgets.QWidget()
        container.resize(230,40)
        row=QtWidgets.QHBoxLayout(container)
        row.setContentsMargins(0,0,0,0);row.setSpacing(4)
        combo=QtWidgets.QComboBox()
        combo.setMinimumWidth(60)
        combo.addItem('Shot_001_Very_Long_Shot_Name_For_Testing')
        prev_btn=QtWidgets.QPushButton('<')
        next_btn=QtWidgets.QPushButton('>')
        browse_btn=QtWidgets.QPushButton('Browse...')
        ui_style.compact_button(prev_btn)
        ui_style.compact_button(next_btn)
        ui_style.browse_button(browse_btn)
        row.addWidget(combo,1);row.addWidget(prev_btn);row.addWidget(next_btn)
        ui_style.install(container)
        container.show();self.app.processEvents()
        for btn in (prev_btn,next_btn,browse_btn):
            self.assertEqual(btn.property('soulshotButton'),'compact')
            self.assertEqual(btn.width(),btn.height())
            self.assertGreaterEqual(btn.width(),26)
            self.assertGreaterEqual(btn.height(),26)
        self.assertLess(prev_btn.geometry().right(),next_btn.geometry().left())
        qss=ui_style.stylesheet(container,ui_style._host_colors(container))
        self.assertIn('padding: 0px;',qss)
        self.assertNotIn('border-radius: 13px',qss)
