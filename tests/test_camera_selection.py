"""OBJ/SOP viewport camera identity and deferred-selection regressions."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from dataclasses import replace
from test_rig_imports import RigImportTests
from soulshot import houdini as h,obj_workspace
from PySide6 import QtCore

class CameraSelectionTests(unittest.TestCase):
    def setUp(self):
        self.fixture=RigImportTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.root=self.fixture.root;self.obj=self.fixture.obj
        self.addCleanup(h._camera_requests.clear)
        self.pending=[]
        p=patch.object(QtCore.QTimer,'singleShot',side_effect=lambda delay,fn:self.pending.append(fn));p.start();self.addCleanup(p.stop)
        self.viewers=[];self.ui=SimpleNamespace(paneTabs=lambda:self.viewers,setStatusMessage=Mock())
        for key,value in (('ui',self.ui),('paneTabType',SimpleNamespace(SceneViewer='viewer')),('Error',RuntimeError)):
            p=patch.object(h.hou,key,value,create=True);p.start();self.addCleanup(p.stop)
    def shot(self,index=0):return h.load(self.root).shots[index]
    def activate(self,shot):
        p=h.load(self.root);p.active=shot.id;h.save(self.root,p);h.focus_shot_camera(self.root,shot)
    def viewer(self,path,category):
        viewport=Mock();pane=Mock();pane.type.return_value='viewer';pane.isCurrentTab.return_value=True
        pane.pwd.return_value=SimpleNamespace(path=lambda:path,childTypeCategory=lambda:SimpleNamespace(name=lambda:category))
        viewport.path_value=''
        viewport.cameraPath.side_effect=lambda:viewport.path_value
        def bind(camera):viewport.path_value=camera if isinstance(camera,str) else camera.path()
        viewport.setCamera.side_effect=bind
        viewport.settings.return_value.setCamera.side_effect=bind
        pane.curViewport.side_effect=AssertionError('Use the selected viewport, not the mouse hover viewport')
        pane.selectedViewport.return_value=viewport;self.viewers.append(pane);return viewport
    def test_resolves_identity_not_name_or_list_position_and_repairs_paths(self):
        shot=self.shot();other=self.shot(1)
        cam=self.fixture.role('obj_mirror:'+shot.id);wrong=self.fixture.role('obj_mirror:'+other.id)
        cam.setName('Misleading_Name');cam.parm('loppath').set('/stage/wrong');cam.parm('primpath').set(other.camera)
        before=wrong.parm('primpath').rawValue()
        self.assertIs(obj_workspace.camera_for_shot(self.root,shot.id),cam)
        self.assertEqual(cam.parm('loppath').rawValue(),h.tagged(self.root,'terminal:camera_anim:'+shot.id).path())
        self.assertEqual(cam.parm('primpath').rawValue(),shot.camera);self.assertEqual(wrong.parm('primpath').rawValue(),before)
    def test_missing_camera_is_recreated_once_without_modifying_artist_nodes(self):
        shot=self.shot();self.fixture.role('obj_mirror:'+shot.id).destroy()
        artist=self.obj.createNode('geo','KEEP_ANIMATION');marker=artist.createNode('null','ARTIST_DATA')
        with patch.object(h,'node_of',side_effect=lambda parent,types,name:parent.createNode(types[0],name)):
            node=obj_workspace.camera_for_shot(self.root,shot.id)
        self.assertIs(obj_workspace.camera_for_shot(self.root,shot.id),node)
        self.assertEqual(node.parm('primpath').rawValue(),shot.camera);self.assertFalse(marker.destroyed)
    def test_changed_node_type_is_reported_without_replacing_artist_work(self):
        shot=self.shot();node=self.fixture.role('obj_mirror:'+shot.id);node.kind='geo'
        marker=node.createNode('null','ARTIST_DATA')
        with self.assertRaisesRegex(ValueError,'type changed'):obj_workspace.camera_for_shot(self.root,shot.id)
        self.assertFalse(marker.destroyed)
    def test_duplicate_identity_is_reported_instead_of_selecting_arbitrary_camera(self):
        shot=self.shot();h.tag(self.obj.createNode('lopimportcam','DUPLICATE'),h.load(self.root),'obj_mirror:'+shot.id)
        with self.assertRaisesRegex(ValueError,'duplicate'):obj_workspace.camera_for_shot(self.root,shot.id)
    def test_obj_and_sop_viewports_select_imported_camera_even_without_external_source(self):
        a=self.viewer('/obj','Object');b=self.viewer('/obj/Animation_01_A','Sop');c=self.viewer('/stage','Lop')
        shot=self.shot();self.assertFalse(shot.obj_camera);self.activate(shot);self.pending.pop()()
        camera=self.fixture.role('obj_mirror:'+shot.id)
        a.settings().setCamera.assert_called_once_with(camera);b.settings().setCamera.assert_called_once_with(camera);c.setCamera.assert_called_once_with(shot.camera)
    def test_external_source_does_not_override_composed_shot_camera(self):
        viewport=self.viewer('/obj','Object');shot=replace(self.shot(),obj_camera='/obj/External')
        p=h.load(self.root);p.shots[0]=shot;h.save(self.root,p);self.activate(shot);self.pending.pop()()
        viewport.settings().setCamera.assert_called_once_with(self.fixture.role('obj_mirror:'+shot.id))
    def test_rapid_a_b_a_switch_only_applies_latest_request(self):
        viewport=self.viewer('/obj','Object');a=self.shot();b=self.shot(1)
        self.activate(a);self.activate(b);self.activate(a)
        for callback in self.pending:callback()
        viewport.settings().setCamera.assert_called_once_with(self.fixture.role('obj_mirror:'+a.id));self.assertFalse(h._camera_requests)
    def test_deferred_request_reads_latest_camera_configuration(self):
        viewport=self.viewer('/stage','Lop');shot=self.shot();self.activate(shot)
        p=h.load(self.root);p.shot(shot.id).camera='/cameras/Renamed';h.save(self.root,p)
        self.pending.pop()();viewport.setCamera.assert_called_once_with('/cameras/Renamed')
    def test_plain_clear_invalidates_pending_view_changes(self):
        viewport=self.viewer('/obj','Object');self.activate(self.shot());h._camera_requests.clear()
        self.pending.pop()();viewport.setCamera.assert_not_called()

    def test_restore_only_snapshot_is_not_accepted_as_camera_binding(self):
        viewport=self.viewer('/obj','Object');shot=self.shot()
        # GeometryViewport.setCamera can represent an unbound look-through snapshot;
        # binding must go through settings and verify cameraPath.
        viewport.setCamera.side_effect=lambda camera:None
        self.activate(shot)
        for callback in self.pending:callback()
        expected=self.fixture.role('obj_mirror:'+shot.id).path()
        self.assertEqual(viewport.cameraPath(),expected)
        viewport.setCamera.assert_not_called();self.assertFalse(h._camera_requests)
    def test_stage_reset_after_initial_success_is_repaired(self):
        viewport=self.viewer('/stage','Lop');shot=self.shot();self.activate(shot)
        self.pending[0]();self.assertEqual(viewport.cameraPath(),shot.camera)
        viewport.path_value=''  # Native stage/display refresh clears the camera later.
        for callback in self.pending[1:]:callback()
        self.assertEqual(viewport.cameraPath(),shot.camera);self.assertEqual(viewport.setCamera.call_count,2)
    def test_stage_not_ready_retries_until_camera_becomes_available(self):
        viewport=self.viewer('/stage','Lop');shot=self.shot();attempts=[]
        def bind(path):
            attempts.append(path)
            if len(attempts)>=3:viewport.path_value=path
        viewport.setCamera.side_effect=bind
        self.activate(shot)
        for callback in self.pending:callback()
        self.assertEqual(viewport.cameraPath(),shot.camera);self.assertEqual(len(attempts),3)
        self.ui.setStatusMessage.assert_not_called();self.assertFalse(h._camera_requests)
    def test_failed_binding_reports_error_and_stops(self):
        viewport=self.viewer('/stage','Lop');viewport.setCamera.side_effect=lambda path:None
        self.activate(self.shot())
        for callback in self.pending:callback()
        self.assertEqual(viewport.setCamera.call_count,5)
        self.assertIn('could not enter camera view',self.ui.setStatusMessage.call_args.args[0])
        self.assertFalse(h._camera_requests)
    def test_stale_verification_does_not_override_newer_shot(self):
        viewport=self.viewer('/obj','Object');a=self.shot();b=self.shot(1)
        self.activate(a);self.pending[0]()
        self.activate(b)
        for callback in self.pending[1:]:callback()
        self.assertEqual(viewport.cameraPath(),self.fixture.role('obj_mirror:'+b.id).path())
        viewport.lockCameraToView.assert_not_called()

    def test_transient_viewport_error_retries_then_binds(self):
        viewport=self.viewer('/stage','Lop');shot=self.shot();calls=[]
        def bind(path):
            calls.append(path)
            if len(calls)==1:raise RuntimeError('stage updating')
            viewport.path_value=path
        viewport.setCamera.side_effect=bind;self.activate(shot)
        for callback in self.pending:callback()
        self.assertEqual(viewport.cameraPath(),shot.camera);self.assertEqual(len(calls),2)
        self.ui.setStatusMessage.assert_not_called()
    def test_already_bound_camera_is_not_reassigned_or_edit_locked(self):
        viewport=self.viewer('/obj','Object');shot=self.shot()
        viewport.path_value=self.fixture.role('obj_mirror:'+shot.id).path();self.activate(shot)
        for callback in self.pending:callback()
        viewport.settings().setCamera.assert_not_called();viewport.lockCameraToView.assert_not_called()

    def test_scoped_obj_selection_does_not_change_stage_camera(self):
        obj=self.viewer('/obj','Object');stage=self.viewer('/stage','Lop');shot=self.shot()
        p=h.load(self.root);p.active=shot.id;h.save(self.root,p)
        h.focus_shot_camera(self.root,shot,'obj')
        for callback in self.pending:callback()
        obj.settings().setCamera.assert_called_once();stage.setCamera.assert_not_called()

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(CameraSelectionTests)
