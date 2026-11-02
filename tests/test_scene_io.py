"""HIP lifecycle regression tests: no processing on save or incomplete networks."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
import test_adapters
from soulshot import houdini as h,graph,aovs,pipeline,render_pipeline,obj_workspace

class SceneIOTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr,h,'_clearing',h._clearing)
        h._clearing=False
        self.events=SimpleNamespace(**{name:name for name in ('BeforeClear','AfterClear','BeforeLoad','AfterLoad','BeforeSave','AfterSave')})
        self.loading=False
        for name,value in (('hipFileEventType',self.events),('hipFile',SimpleNamespace(isLoadingHipFile=lambda:self.loading)),('isUIAvailable',lambda:False)):
            p=patch.object(h.hou,name,value,create=True);p.start();self.addCleanup(p.stop)
    def test_save_callbacks_do_not_scan_serialize_or_refresh(self):
        with patch.object(h,'projects') as roots,patch.object(h,'notify') as notify,patch.object(h,'save') as save,patch.object(pipeline,'clear') as clear:
            h._hip_changed(self.events.BeforeSave);h._hip_changed(self.events.AfterSave)
            for fn in (roots,notify,save,clear):fn.assert_not_called()
    def test_nested_clear_during_load_restores_only_once(self):
        with patch.object(h,'projects',return_value=['root']) as roots,patch.object(h,'_restore_scene') as restore,patch.object(h,'notify') as notify:
            h._hip_changed(self.events.BeforeLoad)
            self.loading=True;h._hip_changed(self.events.BeforeClear)
            self.assertTrue(h.scene_loading())
            h._hip_changed(self.events.AfterClear)
            roots.assert_not_called();restore.assert_not_called();notify.assert_not_called()
            self.loading=False;h._hip_changed(self.events.AfterLoad)
            roots.assert_called_once();restore.assert_called_once_with(['root'])
            self.assertFalse(h.scene_loading())
    def test_standalone_clear_leaves_plain_hip_usable(self):
        with patch.object(h,'projects',return_value=[]),patch.object(h,'_restore_scene') as restore,patch.object(h,'notify') as notify:
            h._hip_changed(self.events.BeforeClear);self.assertTrue(h.scene_loading())
            h._hip_changed(self.events.AfterClear)
            self.assertFalse(h.scene_loading());restore.assert_not_called();notify.assert_called_once()
    def test_context_and_notifications_skip_loading_graph(self):
        self.loading=True
        with patch.object(h,'projects') as roots:
            h._context_changed('any_option');h.notify()
            roots.assert_not_called()
    def test_restore_batches_sync_and_refresh_without_changing_update_mode(self):
        root=Mock();mode=object();manual=object()
        with patch.object(h.hou,'updateModeSetting',return_value=mode,create=True),patch.object(h.hou,'setUpdateMode',create=True) as set_mode,patch.object(h.hou,'updateMode',SimpleNamespace(Manual=manual),create=True),patch.object(h,'publish_options') as publish,patch.object(render_pipeline,'observe') as observe,patch.object(obj_workspace,'sync') as sync,patch.object(h,'notify') as notify:
            h._restore_scene([root])
            publish.assert_called_once_with(root);observe.assert_called_once_with(root);sync.assert_called_once_with(root)
            notify.assert_called_once();self.assertEqual([call.args[0] for call in set_mode.call_args_list],[manual,mode])
    def test_restore_exception_releases_construction_guard(self):
        building=h._building
        with patch.object(h,'publish_options',side_effect=ValueError('damaged')),patch.object(h,'notify') as notify:
            with self.assertRaises(ValueError):h._restore_scene([Mock()])
            self.assertEqual(h._building,building);notify.assert_called_once()
    def test_graph_watcher_does_not_snapshot_during_clear(self):
        root=Mock();network=Mock();child=Mock()
        root.sessionId.return_value=8101;network.sessionId.return_value=8102;child.sessionId.return_value=8103
        network.children.return_value=(child,);root.userData.return_value='metadata'
        events=SimpleNamespace(ChildCreated='child',InputRewired='wire',NameChanged='name',BeingDeleted='delete')
        from PySide6 import QtCore
        pending=[]
        with patch.object(QtCore.QTimer,'singleShot',side_effect=lambda ms,fn:pending.append(fn)),patch.object(h,'network',return_value=network),patch.object(h.hou,'nodeEventType',events,create=True),patch.dict(graph._watchers,{},clear=True),patch.object(graph,'remember') as remember:
            graph.watch(root);callback=child.addEventCallback.call_args.args[1]
            self.loading=True
            for event in ('wire','name','delete'):callback(node=child,event_type=event)
            remember.assert_not_called();root.setUserData.assert_not_called()
            self.loading=False;callback(node=child,event_type='wire');remember.assert_not_called()
            self.assertEqual(len(pending),1);pending.pop()();remember.assert_called_once_with(root)
    def test_render_observer_does_not_rewrite_identical_metadata(self):
        root=Mock();node=Mock();shot=SimpleNamespace(id='shot')
        node.userData.return_value='{"picture": "custom.exr", "primpath": "/Custom"}'
        node.parm.side_effect=lambda name:SimpleNamespace(rawValue=lambda:'custom.exr' if name=='picture' else '/Custom')
        with patch.object(h,'_read',return_value=SimpleNamespace(shots=[shot])),patch.object(graph,'optional',return_value=node):
            render_pipeline.observe(root)
            node.setUserData.assert_not_called()

if __name__=='__main__':unittest.main()
