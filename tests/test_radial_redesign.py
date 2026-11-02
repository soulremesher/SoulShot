"""Real Qt offscreen geometry, interaction, transparency and theme checks."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import math
import unittest
from unittest.mock import patch
import test_adapters
from PySide6 import QtCore,QtGui,QtWidgets,QtTest
from soulshot import ui_style
from soulshot.radial import NavigationPie

LABELS=['Layout','Camera & Animation','Lighting','Shading','Rendering','Comp','Batch','Organize']

class RadialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    def setUp(self):
        self.palette=self.app.palette();self.wheels=[]
    def tearDown(self):
        for wheel in self.wheels:wheel.close();wheel.deleteLater()
        self.app.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete)
        self.app.setPalette(self.palette);self.app.processEvents()
    def wheel(self):
        wheel=NavigationPie(LABELS,None);self.wheels.append(wheel);return wheel
    def point(self,wheel,index,radius=None):
        angle=math.radians(index*45-90)
        return wheel.center+QtCore.QPointF(math.cos(angle),math.sin(angle))*(radius or (wheel.inner+wheel.outer)/2)
    def image(self,wheel):
        image=QtGui.QImage(wheel.size(),QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QtCore.Qt.GlobalColor.transparent);wheel.render(image);return image
    def test_all_sectors_share_surface_and_corners_are_transparent(self):
        wheel=self.wheel();img=self.image(wheel);expected=ui_style.radial_colors(wheel)['slice']
        self.assertEqual(img.pixelColor(0,0).alpha(),0)
        for i in range(8):
            p=self.point(wheel,i,wheel.outer-10*wheel.scale).toPoint()
            self.assertEqual(img.pixelColor(p).rgb(),expected.rgb())
            self.assertEqual(wheel.hit(self.point(wheel,i)),i)
        self.assertEqual(wheel.hit(wheel.center),-1)
        gap=self.point(wheel,.5,wheel.outer-10*wheel.scale).toPoint()
        self.assertEqual(img.pixelColor(gap).alpha(),0)
    def test_animation_changes_only_visual_offset_and_old_slice_returns(self):
        wheel=self.wheel();before=[wheel.hit(self.point(wheel,i)) for i in range(8)]
        wheel.set_hovered(1);wheel.animation.setCurrentTime(110)
        self.assertEqual(wheel._motion,[0.,1.,0.,0.,0.,0.,0.,0.])
        self.assertEqual(before,[wheel.hit(self.point(wheel,i)) for i in range(8)])
        wheel.set_hovered(3);wheel.animation.setCurrentTime(110)
        self.assertEqual(wheel._motion,[0.,0.,0.,1.,0.,0.,0.,0.])
        self.assertEqual(wheel.pop,6*wheel.scale)
    def test_keyboard_numbers_arrows_enter_and_escape(self):
        for i in range(8):
            wheel=self.wheel();QtTest.QTest.keyClick(wheel,QtCore.Qt.Key.Key_1+i)
            self.assertEqual(wheel.selected,i);self.assertEqual(wheel.result(),QtWidgets.QDialog.DialogCode.Accepted)
        wheel=self.wheel();QtTest.QTest.keyClick(wheel,QtCore.Qt.Key.Key_Right)
        self.assertEqual(wheel.hovered,0)
        QtTest.QTest.keyClick(wheel,QtCore.Qt.Key.Key_Return);self.assertEqual(wheel.selected,0)
        wheel=self.wheel();QtTest.QTest.keyClick(wheel,QtCore.Qt.Key.Key_Escape)
        self.assertEqual(wheel.result(),QtWidgets.QDialog.DialogCode.Rejected)
    def test_mouse_activation_and_visual_pop_do_not_change_hits(self):
        wheel=self.wheel();wheel.show();self.app.processEvents()
        for i in range(8):
            point=self.point(wheel,i).toPoint();QtTest.QTest.mouseMove(wheel,point)
            self.assertEqual(wheel.hovered,i)
        wheel.set_hovered(4);wheel.animation.setCurrentTime(110)
        QtTest.QTest.mouseRelease(wheel,QtCore.Qt.MouseButton.LeftButton,pos=self.point(wheel,4).toPoint())
        self.assertEqual(wheel.selected,4)
    def test_palette_updates_neutral_surface_and_accent_without_graph_sync(self):
        wheel=self.wheel();before=ui_style.radial_colors(wheel)
        palette=QtGui.QPalette(self.palette)
        palette.setColor(QtGui.QPalette.ColorRole.Window,QtGui.QColor.fromRgbF(.12,.14,.16))
        palette.setColor(QtGui.QPalette.ColorRole.Highlight,QtGui.QColor.fromRgbF(.35,.72,.44))
        with patch('soulshot.theme.sync_project') as sync:
            self.app.setPalette(palette);wheel._soulshot_theme.refresh(force=True)
            after=ui_style.radial_colors(wheel);sync.assert_not_called()
        self.assertNotEqual(before['slice'],after['slice'])
        self.assertEqual(after['accent'],palette.highlight().color())
        self.assertFalse(wheel.property('soulshotRoot'))
        self.assertEqual(wheel.styleSheet(),'')
    def test_only_selected_outer_arc_gets_accent(self):
        wheel=self.wheel();wheel.set_hovered(1);wheel.animation.setCurrentTime(110)
        image=self.image(wheel);c=ui_style.radial_colors(wheel)
        def near(point,color):
            point=point.toPoint()
            return any(image.pixelColor(point.x()+x,point.y()+y)==color for x in range(-2,3) for y in range(-2,3))
        self.assertTrue(near(self.point(wheel,1,wheel.outer-1+wheel.pop),c['accent']))
        self.assertFalse(near(self.point(wheel,2,wheel.outer-1),c['accent']))

if __name__=='__main__':unittest.main()
