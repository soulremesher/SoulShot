"""Graph-only regressions; native USD composition is tested separately in Houdini."""
import json
from dataclasses import replace
from unittest.mock import patch
from test_flat_graph import FlatGraphTests, Vec
from soulshot import houdini as h, graph, sections, aovs
from soulshot.model import Shot


class UpgradeTests(FlatGraphTests):
    def test_flow_order_and_migration_preserve_artist_chain(self):
        root=self.create();shot=h.load(root).shots[0]
        self.assertEqual([s[0] for s in h.SECTIONS],['layout','camera_anim','lighting','shading'])
        switch={s:h.tagged(root,'switch:'+s) for s,*_ in h.SECTIONS}
        camera=h.tagged(root,'input:camera_anim:'+shot.id)
        shading=h.tagged(root,'shading:'+shot.id)
        render=h.tagged(root,'render_input:'+shot.id)
        self.assertIs(render.inputs()[0],switch['shading'])
        # Simulate a 0.12.0 scene with an artist node on its camera boundary.
        for node in (camera,switch['camera_anim']): node.setInput(0,None)
        for node in (shading,switch['shading']): node.setInput(0,switch['layout'])
        for node in (camera,switch['camera_anim']): node.setInput(0,switch['shading'])
        render.setInput(0,switch['lighting'])
        custom=self.stage.createNode('xform','KEEP_CAMERA_BOUNDARY')
        custom.setInput(0,switch['shading']);camera.setInput(0,custom)
        custom.parm('artist_value').set(37)
        root.destroyUserData('soulshot.flow_order')
        nodes=set(self.stage.allSubChildren())
        h.organize(root)
        self.assertEqual(nodes,set(self.stage.allSubChildren()))
        self.assertIs(camera.inputs()[0],custom)
        self.assertIs(custom.inputs()[0],switch['layout'])
        self.assertIs(shading.inputs()[0],switch['lighting'])
        self.assertIs(render.inputs()[0],switch['shading'])
        self.assertEqual(custom.parm('artist_value').eval(),37)
        before={n:(n.inputs(),n.position()) for n in nodes}
        h.organize(root)
        self.assertEqual(before,{n:(n.inputs(),n.position()) for n in nodes})

    def test_camera_selection_only_changes_view_camera_and_ignores_stale_request(self):
        from unittest.mock import Mock
        from PySide6 import QtCore
        import types
        root=self.create();shot=h.load(root).shots[0]
        pane=Mock();pane.type.return_value='viewer';pane.isCurrentTab.return_value=True
        pane.pwd.return_value.childTypeCategory.return_value.name.return_value='Lop'
        viewport=pane.selectedViewport();viewport.path_value=''
        viewport.cameraPath.side_effect=lambda:viewport.path_value
        viewport.setCamera.side_effect=lambda value:setattr(viewport,'path_value',value)
        pending=[]
        ui=Mock();ui.paneTabs.return_value=[pane]
        with patch.object(h.hou,'ui',ui,create=True), \
             patch.object(h.hou,'paneTabType',types.SimpleNamespace(SceneViewer='viewer'),create=True), \
             patch.object(h.hou,'Error',RuntimeError,create=True), \
             patch.object(QtCore.QTimer,'singleShot',side_effect=lambda t,fn:pending.append(fn)):
            h.focus_shot_camera(root,shot)
            pending.pop()()
            pane.selectedViewport().setCamera.assert_called_once_with(shot.camera)
            pane.setCurrentNode.assert_not_called();pane.setPwd.assert_not_called()
            h.focus_shot_camera(root,shot)
            project=h.load(root);other=Shot(name='Shot_02_A');project.shots.append(other);project.active=other.id;h.save(root,project)
            pending.pop()()
            self.assertEqual(pane.selectedViewport().setCamera.call_count,1)

    def test_menu_cleanup_preserves_unrelated_context_values(self):
        import json
        options={'soulshot_dead':'uuid','shot':'shot_01','artist_quality':'high'}
        configs={k:'{}' for k in options}
        with patch.object(h.hou,'contextOptionNames',lambda:tuple(options),create=True), \
             patch.object(h.hou,'contextOptionConfig',lambda key:configs[key],create=True), \
             patch.object(h.hou,'setContextOptionConfig',lambda key,value:configs.__setitem__(key,value),create=True):
            h.hide_legacy_shot_menu()
        self.assertTrue(json.loads(configs['soulshot_dead'])['hidden'])
        self.assertEqual(configs['shot'],'{}')
        self.assertEqual(options['shot'],'shot_01')

    def test_obj_camera_link_and_clear_preserve_lop_camera_and_wiring(self):
        from unittest.mock import Mock
        from dataclasses import replace
        from soulshot import cameras
        from test_flat_graph import Node
        root=self.create();shot=h.load(root).shots[0]
        native=h.tagged(root,'camera_anim:'+shot.id)
        original_prim=native.parm('primpath').evalAsString()
        native.parm('artist_animation').set(42)
        terminal=h.tagged(root,'terminal:camera_anim:'+shot.id)
        edit=self.stage.createNode('xform','ARTIST_CAMERA_EDIT')
        edit.setInput(0,native);terminal.setInput(0,edit)
        source=Mock();source.path.return_value='/obj/rig/cam1';source.name.return_value='cam1'
        original_node_of=h.node_of
        def make_node(parent,types,name):
            if types==('sceneimport::2.0',): return parent.createNode(types[0],name)
            return original_node_of(parent,types,name)
        with patch.object(cameras,'validate_source',return_value=source),patch.object(h,'node_of',side_effect=make_node):
            h.update_shot(root,replace(shot,obj_camera=source.path()))
            linked=h.load(root).shot(shot.id)
            importer=h.tagged(root,'obj_camera:'+shot.id)
            self.assertEqual(linked.camera,'/cameras/Shot_01_A_OBJ/cam1')
            self.assertEqual(importer.parm('objects').evalAsString(),source.path())
            self.assertIs(edit.inputs()[0],importer)
            self.assertIs(importer.inputs()[0],native)
            self.assertIs(terminal.inputs()[0],h.tagged(root,'animation_cache:'+shot.id))
            self.assertIs(terminal.inputs()[0].inputs()[0],edit)
            h.update_shot(root,replace(linked,name='Shot_03_A'))
            self.assertTrue(importer.name().startswith('Shot_03_A'))
            self.assertEqual(h.load(root).shot(shot.id).camera,'/cameras/Shot_03_A_OBJ/cam1')
            h.update_shot(root,replace(h.load(root).shot(shot.id),obj_camera=''))
            self.assertEqual(h.load(root).shot(shot.id).camera,original_prim)
            self.assertTrue(importer.isBypassed())
            self.assertEqual(native.parm('artist_animation').eval(),42)
            self.assertIs(edit.inputs()[0],importer)
            h.update_shot(root,replace(h.load(root).shot(shot.id),obj_camera=source.path()))
            self.assertIs(h.tagged(root,'obj_camera:'+shot.id),importer)
            self.assertFalse(importer.isBypassed())

    def test_invalid_obj_camera_does_not_change_project(self):
        from dataclasses import replace
        root=self.create();shot=h.load(root).shots[0]
        before=root.userData(h.DATA)
        with self.assertRaises(ValueError):
            h.update_shot(root,replace(shot,obj_camera='/obj/does_not_exist'))
        self.assertEqual(root.userData(h.DATA),before)

    def test_reset_damaged_project_keeps_nodes_wires_and_artist_data(self):
        from test_flat_graph import Node
        root=self.create();project=h.load(root)
        switch=h.tagged(root,'switch:layout')
        switch.parm('input').set(1)
        self.existing.setUserData('artist.note','keep me')
        root.setUserData(h.DATA,'{broken JSON')
        ours=lambda **kw:None
        artist=lambda **kw:None
        graph._watchers[(root.sessionId(),self.stage.sessionId())]=ours
        callbacks={self.stage:[((1,),ours),((1,),artist)]}
        options={project.option:'old','artist_option':'keep'}
        before={n:(n.inputs(),n.position(),n.name()) for n in self.stage.allSubChildren()}
        boxes=tuple(self.stage.networkBoxes())
        with patch.object(Node,'userDataDict',lambda n:dict(n.data),create=True), \
             patch.object(Node,'eventCallbacks',lambda n:tuple(callbacks.get(n,())),create=True), \
             patch.object(Node,'removeEventCallback',lambda n,e,c:callbacks[n].remove((e,c)),create=True), \
             patch.object(h.hou,'contextOptionNames',lambda:tuple(options),create=True), \
             patch.object(h.hou,'removeContextOption',lambda name:options.pop(name),create=True):
            h.reset_project_data()
            h.reset_project_data()  # Recovery is repeatable.
        self.assertEqual(before,{n:(n.inputs(),n.position(),n.name()) for n in self.stage.allSubChildren()})
        self.assertEqual(boxes,tuple(self.stage.networkBoxes()))
        self.assertEqual(callbacks[self.stage],[((1,),artist)])
        self.assertEqual(options,{'artist_option':'keep'})
        self.assertEqual(self.existing.userData('artist.note'),'keep me')
        self.assertFalse(h.projects())
        self.assertEqual(switch.parm('input').evalAsInt(),1)
        self.assertEqual(switch.parm('ss_shot_ids').evalAsString(),'[]')
        self.assertFalse(any(k.startswith('soulshot.') for n in self.stage.allSubChildren() for k in n.data))
        fresh=self.create()
        self.assertNotEqual(h.load(fresh).id,project.id)

    def test_reset_after_manual_node_deletion_clears_orphan_context(self):
        from test_flat_graph import Node
        root=self.create();option=h.load(root).option
        root.destroy()
        options={option:'orphan'}
        with patch.object(Node,'userDataDict',lambda n:dict(n.data),create=True), \
             patch.object(Node,'eventCallbacks',lambda n:(),create=True), \
             patch.object(h.hou,'contextOptionNames',lambda:tuple(options),create=True), \
             patch.object(h.hou,'removeContextOption',lambda name:options.pop(name),create=True):
            h.reset_project_data()
        self.assertFalse(options)
        self.assertFalse(h.projects())
        self.assertIsNotNone(self.create())

    def test_short_branches_stay_close_to_nested_merges(self):
        root=self.create();shot=h.load(root).shots[0]
        end=h.tagged(root,'terminal:layout:'+shot.id)
        previous=end.inputs()[0]
        for i in range(8):
            node=self.stage.createNode('xform','LONG_'+str(i))
            node.setInput(0,previous);previous=node
        merge=self.stage.createNode('merge','LOWER_MERGE')
        merge.setInput(0,previous);end.setInput(0,merge)
        nested=self.stage.createNode('merge','SIDE_MERGE')
        merge.setInput(1,nested)
        source=self.stage.createNode('null','SIDE_SOURCE')
        edit=self.stage.createNode('xform','SIDE_EDIT')
        edit.setInput(0,source);nested.setInput(0,edit)
        short=self.stage.createNode('null','SHORT_SOURCE')
        nested.setInput(1,short)
        short.setPosition(Vec((12,0)));nested.setPosition(Vec((5,0)))
        wires={n:n.inputs() for n in self.stage.children()}
        h.organize(root)
        for a,b in ((source,edit),(edit,nested),(short,nested),(nested,merge)):
            self.assertEqual(a.position()[1]-b.position()[1],1.25)
        self.assertEqual(short.position()[0]-nested.position()[0],7)
        self.assertEqual(wires,{n:n.inputs() for n in self.stage.children()})
        before={n:n.position() for n in self.stage.children()}
        h.organize(root)
        self.assertEqual(before,{n:n.position() for n in self.stage.children()})

    def test_branch_with_multiple_consumers_stays_above_earliest_consumer(self):
        root=self.create();shot=h.load(root).shots[0]
        end=h.tagged(root,'terminal:layout:'+shot.id)
        early=self.stage.createNode('merge','EARLY')
        early.setInput(0,end.inputs()[0])
        previous=early
        for i in range(5):
            node=self.stage.createNode('xform','STEP_'+str(i))
            node.setInput(0,previous);previous=node
        late=self.stage.createNode('merge','LATE')
        late.setInput(0,previous);end.setInput(0,late)
        shared=self.stage.createNode('null','SHARED_BRANCH')
        early.setInput(1,shared);late.setInput(1,shared)
        h.organize(root)
        self.assertEqual(shared.position()[1]-early.position()[1],1.25)
        self.assertGreater(shared.position()[1],late.position()[1])

    def test_merge_centered_artist_branch_offsets_preserved_compact_rows(self):
        root=self.create();shot=h.load(root).shots[0]
        entry=h.tagged(root,'layout:'+shot.id);end=h.tagged(root,'terminal:layout:'+shot.id)
        starter=end.inputs()[0]
        merge=self.stage.createNode('merge','ARTIST_MERGE')
        merge.setPosition(entry.position()+Vec((7,-12)))
        merge.setInput(0,starter)
        previous=entry;chain=[]
        for i in range(3):
            node=self.stage.createNode('xform','ARTIST_'+str(i))
            node.setPosition(entry.position()+Vec((12,-4-i*2)))
            node.setInput(0,previous);previous=node;chain.append(node)
        merge.setInput(1,previous);end.setInput(0,merge)
        h.organize(root)
        self.assertEqual(merge.position()[0],entry.position()[0])
        self.assertEqual(starter.position()[0],entry.position()[0])
        for node in chain:self.assertEqual(node.position()[0]-merge.position()[0],5)
        self.assertEqual(chain[0].position()[1]-chain[1].position()[1],1.25)
        self.assertEqual(entry.position()[1]-chain[0].position()[1],2.5)
        self.assertEqual(merge.position()[1]-end.position()[1],2.5)
        before={n:n.position() for n in self.stage.children()}
        h.organize(root)
        self.assertEqual(before,{n:n.position() for n in self.stage.children()})

    def test_sampling_edits_do_not_refresh_shot_panel(self):
        import types
        from test_flat_graph import Node
        root=self.create();callbacks=[]
        events=types.SimpleNamespace(ParmTupleChanged=1,FlagChanged=2)
        with patch.object(h.hou,'nodeEventType',events,create=True), \
             patch.object(Node,'addEventCallback',lambda n,e,cb:callbacks.append(cb),create=True):
            aovs.watch(root)
        h.notify.reset_mock()
        sampling=types.SimpleNamespace(name=lambda:'samples',containingFolders=lambda:('Sampling',))
        for _ in range(20):callbacks[0](parm_tuple=sampling)
        h.notify.assert_not_called()

    def test_aov_discovery_includes_native_pass_outside_common_list(self):
        import types
        from unittest.mock import Mock
        root=self.create();shot=h.load(root).shots[0]
        node=h.tagged(root,'render_native:'+shot.id)
        extra=Mock();extra.name.return_value='new_native_pass'
        extra.parmTemplate.return_value=types.SimpleNamespace(type=lambda:h.hou.parmTemplateType.Toggle,label=lambda:'New pass')
        extra.containingFolders.return_value=('Image Output','AOVs (Render Vars)','Utility')
        extra.evalAsInt.return_value=1
        node.params['new_native_pass']=extra
        with patch.object(node,'parms',return_value=(extra,),create=True):
            aovs.discover(root,shot.id)
            self.assertIn(('new_native_pass','New pass',True),aovs.available(root,shot.id))

    def test_deleted_boundary_with_houdini_splice_is_reinserted(self):
        root=self.create();shot=h.load(root).shots[0]
        for role in ('layout:','terminal:layout:','input:camera_anim:','render_input:','settings:'):
            node=h.tagged(root,role+shot.id);upstream=node.inputs()[0]
            consumers=[(n,i) for n in self.stage.children() for i,v in enumerate(n.inputs()) if v==node]
            graph.remember(root)
            node.destroy()
            for n,i in consumers:n.setInput(i,upstream)
            h.organize(root)
            repaired=h.tagged(root,role+shot.id)
            self.assertIs(repaired.inputs()[0],upstream)
            for n,i in consumers:self.assertIs(n.inputs()[i],repaired)

    def test_summary_does_not_scan_karma_parameters(self):
        root=self.create();shot=h.load(root).shots[0]
        node=h.tagged(root,'render_native:'+shot.id)
        with patch.object(node,'parms',side_effect=AssertionError('Expensive scan'),create=True):
            for _ in range(20):aovs.summary(root,shot.id)

    def test_aov_catalog_is_discovered_once_between_dialog_opens(self):
        root=self.create();shot=h.load(root).shots[0]
        node=h.tagged(root,'render_native:'+shot.id)
        aovs._catalog.pop(node.sessionId(),None)
        with patch.object(node,'parms',return_value=(),create=True) as scan:
            for _ in range(20):aovs.available(root,shot.id)
            self.assertEqual(scan.call_count,1)

    def test_delete_event_preserves_wiring_before_input_disconnect(self):
        import types
        from test_flat_graph import Node
        root=self.create();shot=h.load(root).shots[0]
        end=h.tagged(root,'terminal:layout:'+shot.id)
        switch=h.tagged(root,'switch:layout');source=end.inputs()[0]
        callbacks=[]
        events=types.SimpleNamespace(ChildCreated=1,InputRewired=2,NameChanged=3,BeingDeleted=4)
        with patch.object(h.hou,'nodeEventType',events,create=True), \
             patch.object(Node,'addEventCallback',lambda n,e,cb:callbacks.append(cb),create=True):
            graph.watch(root)
            cb=callbacks[0]
            cb(node=end,event_type=4)
            switch.setInput(1,None);end.setInput(0,None)
            cb(node=switch,event_type=2)
            end.destroy()
        h.organize(root)
        fixed=h.tagged(root,'terminal:layout:'+shot.id)
        self.assertIs(fixed.inputs()[0],source)
        self.assertIs(switch.inputs()[1],fixed)

    def test_copy_render_skips_plain_strings_without_querying_parm_menu(self):
        import types
        from unittest.mock import Mock
        from soulshot.render_settings import copy_render_settings
        root=self.create();a=h.load(root).shots[0];b=Shot(name='Shot_02_A');h.add_shot(root,b)
        source=h.tagged(root,'render_native:'+a.id);target=h.tagged(root,'render_native:'+b.id)
        plain=Mock();plain.name.return_value='custom_text'
        plain.parmTemplate.return_value=types.SimpleNamespace(type=lambda:h.hou.parmTemplateType.String,menuItems=lambda:())
        plain.menuItems.side_effect=RuntimeError('non-menu parameter')
        numeric=Mock();numeric.name.return_value='samples'
        numeric.parmTemplate.return_value=types.SimpleNamespace(type=lambda:'int')
        destination=Mock();destination.isLocked.return_value=False
        with patch.object(source,'parms',return_value=(plain,numeric),create=True), \
             patch.object(target,'parm',return_value=destination), \
             patch('soulshot.settings_houdini.adopt',return_value=h.load(root)), \
             patch.object(h,'configure_native_settings'), patch.object(aovs,'sync_shot'):
            copy_render_settings(root,a.id,b.id)
        plain.menuItems.assert_not_called()
        destination.setFromParm.assert_called_once_with(numeric)

    def test_crypto_extreme_position_is_repaired_and_all_anchors_align(self):
        root=self.create();first=h.load(root).shots[0]
        h.add_shot(root,Shot(name='Shot_02_A'))
        aovs.apply(root,first.id,{},True,True)
        crypto=h.tagged(root,'crypto:'+first.id)
        crypto.setPosition(Vec((4000,-9000)))
        h.tagged(root,'render_input:'+first.id).setPosition(Vec((-800,1000)))
        h.organize(root)
        native=h.tagged(root,'render_native:'+first.id)
        self.assertEqual(crypto.position()[0],native.position()[0])
        self.assertEqual(crypto.inputs()[0].position()[1]-crypto.position()[1],1.25)
        for section in ('layout','shading','camera_anim','lighting','render'):
            starts=[];ends=[]
            for shot in h.load(root).shots:
                start=('render_input' if section=='render' else 'input:camera_anim' if section=='camera_anim' else section)
                end='settings' if section=='render' else 'terminal:'+section
                a=h.tagged(root,start+':'+shot.id);b=h.tagged(root,end+':'+shot.id)
                starts.append(a.position()[1]);ends.append(b.position()[1])
                self.assertEqual(a.position()[0],b.position()[0])
            self.assertEqual(len(set(starts)),1);self.assertEqual(len(set(ends)),1)
        before={n:n.position() for n in self.stage.children()}
        for _ in range(3):h.organize(root)
        self.assertEqual(before,{n:n.position() for n in self.stage.children()})

    def test_construction_restores_update_mode_on_failure(self):
        import types
        modes=[]
        @h.construction
        def fail():
            self.assertEqual(h._building,1)
            raise ValueError('test failure')
        with patch.object(h.hou,'updateModeSetting',return_value='auto',create=True), \
             patch.object(h.hou,'updateMode',types.SimpleNamespace(Manual='manual'),create=True), \
             patch.object(h.hou,'setUpdateMode',side_effect=modes.append,create=True):
            with self.assertRaisesRegex(ValueError,'test failure'):fail()
        self.assertEqual(modes,['manual','auto'])
        self.assertEqual(h._building,0)

    def test_initialize_and_add_shot_with_numeric_prune_parameters(self):
        root=self.create()
        h.add_shot(root,Shot(name='Shot_02_A'))
        for shot in h.load(root).shots:
            prune=h.tagged(root,'starter:layout:PRUNE:'+shot.id)
            self.assertEqual(prune.parm('num_rules').value,0)
            self.assertEqual(prune.parm('pruneunselected').value,0)
            self.assertNotIn('target_prims',prune.params)
            self.assertEqual(h.tagged(root,'starter:shading:MATERIALS:'+shot.id).parm('materials').value,0)
            linker=h.tagged(root,'starter:shading:ASSIGN_MATERIALS:'+shot.id)
            self.assertEqual(linker.parm('num_links').value,0)
            self.assertEqual(linker.parm('num_files').value,0)

    def test_repair_multiple_boundaries_preserves_wires_and_colors(self):
        root=self.create();shot=h.load(root).shots[0]
        roles=['layout:'+shot.id,'terminal:layout:'+shot.id,'input:camera_anim:'+shot.id,'settings:'+shot.id]
        expected={r:(h.tagged(root,r).name(),h.tagged(root,r).inputs()) for r in roles}
        graph.remember(root)
        for role in roles: h.tagged(root,role).destroy()
        h.refresh_project_structure(root)
        for role in roles:
            n=h.tagged(root,role)
            self.assertEqual(n.name(),expected[role][0])
            self.assertEqual(n.color,(0,0,0) if role.startswith(('terminal:','settings:')) else (1,1,1))
            self.assertEqual(n.inputs(),expected[role][1])
        switch=h.tagged(root,'switch:layout')
        self.assertIs(switch.inputs()[1],h.tagged(root,'terminal:layout:'+shot.id))
        before=set(self.stage.children())
        h.refresh_project_structure(root)
        self.assertEqual(before,set(self.stage.children()))

    def test_ambiguous_repair_does_not_overwrite_rewired_port(self):
        root=self.create();shot=h.load(root).shots[0]
        end=h.tagged(root,'terminal:layout:'+shot.id)
        switch=h.tagged(root,'switch:layout')
        end.destroy()
        custom=self.stage.createNode('null','MANUAL_REPLACEMENT')
        switch.setInput(1,custom)
        h.refresh_project_structure(root)
        self.assertIs(switch.inputs()[1],custom)
        self.assertIn('check its wiring',root.userData('soulshot.warnings'))

    def test_missing_anchor_without_snapshot_reports_without_guessing(self):
        root=self.create();shot=h.load(root).shots[0]
        root.destroyUserData(graph.SNAPSHOT)
        h.tagged(root,'layout:'+shot.id).destroy()
        h.refresh_project_structure(root)
        entry=h.tagged(root,'layout:'+shot.id)
        self.assertIs(entry.inputs()[0],root)
        self.assertIs(h.tagged(root,'starter:layout:PRUNE:'+shot.id).inputs()[0],entry)

    def test_wide_branches_group_translation_shared_nodes_and_no_compaction(self):
        root=self.create();first=h.load(root).shots[0]
        second=Shot(name='Shot_02_A');h.add_shot(root,second)
        entry=h.tagged(root,'layout:'+first.id);end=h.tagged(root,'terminal:layout:'+first.id)
        merge=self.stage.createNode('merge','ART_MERGE')
        merge.setInput(0,end.inputs()[0]);merge.setPosition(entry.position()+Vec((14,-7)))
        side=self.stage.createNode('null','ART_SIDE')
        side.setPosition(entry.position()+Vec((24,-4)))
        merge.setInput(1,side);end.setInput(0,merge)
        delta=side.position()-merge.position()
        h.organize(root)
        self.assertGreater(side.position()[1],merge.position()[1])
        next_entry=h.tagged(root,'layout:'+second.id)
        self.assertGreater(next_entry.position()[0],side.position()[0]+side.size()[0])
        for section,*_ in h.SECTIONS:
            role=('input:camera_anim' if section=='camera_anim' else section)+':'+second.id
            self.assertEqual(h.tagged(root,role).position()[0],next_entry.position()[0])
        before={n:n.position() for n in self.stage.children()}
        h.organize(root)
        self.assertEqual(before,{n:n.position() for n in self.stage.children()})
        x=next_entry.position()[0];side.destroy();h.organize(root)
        self.assertLessEqual(next_entry.position()[0],x)

    def test_shading_upgrade_and_defaults_are_not_recreated_by_organize(self):
        root=self.create()
        shading=h.tagged(root,'switch:shading')
        layout=h.tagged(root,'switch:lighting')
        for node in self.stage.children():
            for index,source in enumerate(node.inputs()):
                if source==shading: node.setInput(index,layout)
        for node in tuple(h.managed_nodes(root)):
            if 'shading' in (node.userData(h.ROLE) or ''): node.destroy()
        shot=h.load(root).shots[0]
        camera=h.tagged(root,'render_input:'+shot.id)
        source=camera.inputs()[0]
        custom=self.stage.createNode('null','CUSTOM_AFTER_LAYOUT')
        custom.setInput(0,source);camera.setInput(0,custom)
        h.refresh_project_structure(root)
        self.assertIs(camera.inputs()[0],custom)
        self.assertIs(custom.inputs()[0],h.tagged(root,'switch:shading'))
        self.assertIs(h.tagged(root,'switch:shading').inputs()[0],source)
        prune=h.tagged(root,'starter:layout:PRUNE:'+shot.id)
        prune.destroy();h.organize(root)
        self.assertIsNone(graph.optional(root,'starter:layout:PRUNE:'+shot.id))
        sections.defaults(root,h.load(root).shot(shot.id),'layout')
        self.assertIsNotNone(graph.optional(root,'starter:layout:PRUNE:'+shot.id))
        for suffix in ('SPOT_LIGHT','AREA_LIGHT','POINT_LIGHT'):
            self.assertTrue(h.tagged(root,'starter:lighting:'+suffix+':'+shot.id).isBypassed())


    def test_aov_native_values_and_crypto_types(self):
        root=self.create();shot=h.load(root).shots[0]
        aovs.apply(root,shot.id,{'albedo':True,'directdiffuse':True},False,True)
        self.assertIn('Albedo',aovs.summary(root,shot.id))
        self.assertEqual(aovs.crypto_state(root,shot.id),(False,True))
        native=h.tagged(root,'render_native:'+shot.id)
        native.parm('albedo').set(0)
        self.assertNotIn('Albedo',aovs.summary(root,shot.id))
        crypto=h.tagged(root,'crypto:'+shot.id);crypto.bypass(True)
        self.assertEqual(aovs.crypto_state(root,shot.id),(False,False))

    def test_organize_leaves_deleted_creative_outputs_deleted(self):
        root=self.create();shot=h.load(root).shots[0]
        aovs.apply(root,shot.id,{},True,True)
        for role in ('render_native:','crypto:','comp:'):
            h.tagged(root,role+shot.id).destroy()
        h.refresh_project_structure(root)
        for role in ('render_native:','crypto:','comp:'):
            self.assertIsNone(graph.optional(root,role+shot.id))

    def test_shared_artist_branch_and_foreign_node_do_not_move(self):
        root=self.create();first=h.load(root).shots[0]
        second=Shot(name='Shot_02_A');h.add_shot(root,second)
        shared=self.stage.createNode('null','SHARED_ASSET')
        shared.setPosition(Vec((125,23)))
        foreign=self.stage.createNode('null','OTHER_TOOL')
        foreign.setUserData(h.OWNER,'another_tool');foreign.setPosition(Vec((115,20)))
        for shot in (first,second):
            end=h.tagged(root,'terminal:layout:'+shot.id)
            merge=self.stage.createNode('merge','LOCAL_MERGE_'+shot.name)
            merge.setInput(0,end.inputs()[0]);merge.setInput(1,shared);merge.setInput(2,foreign)
            merge.setPosition(end.position()+Vec((2,1)));end.setInput(0,merge)
        h.organize(root)
        self.assertEqual(shared.position(),Vec((125,23)))
        self.assertEqual(foreign.position(),Vec((115,20)))



def load_tests(loader,tests,pattern):
    import unittest
    return unittest.TestSuite(UpgradeTests(name) for name in UpgradeTests.__dict__ if name.startswith('test_'))
