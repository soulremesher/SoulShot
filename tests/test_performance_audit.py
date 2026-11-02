"""Event-storm and work-count regressions; HOM doubles, not native timings."""
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch,Mock
from PySide6 import QtCore,QtWidgets
import test_adapters
from test_flat_graph import FlatGraphTests,Node,Parm
from soulshot import houdini as h,aovs,graph,pipeline,settings_houdini as sh,obj_workspace,batch
from soulshot.model import Shot

_notify=h.notify


class AuditTests(FlatGraphTests):
    def setUp(self):
        super().setUp();aovs.clear();graph.clear();pipeline.clear()
        self.events=SimpleNamespace(ParmTupleChanged='parm',FlagChanged='flag',ChildCreated='child',InputRewired='wire',NameChanged='name',BeingDeleted='delete')
        self.pending=[];self.callbacks={}
        for context in (patch.object(h.hou,'nodeEventType',self.events,create=True),
                        patch.object(Node,'addEventCallback',lambda node,events,cb:self.callbacks.setdefault(node.sessionId(),[]).append((events,cb)),create=True),
                        patch.object(QtCore.QTimer,'singleShot',side_effect=lambda ms,fn:self.pending.append(fn))):
            context.start();self.addCleanup(context.stop)
        self.addCleanup(aovs.clear);self.addCleanup(graph.clear);self.addCleanup(pipeline.clear)

    def aov_callback(self,node):
        return next(cb for events,cb in self.callbacks[node.sessionId()] if self.events.ParmTupleChanged in events)

    def drain(self):
        while self.pending:self.pending.pop(0)()

    def test_thousand_karma_flag_events_do_not_schedule_or_touch_scene(self):
        root=self.create();shot=h.load(root).shots[0];node=h.tagged(root,'render_native:'+shot.id)
        aovs.watch(root);callback=self.aov_callback(node);before=set(self.stage.allSubChildren());metadata=root.userData(h.DATA)
        h.activate.reset_mock()
        with patch.object(h,'update_shot') as update,patch.object(h,'save') as save:
            for _ in range(1000):callback(node=node,event_type=self.events.FlagChanged)
            self.assertEqual(self.pending,[]);update.assert_not_called();save.assert_not_called()
        h.activate.assert_not_called();self.assertEqual(set(self.stage.allSubChildren()),before);self.assertEqual(root.userData(h.DATA),metadata)
        events=next(events for events,cb in self.callbacks[node.sessionId()] if cb==callback)
        self.assertNotIn(self.events.FlagChanged,events)

    def test_crypto_selection_flags_are_ignored_but_real_bypass_is_processed(self):
        root=self.create();shot=h.load(root).shots[0];aovs.apply(root,shot.id,{},True,False)
        node=h.tagged(root,'crypto:'+shot.id);aovs.watch(root);callback=self.aov_callback(node)
        for _ in range(100):callback(node=node,event_type=self.events.FlagChanged)
        self.assertEqual(self.pending,[])
        node.bypass(True);callback(node=node,event_type=self.events.FlagChanged)
        self.assertEqual(len(self.pending),1);h.activate.reset_mock()
        self.drain();self.assertFalse(h.load(root).shot(shot.id).cryptomatte);h.activate.assert_not_called()

    def test_edits_to_multiple_shots_are_debounced_separately_without_full_updates(self):
        root=self.create();h.add_shot(root,Shot(name='Shot_02_A'));aovs.watch(root)
        h.activate.reset_mock()
        with patch.object(h,'update_shot') as update,patch.object(obj_workspace,'sync') as obj:
            for shot in h.load(root).shots:
                node=h.tagged(root,'render_native:'+shot.id);node.parm('hitN').set(1)
                # No explicit node argument: callback must retain the correct source.
                self.aov_callback(node)(event_type=self.events.ParmTupleChanged,parm_tuple=node.parm('hitN'))
            self.assertEqual(len(self.pending),2);self.drain()
            update.assert_not_called();obj.assert_not_called()
        self.assertTrue(all(shot.overrides['aovs.hitN'] for shot in h.load(root).shots));h.activate.assert_not_called()

    def test_identical_native_events_do_not_write_metadata(self):
        root=self.create();shot=h.load(root).shots[0];node=h.tagged(root,'render_native:'+shot.id);aovs.watch(root)
        with patch.object(h,'save') as save:
            for _ in range(100):self.aov_callback(node)(event_type=self.events.ParmTupleChanged,parm_tuple=node.parm('hitN'))
            self.drain();save.assert_not_called()

    def test_callbacks_and_pending_work_are_invalidated_on_clear(self):
        root=self.create();shot=h.load(root).shots[0];node=h.tagged(root,'render_native:'+shot.id);aovs.watch(root)
        node.parm('hitN').set(1);callback=self.aov_callback(node)
        callback(event_type=self.events.ParmTupleChanged,parm_tuple=node.parm('hitN'));self.assertEqual(len(self.pending),1)
        aovs.clear()
        with patch.object(h,'save') as save:
            self.drain();callback(event_type=self.events.ParmTupleChanged,parm_tuple=node.parm('hitN'));save.assert_not_called()
        self.assertEqual(self.pending,[])

    def test_legacy_replaced_node_callback_is_ignored(self):
        root=self.create();shot=h.load(root).shots[0];node=h.tagged(root,'render_native:'+shot.id);aovs.watch(root)
        callback=self.aov_callback(node);node.setUserData(h.ROLE,'legacy:render_native:'+shot.id);node.parm('hitN').set(1)
        callback(event_type=self.events.ParmTupleChanged,parm_tuple=node.parm('hitN'));self.assertEqual(self.pending,[])

    def test_quality_edit_observes_only_target_and_does_not_reactivate_or_organize(self):
        root=self.create()
        for i in range(2,9):h.add_shot(root,Shot(name=f'Shot_{i:02d}_A'))
        target=h.load(root).shots[0];h.activate.reset_mock();before=set(self.stage.allSubChildren())
        with patch.object(sh,'snapshot',wraps=sh.snapshot) as snapshot,patch.object(obj_workspace,'sync') as obj,patch.object(h,'organize') as organize:
            h.update_shot(root,replace(target,overrides={'karma.samples':128}))
            self.assertEqual(snapshot.call_count,2)
            self.assertTrue(all(call.args[0]==h.tagged(root,'render_native:'+target.id) for call in snapshot.call_args_list))
            obj.assert_not_called();organize.assert_not_called()
        h.activate.assert_not_called();self.assertEqual(set(self.stage.allSubChildren()),before)

    def test_repeated_render_sync_does_not_rewrite_karma_parameters(self):
        root=self.create();shot=h.load(root).shots[0];node=h.tagged(root,'render_native:'+shot.id);writes=[]
        original=Parm.set
        def record(parm,value,**kwargs):
            if parm.owner==node:writes.append(parm.name())
            return original(parm,value,**kwargs)
        with patch.object(Parm,'set',record):
            for _ in range(10):h.update_output_parameters(root,shot)
        self.assertEqual(writes,[])

    def test_wiring_burst_has_one_snapshot_and_registration_is_not_repeated(self):
        root=self.create();graph.watch(root)
        node=h.tagged(root,'terminal:layout:'+h.load(root).shots[0].id)
        callback=next(cb for events,cb in self.callbacks[node.sessionId()] if self.events.InputRewired in events)
        registered=sum(map(len,self.callbacks.values()))
        with patch.object(graph,'remember',wraps=graph.remember) as remember:
            for _ in range(100):callback(node=node,event_type=self.events.InputRewired)
            self.assertEqual(len(self.pending),1);remember.assert_not_called();self.drain();self.assertEqual(remember.call_count,1)
        for _ in range(10):graph.watch(root)
        self.assertEqual(sum(map(len,self.callbacks.values())),registered)

    def test_pipeline_selection_flags_do_not_trigger_graph_traversal(self):
        root=self.create();pipeline.watch(root)
        node=h.tagged(root,'render_native:'+h.load(root).shots[0].id)
        callback=next(cb for events,cb in self.callbacks[node.sessionId()] if self.events.FlagChanged in events)
        with patch.object(pipeline,'sync') as sync:
            for _ in range(100):callback(node=node,event_type=self.events.FlagChanged)
            self.assertEqual(self.pending,[]);sync.assert_not_called()
            node.bypass(True);callback(node=node,event_type=self.events.FlagChanged)
            self.assertEqual(len(self.pending),1);self.drain();sync.assert_called_once_with(root)

    def test_notify_is_read_only_even_with_disabled_sections(self):
        root=self.create();p=h.load(root);p.base_enabled=False;h.save(root,p)
        with patch.object(pipeline,'sync') as sync:_notify()
        sync.assert_not_called()

    def test_unchanged_metadata_save_does_not_dirty_root(self):
        root=self.create();p=h.load(root)
        with patch.object(root,'setUserData',wraps=root.setUserData) as write:h.save(root,p)
        write.assert_not_called()

    def test_global_crypto_propagation_writes_project_metadata_once(self):
        root=self.create()
        for i in range(2,5):h.add_shot(root,Shot(name=f'Shot_{i:02d}_A'))
        shot=h.load(root).shots[0]
        with patch.object(h,'save',wraps=h.save) as save:aovs.apply(root,shot.id,{},True,False)
        self.assertEqual(save.call_count,1)
        self.assertTrue(all(s.cryptomatte for s in h.load(root).shots))

    def test_cpu_sample_discovery_does_not_rescan_the_parameter_interface(self):
        root=self.create();node=h.tagged(root,'render_native:'+h.load(root).shots[0].id)
        sh.clear_native_cache()
        with patch.object(node,'parms',wraps=node.parms) as scan:
            for _ in range(20):self.assertEqual(sh.sampling_parm(node,'cpu').name(),'samples')
        self.assertEqual(scan.call_count,1)

    def test_adding_a_flat_shot_synchronizes_tops_once(self):
        root=self.create()
        with patch.object(batch,'sync_all_shots',wraps=batch.sync_all_shots) as sync:
            h.add_shot(root,Shot(name='Shot_02_A'))
        self.assertEqual(sync.call_count,1)

    def test_same_context_option_does_not_reactivate(self):
        root=self.create();p=h.load(root);h.activate.reset_mock()
        with patch.object(h.hou,'isUIAvailable',return_value=True,create=True),patch.object(h.hou,'contextOption',return_value=p.active,create=True):h._context_changed(p.option)
        h.activate.assert_not_called()


class AuditQtTests(FlatGraphTests):
    @classmethod
    def setUpClass(cls):cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    def tearDown(self):
        for widget in self.app.topLevelWidgets():widget.close();widget.deleteLater()
        self.app.sendPostedEvents(None,QtCore.QEvent.DeferredDelete);self.app.processEvents()
    def test_unchanged_panel_refresh_does_not_clone_or_rebuild_rows(self):
        from soulshot.ui import Panel
        self.create()
        with patch.object(h,'subscribe'),patch.object(h,'unsubscribe'):
            panel=Panel();rows=[panel.table.topLevelItem(i) for i in range(panel.table.topLevelItemCount())]
            with patch.object(h,'load',side_effect=AssertionError('unnecessary metadata clone')):
                for _ in range(20):panel.refresh()
            self.assertEqual([panel.table.topLevelItem(i) for i in range(panel.table.topLevelItemCount())],rows)
            panel.close()


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(cls(name) for cls in (AuditTests,AuditQtTests) for name in cls.__dict__ if name.startswith('test_'))
