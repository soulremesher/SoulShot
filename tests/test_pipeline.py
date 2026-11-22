"""Behavioral coverage with HOM doubles; no claims of live Houdini validation."""
import json
import unittest
from dataclasses import replace
from unittest.mock import patch, Mock
from pathlib import Path
from test_flat_graph import FlatGraphTests, Node
from soulshot import houdini as h, pipeline, autofocus, batch, theme
from soulshot.model import Shot, Project


class PipelineTests(FlatGraphTests):
    def setUp(self):
        super().setUp()
        pipeline.clear()

    def test_new_and_legacy_shots_default_to_all_sections_on(self):
        root=self.create();project=h.load(root)
        self.assertTrue(all(pipeline.enabled(project.shots[0],k) for k in pipeline.KEYS))
        self.assertFalse(project.shots[0].autofocus)
        data=json.loads(project.dumps())
        del data['shots'][0]['sections_enabled'];del data['shots'][0]['autofocus']
        old=Project.loads(json.dumps(data))
        self.assertTrue(all(pipeline.enabled(old.shots[0],k) for k in pipeline.KEYS))
        self.assertFalse(old.shots[0].autofocus)

    def test_section_toggle_restores_all_prior_states_and_keeps_wires(self):
        root=self.create();shot=h.load(root).shots[0]
        membership=pipeline.groups(root)
        before={n:(n.inputs(),n.position()) for n in self.stage.allSubChildren()}
        for key in pipeline.TOGGLE_KEYS:
            nodes=membership[shot.id,key]
            self.assertTrue(nodes,key)
            original={n:n.isBypassed() for n in nodes}
            selected=next(iter(nodes));selected.bypass(True);original[selected]=True
            outside={n:n.isBypassed() for n in self.stage.allSubChildren() if n not in nodes}
            pipeline.set_enabled(root,shot.id,key,False)
            self.assertTrue(all(n.isBypassed() for n in nodes),key)
            self.assertEqual(outside,{n:n.isBypassed() for n in outside})
            pipeline.set_enabled(root,shot.id,key,True)
            self.assertEqual(original,{n:n.isBypassed() for n in nodes},key)
            self.assertTrue(all(n.userData(pipeline.SNAPSHOT) is None for n in nodes))
        self.assertEqual(before,{n:(n.inputs(),n.position()) for n in before})

    def test_other_shots_and_shared_branches_are_untouched(self):
        root=self.create();first=h.load(root).shots[0]
        second=Shot(name='Shot_02_A');h.add_shot(root,second)
        shared=self.stage.createNode('null','COMMON_ARTIST_SOURCE')
        for shot in (first,second):
            end=h.tagged(root,'terminal:layout:'+shot.id)
            merge=self.stage.createNode('merge',shot.name+'_ARTIST_MERGE')
            merge.setInput(0,end.inputs()[0]);merge.setInput(1,shared);end.setInput(0,merge)
        second_nodes=pipeline.groups(root)[second.id,'layout']
        baseline={n:n.isBypassed() for n in second_nodes}
        pipeline.set_enabled(root,first.id,'layout',False)
        self.assertFalse(shared.isBypassed())
        self.assertEqual(baseline,{n:n.isBypassed() for n in second_nodes})

    def test_new_nodes_in_disabled_section_and_moved_nodes_restore(self):
        root=self.create();shot=h.load(root).shots[0]
        pipeline.set_enabled(root,shot.id,'layout',False)
        out=h.tagged(root,'terminal:layout:'+shot.id)
        artist=self.stage.createNode('xform','ARTIST_NEW')
        source=out.inputs()[0];artist.setInput(0,source);out.setInput(0,artist)
        pipeline.sync(root)
        self.assertTrue(artist.isBypassed())
        self.assertFalse(json.loads(artist.userData(pipeline.SNAPSHOT))['state'])
        out.setInput(0,source);artist.setInput(0,None)
        pipeline.sync(root)
        self.assertFalse(artist.isBypassed())
        self.assertIsNone(artist.userData(pipeline.SNAPSHOT))

    def test_dynamic_callback_applies_after_connection(self):
        from PySide6 import QtCore
        import types
        root=self.create();shot=h.load(root).shots[0];callbacks=[];pending=[]
        events=types.SimpleNamespace(ChildCreated=1,InputRewired=2,FlagChanged=3)
        with patch.object(h.hou,'nodeEventType',events,create=True), \
             patch.object(Node,'addEventCallback',lambda n,e,cb:callbacks.append(cb),create=True), \
             patch.object(QtCore.QTimer,'singleShot',side_effect=lambda t,fn:pending.append(fn)):
            pipeline.set_enabled(root,shot.id,'layout',False)
            out=h.tagged(root,'terminal:layout:'+shot.id)
            artist=self.stage.createNode('xform','CREATED_AFTER_DISABLE')
            artist.setInput(0,out.inputs()[0]);out.setInput(0,artist)
            callbacks[0](event_type=1)
            callbacks[0](event_type=2)
            self.assertEqual(len(pending),1)
            pending.pop()()
            self.assertTrue(artist.isBypassed())

    def test_persisted_state_survives_runtime_cache_clear(self):
        root=self.create();shot=h.load(root).shots[0]
        nodes=pipeline.groups(root)[shot.id,'layout']
        prior={n:n.isBypassed() for n in nodes}
        pipeline.set_enabled(root,shot.id,'layout',False)
        text=root.userData(h.DATA)
        pipeline.clear();root.setUserData(h.DATA,text);pipeline.sync(root)
        self.assertFalse(pipeline.enabled(h.load(root).shot(shot.id),'layout'))
        pipeline.set_enabled(root,shot.id,'layout',True)
        self.assertEqual(prior,{n:n.isBypassed() for n in nodes})

    def test_reset_restores_states_even_with_corrupt_project(self):
        root=self.create();shot=h.load(root).shots[0]
        nodes=pipeline.groups(root)[shot.id,'layout'];prior={n:n.isBypassed() for n in nodes}
        pipeline.set_enabled(root,shot.id,'layout',False)
        root.setUserData(h.DATA,'corrupt')
        with patch.object(Node,'userDataDict',lambda n:dict(n.data),create=True), \
             patch.object(Node,'eventCallbacks',lambda n:(),create=True):
            h.reset_project_data()
        self.assertEqual(prior,{n:n.isBypassed() for n in nodes})

    def test_removed_comp_batch_flags_do_not_block_processing(self):
        root=self.create();project=h.load(root);shot=project.shots[0]
        shot.sections_enabled.update(comp=False,batch=False)
        h.save(root,project)
        self.assertTrue(pipeline.enabled(shot,'comp'))
        self.assertTrue(pipeline.enabled(shot,'batch'))
        self.assertEqual(batch.enabled_kinds(shot,'both'),['render'])
        with self.assertRaises(ValueError): pipeline.set_enabled(root,shot.id,'batch',False)

    def test_locked_asset_internals_are_not_modified(self):
        root=self.create();shot=h.load(root).shots[0]
        parent=h.tagged(root,'render_native:'+shot.id)
        internal=parent.createNode('null','LOCKED_INTERNAL')
        with patch.object(Node,'isInsideLockedHDA',lambda n:n is internal,create=True):
            pipeline.set_enabled(root,shot.id,'render',False)
        self.assertTrue(parent.isBypassed())
        self.assertFalse(internal.isBypassed())

    def test_failed_toggle_restores_data_and_any_partial_bypasses(self):
        root=self.create();shot=h.load(root).shots[0]
        nodes=pipeline.groups(root)[shot.id,'layout']
        target=h.tagged(root,'terminal:layout:'+shot.id)
        prior={n:n.isBypassed() for n in nodes};data=root.userData(h.DATA)
        original=Node.bypass
        def fail(node,state):
            if node is target and state: raise RuntimeError('cannot bypass')
            original(node,state)
        with patch.object(Node,'bypass',fail):
            with self.assertRaises(RuntimeError): pipeline.set_enabled(root,shot.id,'layout',False)
        self.assertEqual(data,root.userData(h.DATA))
        self.assertEqual(prior,{n:n.isBypassed() for n in nodes})
        self.assertTrue(all(n.userData(pipeline.SNAPSHOT) is None for n in nodes))

    def test_invalid_section_state_rejected(self):
        with self.assertRaises(ValueError): Shot(sections_enabled={'bogus':False}).validate()
        with self.assertRaises(ValueError): Shot(sections_enabled={'layout':0}).validate()

    def test_focus_helpers_exist_bypassed_with_root_prim_and_literal(self):
        root=self.create();shot=h.load(root).shots[0]
        focus=h.tagged(root,'autofocus_target:'+shot.id)
        camera=h.tagged(root,'camera_anim:'+shot.id)
        wrangle=h.tagged(root,'autofocus:'+shot.id)
        self.assertEqual(focus.name(),'Shot_01_A_FocusTarget')
        self.assertIs(focus.parent(),self.stage)
        self.assertEqual(focus.parm('primpath').evalAsString(),'/Shot_01_A_FocusTarget')
        self.assertIs(camera.inputs()[0],focus)
        self.assertIs(wrangle.inputs()[0],camera)
        self.assertEqual(wrangle.parm('primpattern').evalAsString(),shot.camera)
        self.assertEqual(wrangle.parm('snippet').evalAsString(),autofocus.code('/Shot_01_A_FocusTarget'))
        self.assertNotIn('Focus',wrangle.params)
        self.assertTrue(focus.isBypassed());self.assertTrue(wrangle.isBypassed())

    def test_artist_activation_animation_and_code_survive_edit_and_organize(self):
        root=self.create();shot=h.load(root).shots[0]
        focus=h.tagged(root,'autofocus_target:'+shot.id);wrangle=h.tagged(root,'autofocus:'+shot.id)
        focus.parm('artist_anim').set(72);wrangle.parm('snippet').set('custom code')
        focus.bypass(False);wrangle.bypass(False)
        before=set(self.stage.children())
        h.update_shot(root,replace(shot,description='updated'))
        h.organize(root);h.organize(root)
        self.assertEqual(before,set(self.stage.children()))
        self.assertEqual(wrangle.parm('snippet').evalAsString(),'custom code')
        self.assertEqual(focus.parm('artist_anim').eval(),72)
        self.assertFalse(focus.isBypassed());self.assertFalse(wrangle.isBypassed())

    def test_rename_updates_generated_target_prim_and_literal(self):
        root=self.create();shot=h.load(root).shots[0]
        focus=h.tagged(root,'autofocus_target:'+shot.id);wrangle=h.tagged(root,'autofocus:'+shot.id)
        focus.parm('tz').set(-17)
        h.update_shot(root,replace(shot,name='Shot_03_B'))
        self.assertEqual(focus.name(),'Shot_03_B_FocusTarget')
        self.assertEqual(focus.parm('primpath').evalAsString(),'/Shot_03_B_FocusTarget')
        self.assertEqual(wrangle.parm('snippet').evalAsString(),autofocus.code('/Shot_03_B_FocusTarget'))
        self.assertEqual(wrangle.parm('primpattern').evalAsString(),'/cameras/Shot_03_B')
        self.assertEqual(focus.parm('tz').eval(),-17)

    def test_custom_target_and_literal_survive_rename(self):
        root=self.create();shot=h.load(root).shots[0]
        focus=h.tagged(root,'autofocus_target:'+shot.id);wrangle=h.tagged(root,'autofocus:'+shot.id)
        focus.parm('primpath').set('/artist/target')
        wrangle.parm('snippet').set(autofocus.code('/artist/custom'))
        h.update_shot(root,replace(shot,name='Shot_03_B'))
        self.assertEqual(focus.parm('primpath').evalAsString(),'/artist/target')
        self.assertEqual(wrangle.parm('snippet').evalAsString(),autofocus.code('/artist/custom'))
        h.organize(root)
        self.assertEqual(focus.parm('primpath').evalAsString(),'/artist/target')

    def test_matching_custom_target_and_vex_are_not_adopted_on_repeated_organize(self):
        root=self.create();shot=h.load(root).shots[0]
        focus=h.tagged(root,'autofocus_target:'+shot.id);wrangle=h.tagged(root,'autofocus:'+shot.id)
        focus.parm('primpath').set('/artist/target')
        wrangle.parm('snippet').set(autofocus.code('/artist/target'))
        h.organize(root);h.organize(root)
        h.update_shot(root,replace(shot,name='Shot_04_C'))
        h.organize(root)
        self.assertEqual(focus.parm('primpath').evalAsString(),'/artist/target')
        self.assertEqual(wrangle.parm('snippet').evalAsString(),autofocus.code('/artist/target'))

    def test_shared_palette_updates_existing_frames_and_labels(self):
        root=self.create()
        shot_frame=self.stage.findNetworkBox(root.name()+'__box_lighting')
        comp_frame=self.stage.findNetworkBox(root.name()+'__box_comp')
        base_frame=self.stage.findNetworkBox(root.name()+'__box_base_lighting')
        shot_frame.setColor((0,0,0));comp_frame.setColor((0,0,0));base_frame.setColor((0,0,0))
        h.organize(root)
        self.assertEqual(shot_frame.color,theme.frame_color('lighting'))
        self.assertEqual(base_frame.color,theme.frame_color('lighting'))
        self.assertEqual(comp_frame.color,theme.frame_color('comp'))
        for frame,key in ((shot_frame,'lighting'),(base_frame,'lighting'),(comp_frame,'comp')):
            label=self.stage.findStickyNote(frame.name()+'__label')
            expected=theme.frame_color(key)
            self.assertEqual(label.color,expected)
        self.assertEqual(pipeline.accent('Lighting'),pipeline.color('lighting'))
        self.assertEqual(pipeline.accent('Comp'),pipeline.color('comp'))

    def test_legacy_focus_migrates_without_resetting_animation_or_activation(self):
        root=self.create();shot=h.load(root).shots[0]
        focus=h.tagged(root,'autofocus_target:'+shot.id);wrangle=h.tagged(root,'autofocus:'+shot.id)
        legacy='/SoulShotFocus/focus_'+shot.id
        focus.parm('primpath').set(legacy);focus.parm('tz').set(-20)
        focus.destroyUserData('soulshot.focus_path')
        wrangle.parm('snippet').set(autofocus.VEX);wrangle.parm('Focus').set(legacy)
        focus.bypass(False);wrangle.bypass(False)
        h.organize(root)
        self.assertEqual(focus.parm('primpath').evalAsString(),'/Shot_01_A_FocusTarget')
        self.assertEqual(wrangle.parm('snippet').evalAsString(),autofocus.code('/Shot_01_A_FocusTarget'))
        self.assertEqual(focus.parm('tz').eval(),-20)
        self.assertFalse(focus.isBypassed());self.assertFalse(wrangle.isBypassed())

    def test_legacy_custom_focus_value_becomes_literal(self):
        root=self.create();shot=h.load(root).shots[0]
        wrangle=h.tagged(root,'autofocus:'+shot.id)
        wrangle.parm('snippet').set(autofocus.VEX);wrangle.parm('Focus').set('/artist/Focus')
        autofocus.apply(root,shot)
        self.assertEqual(wrangle.parm('snippet').evalAsString(),autofocus.code('/artist/Focus'))

    def test_focus_prior_states_survive_disabled_camera_section_and_edit(self):
        root=self.create();shot=h.load(root).shots[0]
        focus=h.tagged(root,'autofocus_target:'+shot.id);wrangle=h.tagged(root,'autofocus:'+shot.id)
        focus.bypass(False)
        pipeline.set_enabled(root,shot.id,'camera_anim',False)
        h.update_shot(root,replace(h.load(root).shot(shot.id),description='changed'))
        pipeline.set_enabled(root,shot.id,'camera_anim',True)
        self.assertFalse(focus.isBypassed());self.assertTrue(wrangle.isBypassed())

    def test_missing_helpers_are_added_to_old_shots_without_rebuilding(self):
        root=self.create();shot=h.load(root).shots[0]
        focus=h.tagged(root,'autofocus_target:'+shot.id);wrangle=h.tagged(root,'autofocus:'+shot.id)
        native=h.tagged(root,'camera_anim:'+shot.id)
        for node in self.stage.children():
            for i,source in enumerate(node.inputs()):
                if source==wrangle: node.setInput(i,native)
        native.setInput(0,focus.inputs()[0]);wrangle.destroy();focus.destroy()
        before=set(self.stage.children())
        h.organize(root)
        self.assertEqual(len(set(self.stage.children())-before),2)
        self.assertTrue(h.tagged(root,'autofocus:'+shot.id).isBypassed())
        self.assertTrue(h.tagged(root,'autofocus_target:'+shot.id).isBypassed())
        after={n:(n.inputs(),n.position()) for n in self.stage.children()}
        h.organize(root)
        self.assertEqual(after,{n:(n.inputs(),n.position()) for n in self.stage.children()})

    def test_autofocus_failure_rolls_back_created_nodes_and_wiring(self):
        root=self.create();shot=h.load(root).shots[0]
        focus=h.tagged(root,'autofocus_target:'+shot.id);wrangle=h.tagged(root,'autofocus:'+shot.id)
        native=h.tagged(root,'camera_anim:'+shot.id)
        for node in self.stage.children():
            for i,source in enumerate(node.inputs()):
                if source==wrangle: node.setInput(i,native)
        native.setInput(0,focus.inputs()[0]);wrangle.destroy();focus.destroy()
        before={n:n.inputs() for n in self.stage.children()}
        original=h.node_of
        def fail(parent,types,name):
            if types==('attribwrangle',): raise h.CompatibilityError('missing wrangle')
            return original(parent,types,name)
        with patch.object(h,'node_of',side_effect=fail):
            with self.assertRaises(h.CompatibilityError): autofocus.apply(root,shot)
        self.assertEqual(before,{n:n.inputs() for n in self.stage.children()})

    def test_base_toggle_is_global_persisted_and_restores_artist_states(self):
        root=self.create();h.add_shot(root,Shot(name='Shot_02_A'))
        base_nodes=pipeline.groups(root)[pipeline.BASE_KEY]
        self.assertTrue(base_nodes)
        artist=self.stage.createNode('xform','ARTIST_BASE')
        end=h.tagged(root,'base_terminal:layout:base')
        artist.setInput(0,end.inputs()[0]);end.setInput(0,artist)
        base_nodes=pipeline.groups(root)[pipeline.BASE_KEY]
        original={n:n.isBypassed() for n in base_nodes}
        outside={n:n.isBypassed() for n in self.stage.allSubChildren() if n not in base_nodes}
        wires={n:n.inputs() for n in self.stage.allSubChildren()}
        pipeline.set_base_enabled(root,False)
        self.assertFalse(h.load(root).base_enabled)
        self.assertTrue(all(n.isBypassed() for n in base_nodes))
        self.assertEqual(outside,{n:n.isBypassed() for n in outside})
        pipeline.clear();pipeline.sync(root)
        self.assertFalse(h.load(root).base_enabled)
        pipeline.set_base_enabled(root,True)
        self.assertEqual(original,{n:n.isBypassed() for n in base_nodes})
        self.assertEqual(wires,{n:n.inputs() for n in wires})

    def test_new_base_nodes_respect_disabled_base_and_reset_restores_them(self):
        root=self.create();pipeline.set_base_enabled(root,False)
        end=h.tagged(root,'base_terminal:shading:base')
        artist=self.stage.createNode('xform','NEW_BASE')
        artist.setInput(0,end.inputs()[0]);end.setInput(0,artist)
        pipeline.sync(root);self.assertTrue(artist.isBypassed())
        pipeline.release(root);self.assertFalse(artist.isBypassed())

    def test_failed_base_toggle_is_atomic(self):
        root=self.create();before=root.userData(h.DATA)
        nodes=pipeline.groups(root)[pipeline.BASE_KEY]
        original={n:n.isBypassed() for n in nodes};target=next(n for n in nodes if not n.isBypassed())
        bypass=Node.bypass
        def fail(node,state):
            if node is target and state: raise RuntimeError('base error')
            bypass(node,state)
        with patch.object(Node,'bypass',fail):
            with self.assertRaises(RuntimeError):pipeline.set_base_enabled(root,False)
        self.assertEqual(before,root.userData(h.DATA))
        self.assertEqual(original,{n:n.isBypassed() for n in nodes})

    def test_removed_legacy_comp_snapshot_is_restored(self):
        root=self.create();shot=h.load(root).shots[0]
        node=h.tagged(root,'comp_input:'+shot.id)
        node.setUserData(pipeline.SNAPSHOT,json.dumps({'owner':h.load(root).id,'section':[shot.id,'comp'],'state':False}))
        node.bypass(True);pipeline.sync(root)
        self.assertFalse(node.isBypassed());self.assertIsNone(node.userData(pipeline.SNAPSHOT))

    def test_old_json_defaults_base_to_enabled(self):
        root=self.create();data=json.loads(root.userData(h.DATA));del data['base_enabled']
        self.assertTrue(Project.loads(json.dumps(data)).base_enabled)

    def test_menu_overlay_has_no_native_menu_mutations(self):
        import xml.etree.ElementTree as ET
        root=ET.parse(Path(h.__file__).parents[2]/'MainMenuCommon.xml').getroot()
        self.assertEqual(root.tag,'mainMenu');self.assertEqual(list(root),[])


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(PipelineTests(name) for name in PipelineTests.__dict__ if name.startswith('test_'))
