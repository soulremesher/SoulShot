"""Context-aware shot preview: preserve the other context and artist SOP flags."""
import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace
from test_rig_imports import RigImportTests
from test_flat_graph import Node
from soulshot import houdini as h,viewers
_activate=h.activate

class ViewerTests(unittest.TestCase):
    def setUp(self):
        self.fixture=RigImportTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.root=self.fixture.root;self.obj=self.fixture.obj;self.stage=self.fixture.fixture.stage
        self.panes=[];self.hovered=None;self.pending=[]
        saved=viewers._last_pane;viewers._last_pane=None;self.addCleanup(setattr,viewers,'_last_pane',saved)
        self.ui=SimpleNamespace(paneTabs=lambda:self.panes,paneTabUnderCursor=lambda:self.hovered)
        for name,value in (('ui',self.ui),('paneTabType',SimpleNamespace(SceneViewer='view',NetworkEditor='network')),('Error',RuntimeError)):
            p=patch.object(h.hou,name,value,create=True);p.start();self.addCleanup(p.stop)
        from PySide6 import QtCore
        p=patch.object(QtCore.QTimer,'singleShot',side_effect=lambda t,f:self.pending.append(f));p.start();self.addCleanup(p.stop)
        p=patch.object(Node,'setCurrent',lambda node,*a,**kw:setattr(node,'selected_by_soulshot',True),create=True);p.start();self.addCleanup(p.stop)
    def pane(self,kind,pwd):
        pane=Mock();pane.type.return_value=kind;pane.isCurrentTab.return_value=True
        pane.pwd.return_value=pwd;pane.setPwd.side_effect=lambda node:setattr(pane.pwd,'return_value',node)
        self.panes.append(pane);return pane
    def shot(self):return h.load(self.root).shots[0]
    def obj_pwd(self,path='/obj',category='Object'):
        return SimpleNamespace(path=lambda:path,childTypeCategory=lambda:SimpleNamespace(name=lambda:category))
    def test_panel_click_uses_obj_viewer_even_with_stage_editor(self):
        self.pane('network',self.stage);self.pane('view',self.obj_pwd('/obj/Animation_01_A','Sop'))
        self.assertEqual(viewers.working_context(),'obj')
    def test_hovered_network_takes_precedence_in_split_desktop(self):
        network=self.pane('network',self.stage);self.pane('view',self.obj_pwd());self.hovered=network
        self.assertEqual(viewers.working_context(),'stage')
    def test_split_desktop_uses_last_clicked_work_pane(self):
        self.pane('view',self.stage);obj=self.pane('network',self.obj_pwd())
        viewers.remember_context(obj)
        self.assertEqual(viewers.working_context(),'obj')
        self.hovered=self.panes[0];self.assertEqual(viewers.working_context(),'stage')
    def test_lop_network_inside_obj_is_a_stage_context(self):
        self.pane('view',self.obj_pwd('/obj/lopnet1','Lop'));self.assertEqual(viewers.working_context(),'stage')
    def test_obj_preview_preserves_editor_location_selection_and_artist_work(self):
        shot=self.shot();project=h.load(self.root);project.active=shot.id;h.save(self.root,project)
        animation=h.tag(self.obj.createNode('geo','Animation_01_A'),project,'obj_animation:'+shot.id)
        artist=animation.createNode('null','KEEP_ANIMATION');artist.parm('artist_value').set(73)
        pane=self.pane('network',self.obj_pwd('/obj/OtherAnimation','Sop'))
        before={n:(n.inputs(),n.position()) for n in self.stage.allSubChildren()}
        with patch.object(h,'show_camera_output') as solaris:viewers.show_shot(self.root,shot.id,'obj')
        solaris.assert_not_called();self.assertFalse(pane.mock_calls)
        self.assertFalse(hasattr(animation,'selected_by_soulshot'))
        self.assertEqual(before,{n:(n.inputs(),n.position()) for n in self.stage.allSubChildren()})
        self.assertEqual(artist.parm('artist_value').eval(),73)
    def test_obj_without_animation_does_not_change_graph_selection(self):
        shot=self.shot();pane=self.pane('network',self.obj_pwd())
        viewers.show_shot(self.root,shot.id,'obj');self.assertFalse(pane.mock_calls)
        self.assertFalse(hasattr(self.fixture.role('obj_mirror:'+shot.id),'selected_by_soulshot'))
    def test_stage_previews_final_render_output_without_touching_editor(self):
        shot=self.shot();pane=self.pane('network',self.stage)
        target=h.tagged(self.root,'settings:'+shot.id)
        with patch.object(Node,'isDisplayFlagSet',return_value=False,create=True),patch.object(Node,'isCurrent',return_value=False,create=True),patch.object(Node,'setDisplayFlag') as display:
            viewers.show_shot(self.root,shot.id,'stage')
        display.assert_called_once_with(True)
        self.assertTrue(target.selected_by_soulshot);self.assertFalse(pane.mock_calls)
        self.assertFalse(self.pending)
    def test_no_editor_does_not_create_floating_ui(self):
        self.pane('view',self.obj_pwd())
        viewers.show_shot(self.root,self.shot().id,'obj')
        self.assertFalse(hasattr(self.ui,'curDesktop'))
    def test_activation_routes_preview_and_camera_to_captured_context(self):
        shot=self.shot()
        for name,value in (('isUIAvailable',lambda:True),('frame',lambda:1001),('contextOption',lambda n:''),('setContextOption',Mock()),('playbar',Mock()),('playMode',SimpleNamespace(Loop='loop'))):
            p=patch.object(h.hou,name,value,create=True);p.start();self.addCleanup(p.stop)
        h.hou.playbar.frameRange.return_value=shot.render_range;h.hou.playbar.playbackRange.return_value=(shot.start,shot.end)
        with patch.object(viewers,'working_context',return_value='obj'),patch.object(viewers,'show_shot') as preview,patch.object(h,'focus_shot_camera') as camera,patch.object(h,'show_camera_output') as solaris:
            _activate(self.root,shot.id)
        preview.assert_called_once_with(self.root,shot.id,'obj');camera.assert_called_once()
        self.assertEqual(camera.call_args.args[2],'obj');solaris.assert_not_called()

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(ViewerTests)
