"""Checkbox round trips and shared wheel OUT/preview behavior."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
from unittest.mock import patch,Mock
from types import SimpleNamespace
import test_adapters
from test_flat_graph import FlatGraphTests
from PySide6 import QtCore,QtGui,QtWidgets,QtTest
from soulshot import houdini as h,pipeline,shortcuts
from soulshot import ui
from soulshot.model import Shot

class UI204Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    def setUp(self):
        self.fixture=FlatGraphTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.root=self.fixture.create();h.add_shot(self.root,Shot(name='Shot_02_A'))
        self.panel=ui.Panel();self.panel.resize(1700,650);self.panel.show();self.app.processEvents()
    def tearDown(self):
        for widget in self.app.topLevelWidgets():widget.close();widget.deleteLater()
        self.app.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete);self.app.processEvents()
    def click(self,item,column):
        table=self.panel.table;header=table.header()
        table.horizontalScrollBar().setValue(header.sectionPosition(column));self.app.processEvents()
        rect=table.visualItemRect(item)
        point=QtCore.QPoint(header.sectionViewportPosition(column)+header.sectionSize(column)//2,rect.center().y())
        QtTest.QTest.mouseClick(table.viewport(),QtCore.Qt.MouseButton.LeftButton,pos=point)
        self.app.processEvents()

    def test_each_queue_checkbox_enables_and_disables_repeatedly(self):
        for column,field in ((ui.RENDER_COLUMN,'render_enabled'),(ui.COMP_COLUMN,'comp_enabled'),(ui.PREVIEW_COLUMN,'preview_enabled')):
            h.set_queue_flags(self.root,None,field,False);self.panel.refresh()
            item=self.panel.table.topLevelItem(1);sid=item.data(0,QtCore.Qt.ItemDataRole.UserRole)
            for expected in (True,False,True,False):
                self.click(item,column)
                self.assertEqual(getattr(h.load(self.root).shot(sid),field),expected,(field,expected))
                self.assertEqual(item.checkState(column),QtCore.Qt.CheckState.Checked if expected else QtCore.Qt.CheckState.Unchecked)
            for expected in (True,False,True,False):
                self.click(self.panel.bulk_row,column)
                self.assertTrue(all(getattr(s,field)==expected for s in h.load(self.root).shots),(field,expected))

    def test_checkbox_delegate_writes_integer_qvariant_and_supports_space(self):
        item=self.panel.table.topLevelItem(1);index=self.panel.table.indexFromItem(item,ui.COMP_COLUMN)
        delegate=self.panel.table.itemDelegate();model=Mock();model.setData.return_value=True
        option=QtWidgets.QStyleOptionViewItem();option.widget=self.panel.table
        event=QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress,QtCore.Qt.Key.Key_Space,QtCore.Qt.KeyboardModifier.NoModifier)
        delegate.editorEvent(event,model,option,index)
        value=model.setData.call_args.args[1]
        self.assertIs(type(value),int);self.assertEqual(value,QtCore.Qt.CheckState.Checked.value)

    def test_panel_wheel_targets_all_section_outputs_and_requests_preview(self):
        shot=self.panel.current()
        expected={'layout':'terminal:layout:','camera_anim':'terminal:camera_anim:',
                  'lighting':'terminal:lighting:','shading':'terminal:shading:',
                  'render':'settings:','comp':'comp_output:','batch':'all_shots'}
        with patch.object(ui,'focus_node') as focus:
            for key,role in expected.items():
                self.panel.navigate_pipeline(key)
                node=h.tagged(self.root,role+shot.id if role.endswith(':') else role)
                self.assertEqual(pipeline.navigation_role(key),role)
                focus.assert_called_with(node,self.panel.message,preview=True)

    def test_network_wheel_uses_the_same_output_mapping(self):
        from soulshot.radial import NavigationPie
        class Popup:
            def __init__(self,*args):self.selected=0
            def show_at(self,*args):pass
            def exec(self):return QtWidgets.QDialog.DialogCode.Accepted
        popup=Popup();shot=h._read(self.root).shot(h._read(self.root).active)
        with patch('soulshot.radial.NavigationPie',return_value=popup),patch.object(h.hou,'qt',SimpleNamespace(mainWindow=lambda:self.panel),create=True),patch.object(ui,'focus_node') as focus:
            sections = [s for s in pipeline.SECTIONS if s.key != 'batch']
            for i,section in enumerate(sections):
                popup.selected=i;shortcuts.open_navigation()
                role=pipeline.navigation_role(section.key)
                focus.assert_called_with(h.tagged(self.root,role+shot.id if role.endswith(':') else role),preview=True)

    def test_output_navigation_sets_display_flag_on_destination(self):
        shot=self.panel.current();node=h.tagged(self.root,'terminal:layout:'+shot.id)
        pane=Mock();pane.type.return_value='network';pane.isCurrentTab.return_value=True
        pane.pwd.return_value=node.parent();pane.visibleBounds.return_value.center.return_value=node.position()
        with patch.object(h.hou,'ui',SimpleNamespace(paneTabs=lambda:[pane],paneTabUnderCursor=lambda:pane),create=True),patch.object(h.hou,'paneTabType',SimpleNamespace(NetworkEditor='network'),create=True),patch.object(node,'setDisplayFlag') as display,patch.object(QtCore.QTimer,'singleShot'):
            ui.focus_node(node,preview=True);display.assert_called_once_with(True)

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(UI204Tests)

if __name__=='__main__':unittest.main()
