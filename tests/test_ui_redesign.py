"""Offscreen interaction checks; no live Houdini or renderer required."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
from unittest.mock import patch
import test_adapters
from test_flat_graph import FlatGraphTests
from PySide6 import QtCore, QtGui, QtWidgets, QtTest
from soulshot import houdini as h
from soulshot.ui import Panel,SceneDialog,ShotDialog,STATUS_COLUMN,RENDER_COLUMN,ACTIVE_ROLE
from soulshot.model import Shot,Project

class RedesignTests(FlatGraphTests):
    @classmethod
    def setUpClass(cls):
        cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    def setUp(self):
        super().setUp();self.old_palette=self.app.palette()
    def tearDown(self):
        for widget in self.app.topLevelWidgets():widget.close();widget.deleteLater()
        self.app.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete)
        self.app.setPalette(self.old_palette);self.app.processEvents()
        super().tearDown()

    def test_status_edit_preserves_nodes_and_legacy_labels(self):
        root=self.create();project=h.load(root);project.shots[0].status='Layout';h.save(root,project)
        panel=Panel();panel.resize(1500,650);panel.show();self.app.processEvents()
        row=panel.table.topLevelItem(1)
        self.assertEqual(row.text(STATUS_COLUMN),'Layout')
        self.assertEqual(panel.table.columnCount(),10)
        before={n.sessionId() for n in root.parent().allSubChildren()}
        with patch.object(QtWidgets.QInputDialog,'getItem',return_value=('Review',True)),patch.object(h,'update_output_parameters') as output:
            panel.edit_cell(row,STATUS_COLUMN)
            output.assert_not_called()
        self.assertEqual(h.load(root).shots[0].status,'Review')
        self.assertEqual(before,{n.sessionId() for n in root.parent().allSubChildren()})
        self.assertEqual(Shot().status,'Pending')
        self.assertEqual(Project.loads(h.load(root).dumps()).shots[0].status,'Review')

    def test_live_palette_change_does_not_rebuild_scene(self):
        root=self.create();panel=Panel();panel.resize(1500,650);panel.show();self.app.processEvents()
        metadata=root.userData(h.DATA);nodes={n.sessionId() for n in root.parent().allSubChildren()}
        original=panel.styleSheet()
        palette=QtGui.QPalette(self.old_palette)
        palette.setColor(QtGui.QPalette.ColorRole.Window,QtGui.QColor.fromRgbF(.1,.12,.15))
        palette.setColor(QtGui.QPalette.ColorRole.Highlight,QtGui.QColor.fromRgbF(.8,.45,.1))
        self.app.setPalette(palette);panel._soulshot_theme.refresh(force=True);self.app.processEvents()
        self.assertNotEqual(original,panel.styleSheet())
        self.assertEqual(metadata,root.userData(h.DATA))
        self.assertEqual(nodes,{n.sessionId() for n in root.parent().allSubChildren()})
        self.assertTrue(panel.table.topLevelItem(1).data(0,ACTIVE_ROLE))

    def test_centered_queue_click_changes_only_queue(self):
        root=self.create();panel=Panel();panel.resize(1500,650);panel.show();self.app.processEvents()
        row=panel.table.topLevelItem(1)
        header=panel.table.header();panel.table.horizontalScrollBar().setValue(header.sectionPosition(RENDER_COLUMN))
        self.app.processEvents()
        rect=panel.table.visualItemRect(row)
        pos=QtCore.QPoint(header.sectionViewportPosition(RENDER_COLUMN)+header.sectionSize(RENDER_COLUMN)//2,rect.center().y())
        before=h.load(root).shots[0].render_enabled
        QtTest.QTest.mouseClick(panel.table.viewport(),QtCore.Qt.MouseButton.LeftButton,pos=pos)
        self.app.processEvents()
        self.assertEqual(h.load(root).shots[0].render_enabled,not before)

    def test_dialog_status_and_collapsing_sections(self):
        root=self.create();panel=Panel()
        dialog=ShotDialog(panel,root,h.load(root).shots[0]);dialog.show();self.app.processEvents()
        dialog.status.setCurrentIndex(dialog.status.findData('Complete'))
        self.assertEqual(dialog.value().status,'Complete')
        scene=SceneDialog(panel,editing=True,root=root);scene.resize(430,640);scene.show();self.app.processEvents()
        self.assertTrue(scene.settings.controls['karma.engine'].isVisible())
        from soulshot.ui import DisclosureSection
        for section in scene.findChildren(DisclosureSection):
            section.set_expanded(False);self.assertTrue(section.body.isHidden())
            section.set_expanded(True);self.assertFalse(section.body.isHidden())

if __name__=='__main__':unittest.main()
