"""Pixel-sized host font and monochrome browse icon regression checks."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
import test_adapters
from PySide6 import QtCore,QtGui,QtWidgets
from soulshot import ui_style
from soulshot.radial import NavigationPie

class UI203Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    def tearDown(self):
        for widget in self.app.topLevelWidgets():widget.close();widget.deleteLater()
        self.app.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete);self.app.processEvents()

    def test_wheel_preserves_pixel_font_mode_and_readable_size(self):
        parent=QtWidgets.QWidget();font=QtGui.QFont(parent.font());font.setPixelSize(16);parent.setFont(font)
        wheel=NavigationPie(['Layout','Camera & Animation','Lighting','Shading','Rendering','Comp','Batch','Organize'],parent)
        self.assertEqual(wheel._content_font.pixelSize(),14)
        self.assertEqual(wheel._content_font.pointSizeF(),-1)
        self.assertGreaterEqual(QtGui.QFontMetrics(wheel._content_font).height(),12)
        caption=ui_style.scaled_font(wheel._content_font,.9)
        self.assertGreaterEqual(caption.pixelSize(),12)
        image=QtGui.QImage(wheel.size(),QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QtCore.Qt.GlobalColor.transparent);wheel.render(image)
        self.assertFalse(image.isNull())

    def test_folder_icon_follows_live_theme_foreground(self):
        parent=QtWidgets.QWidget();binding=ui_style.install(parent)
        button=QtWidgets.QPushButton(parent);ui_style.browse_button(button)
        original=self.app.palette()
        try:
            images=[]
            for color in (QtGui.QColor.fromRgbF(.8,.8,.8),QtGui.QColor.fromRgbF(.2,.2,.2)):
                palette=QtGui.QPalette(original);palette.setColor(QtGui.QPalette.ColorRole.ButtonText,color)
                self.app.setPalette(palette);binding.refresh(force=True)
                image=button.icon().pixmap(QtCore.QSize(24,24)).toImage();images.append(image)
                pixels=[image.pixelColor(x,y) for x in range(image.width()) for y in range(image.height())]
                self.assertTrue(any(p.alpha()>240 for p in pixels))
                self.assertTrue(all(abs(p.red()-p.green())<2 and abs(p.green()-p.blue())<2 for p in pixels if p.alpha()>100))
            self.assertNotEqual(images[0],images[1])
        finally:self.app.setPalette(original)

if __name__=='__main__':unittest.main()
