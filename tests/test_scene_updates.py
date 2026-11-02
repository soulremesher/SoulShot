import copy
import json
import tempfile
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from test_flat_graph import FlatGraphTests,Node,Parm,Vec
from soulshot import houdini as h,characters,animation,dependencies,render_pipeline as rp,pipeline,graph
from soulshot.model import Character,Project,Shot

class UpdateTests(FlatGraphTests):
    def add_character(self,root,name='Father',path='$ASSETS/Father.usda'):
        c=Character(name,path);characters.upsert(root,c);return c
    def test_old_project_json_has_safe_defaults(self):
        root=self.create();data=json.loads(root.userData(h.DATA));del data['characters']
        for s in data['shots']:del s['characters']
        project=Project.loads(json.dumps(data));self.assertEqual(project.characters,[]);self.assertEqual(project.shots[0].characters,[])
    def test_reference_20_uses_file_entry_menu_and_primpath(self):
        root=self.create()
        from test_flat_graph import Parm
        from types import SimpleNamespace
        menus={'reftype':(('file','payload'),('Reference Inputs','Payload Inputs')),
               'reftype1':(('file','payload','prim'),('Reference File','Payload File','Reference From First Input')),
               'sublayertype':(('filesandinputs','files','inputs'),('Sublayer Files and Inputs','Sublayer Files','Sublayer Inputs'))}
        with patch.object(Parm,'menuItems',lambda parm:menus[parm.name()][0],create=True), \
             patch.object(Parm,'parmTemplate',lambda parm:SimpleNamespace(type=lambda:h.hou.parmTemplateType.String)):
            c=self.add_character(root);characters.assign(root,h.load(root).shots[0].id,c.id,True)
        source=h.tagged(root,characters.source_role(c.id))
        self.assertEqual(source.parm('reftype1').value,'file')
        self.assertEqual(source.parm('primpath1').value,'/Characters/Father')
        self.assertIsNone(source.parm('reftype').value)
    def test_registry_keeps_literal_paths_and_is_disconnected(self):
        root=self.create();before=root.inputs();a=self.add_character(root);b=self.add_character(root,'Daughter','../assets/Daughter.usda')
        for c in (a,b):
            node=h.tagged(root,characters.source_role(c.id));self.assertEqual(node.inputs(),())
            self.assertEqual(characters.file_parm(node).unexpandedString(),c.path)
        self.assertEqual(root.inputs(),before);self.assertEqual(h.load(root).shots[0].characters,[])
    def test_assign_multiple_characters_with_independent_shot_nodes(self):
        root=self.create();a=h.load(root).shots[0];b=Shot(name='Shot_01_B');h.add_shot(root,b)
        father=self.add_character(root);daughter=self.add_character(root,'Daughter','Daughter.usda')
        for c in (father,daughter):characters.assign(root,a.id,c.id,True)
        characters.assign(root,b.id,father.id,True)
        self.assertEqual(set(h.load(root).shot(a.id).characters),{father.id,daughter.id})
        self.assertEqual(h.load(root).shot(b.id).characters,[father.id])
        first=h.tagged(root,characters.reference_role(father.id,a.id));second=h.tagged(root,characters.reference_role(father.id,b.id))
        self.assertIsNot(first,second);self.assertEqual(first.inputs(),())
        self.assertIs(characters.file_parm(first).getReferencedParm(),characters.file_parm(h.tagged(root,characters.source_role(father.id))))
        self.assertEqual(len(h.tagged(root,'char_merge:'+a.id).inputs()),3)
    def test_animation_layers_are_blank_bypassed_before_cache(self):
        root=self.create();shot=h.load(root).shots[0];c=self.add_character(root);characters.assign(root,shot.id,c.id,True)
        anim=h.tagged(root,characters.animation_role(c.id,shot.id));cache=h.tagged(root,'animation_cache:'+shot.id)
        self.assertTrue(anim.isBypassed());self.assertEqual(characters.file_parm(anim).unexpandedString(),'')
        self.assertIs(cache.inputs()[0],anim);self.assertIs(h.tagged(root,'terminal:camera_anim:'+shot.id).inputs()[0],cache);self.assertFalse(cache.isBypassed())
    def test_unassign_reassign_preserves_authored_animation(self):
        root=self.create();shot=h.load(root).shots[0];c=self.add_character(root);characters.assign(root,shot.id,c.id,True)
        anim=h.tagged(root,characters.animation_role(c.id,shot.id));characters.file_parm(anim).set('$ANIM/Father.usda');anim.bypass(False)
        before=set(self.stage.children());characters.assign(root,shot.id,c.id,False)
        self.assertTrue(anim.isBypassed());characters.assign(root,shot.id,c.id,True)
        self.assertFalse(anim.isBypassed());self.assertEqual(characters.file_parm(anim).unexpandedString(),'$ANIM/Father.usda');self.assertEqual(before,set(self.stage.children()))
    def test_remove_registry_entry_preserves_nodes_paths_and_wires(self):
        root=self.create();shot=h.load(root).shots[0];c=self.add_character(root);characters.assign(root,shot.id,c.id,True)
        anim=h.tagged(root,characters.animation_role(c.id,shot.id));characters.file_parm(anim).set('authored.usda')
        before={n:n.inputs() for n in self.stage.children()};characters.remove(root,c.id)
        self.assertEqual(before,{n:n.inputs() for n in self.stage.children()});self.assertEqual(h.load(root).characters,[])
        self.assertTrue(anim.isBypassed());self.assertEqual(characters.file_parm(anim).unexpandedString(),'authored.usda')
    def test_renames_keep_character_namespace_and_animation_path(self):
        root=self.create();shot=h.load(root).shots[0];c=self.add_character(root);characters.assign(root,shot.id,c.id,True)
        anim=h.tagged(root,characters.animation_role(c.id,shot.id));characters.file_parm(anim).set('anim.usda')
        characters.upsert(root,replace(c,name='Dad',path='$NEW/Father.usda'));h.update_shot(root,replace(h.load(root).shot(shot.id),name='Shot_03_C'))
        self.assertIn('Shot_03_C_Dad',anim.name());self.assertEqual(characters.file_parm(anim).unexpandedString(),'anim.usda')
        self.assertEqual(characters.reference_prim(h.tagged(root,characters.reference_role(c.id,shot.id))).evalAsString(),'/Characters/Father')
    def test_registry_assignments_survive_cache_clear_and_json_reload(self):
        root=self.create();shot=h.load(root).shots[0];c=self.add_character(root);characters.assign(root,shot.id,c.id,True)
        data=root.userData(h.DATA);h._node_cache.clear();root.setUserData(h.DATA,data)
        self.assertEqual(h.load(root).shot(shot.id).characters,[c.id]);before=set(self.stage.children());characters.assign(root,shot.id,c.id,True);self.assertEqual(before,set(self.stage.children()))
    def test_repeated_organize_is_stable_with_character_assignments(self):
        root=self.create();shot=h.load(root).shots[0];c=self.add_character(root);characters.assign(root,shot.id,c.id,True)
        before={n:(n.position(),n.inputs()) for n in self.stage.children()}
        h.organize(root);h.organize(root);self.assertEqual(before,{n:(n.position(),n.inputs()) for n in self.stage.children()})
    def test_assignment_failure_rolls_back_data_and_created_nodes(self):
        root=self.create();shot=h.load(root).shots[0];c=self.add_character(root);before={n:n.inputs() for n in self.stage.children()};data=root.userData(h.DATA);original=h.node_of
        def fail(parent,kinds,name):
            if kinds==('sublayer',):raise h.CompatibilityError('missing sublayer')
            return original(parent,kinds,name)
        with patch.object(h,'node_of',side_effect=fail):
            with self.assertRaises(h.CompatibilityError):characters.assign(root,shot.id,c.id,True)
        self.assertEqual(data,root.userData(h.DATA));self.assertEqual(before,{n:n.inputs() for n in self.stage.children()})
    def test_registry_accepts_missing_usd_without_rewriting(self):
        root=self.create()
        with patch('soulshot.paths.variable_roots',return_value=[]):c=self.add_character(root,path=str(Path.cwd()/'missing_asset.usda'))
        self.assertEqual(h.load(root).characters[0].path,c.path);self.assertEqual(dependencies.availability(c.path),'Missing')
    def test_mutation_handles_non_bypassable_stage_containers(self):
        root=self.create();extra=self.stage.createNode('topnet','NON_BYPASSABLE');original=Node.__getattribute__
        def lookup(node,key):
            if key=='isBypassed' and original(node,'key')=='NON_BYPASSABLE':raise AttributeError(key)
            return original(node,key)
        with patch.object(Node,'__getattribute__',lookup):self.add_character(root)
        self.assertIn(extra,self.stage.children())
    def test_disabled_sections_include_new_character_nodes(self):
        root=self.create();shot=h.load(root).shots[0];c=self.add_character(root);pipeline.set_enabled(root,shot.id,'layout',False)
        characters.assign(root,shot.id,c.id,True);pipeline.sync(root)
        ref=h.tagged(root,characters.reference_role(c.id,shot.id));self.assertTrue(ref.isBypassed())
        pipeline.set_enabled(root,shot.id,'layout',True);self.assertFalse(ref.isBypassed())
    def test_cache_relocation_retains_artist_chain_and_settings(self):
        root=self.create();shot=h.load(root).shots[0];cache=h.tagged(root,'animation_cache:'+shot.id);end=h.tagged(root,'terminal:camera_anim:'+shot.id)
        previous=cache.inputs()[0];artist=self.stage.createNode('xform','AFTER_CACHE');artist.setInput(0,cache);end.setInput(0,artist);cache.parm('window').set(7)
        h.organize(root);self.assertIs(end.inputs()[0],cache);self.assertIs(cache.inputs()[0],artist);self.assertIs(artist.inputs()[0],previous);self.assertEqual(cache.parm('window').eval(),7)
    def test_cache_uses_hom_equality_rather_than_python_identity(self):
        root=self.create();shot=h.load(root).shots[0];cache=h.tagged(root,'animation_cache:'+shot.id);before=cache.inputs();original=h.tagged
        class Wrapper:
            def __getattr__(self,key):return getattr(cache,key)
            def __eq__(self,other):return other==cache
        wrapper=Wrapper()
        with patch.object(h,'tagged',side_effect=lambda r,role:wrapper if role=='animation_cache:'+shot.id else original(r,role)):animation.ensure(root,shot)
        self.assertEqual(before,cache.inputs());self.assertNotIn(cache,cache.inputs())
    def test_old_shot_cache_upgrade_creates_only_one_cache(self):
        root=self.create();shot=h.load(root).shots[0];cache=h.tagged(root,'animation_cache:'+shot.id);end=h.tagged(root,'terminal:camera_anim:'+shot.id)
        end.setInput(0,cache.inputs()[0]);cache.destroy();before=set(self.stage.children());h.organize(root)
        self.assertEqual(len(set(self.stage.children())-before),1);h.organize(root);self.assertEqual(len(set(self.stage.children())-before),1)
    def test_existing_artist_tail_cache_is_preserved(self):
        root=self.create();shot=h.load(root).shots[0];cache=h.tagged(root,'animation_cache:'+shot.id);cache.destroyUserData(h.ROLE);cache.destroyUserData(h.OWNER);h._node_cache.clear();cache.parm('window').set(17)
        before=set(self.stage.children());h.organize(root);self.assertEqual(before,set(self.stage.children()));self.assertEqual(cache.parm('window').eval(),17)
    def test_wide_base_lighting_nodes_stay_inside_centered_backdrop(self):
        root=self.create();end=h.tagged(root,'base_terminal:lighting:base');merge=self.stage.createNode('merge','BASE_BRANCH_MERGE');merge.setInput(0,end.inputs()[0]);end.setInput(0,merge)
        for index,x in enumerate((-30,25,40)):
            node=self.stage.createNode('light','BASE_ART_'+str(index));node.setPosition(Vec((x,20)));merge.setInput(index+1,node)
        h.organize(root);frame=self.stage.findNetworkBox(root.name()+'__box_base_lighting')
        for node in frame.items():
            self.assertGreaterEqual(node.position()[0],frame.position()[0]);self.assertLessEqual(node.position()[0]+node.size()[0],frame.position()[0]+frame.size()[0])
        before={n:(n.position(),n.inputs()) for n in self.stage.children()};h.organize(root);self.assertEqual(before,{n:(n.position(),n.inputs()) for n in self.stage.children()})
    def asset(self,root,path='$ASSETS/Father.usda'):
        node=self.stage.createNode('reference','TEST_ASSET');parm=node.parm('filepath1');parm.set(path)
        return dependencies.Asset('Father',path,path,'Unresolved',parm.path(),'Houdini parameter',parm,True)
    def test_prefix_preview_preserves_variables_and_excludes_readonly(self):
        root=self.create();row=self.asset(root,'F:/Assets/Father.usda');readonly=replace(row,editable=False)
        plan=dependencies.preview([row,readonly],'F:/Assets/','$LIB/');self.assertEqual(len(plan),1);self.assertEqual(row.parm.unexpandedString(),row.original)
        dependencies.apply(plan);self.assertEqual(row.parm.unexpandedString(),'$LIB/Father.usda')
    def test_stale_bulk_preview_is_rejected_before_mutation(self):
        root=self.create();row=self.asset(root);other=self.asset(root,'changed.usda');other.parm.set('newer.usda')
        with self.assertRaises(ValueError):dependencies.apply([(row,'new'),(other,'new2')])
        self.assertEqual(row.parm.unexpandedString(),row.original)
    def test_bulk_failure_restores_changed_parameters(self):
        root=self.create();a=self.asset(root);b=self.asset(root,'other.usda');original=Parm.set
        def fail(parm,value,**kwargs):
            if parm==b.parm and value=='broken':raise RuntimeError('locked')
            return original(parm,value,**kwargs)
        with patch.object(Parm,'set',fail):
            with self.assertRaises(RuntimeError):dependencies.apply([(a,'updated'),(b,'broken')])
        self.assertEqual(a.parm.unexpandedString(),a.original)
    def test_collect_defers_disk_access_and_keeps_raw_string(self):
        from types import SimpleNamespace
        root=self.create();row=self.asset(root,'F:/Assets/Father.usda');node=row.parm.node()
        scene=SimpleNamespace(allSubChildren=lambda **kw:(node,))
        template=SimpleNamespace(type=lambda:h.hou.parmTemplateType.String,tags=lambda:{})
        with patch.object(h.hou,'node',return_value=scene,create=True),patch.object(node,'isInsideLockedHDA',return_value=False,create=True),patch.object(node,'globParms',return_value=(row.parm,),create=True),patch.object(node,'type',return_value=type('FileNodeType',(),{'name':lambda _: 'reference','parmTemplates':lambda _: ()})()),patch.object(row.parm,'parmTemplate',return_value=template),patch.object(dependencies,'availability',side_effect=AssertionError('UI disk access')):
            rows=dependencies.collect()
        self.assertEqual(rows[0].original,row.original);self.assertEqual(rows[0].status,'Pending')
    def test_linked_registry_edit_updates_json_and_shot_references(self):
        root=self.create();shot=h.load(root).shots[0];c=self.add_character(root);characters.assign(root,shot.id,c.id,True)
        parm=characters.file_parm(h.tagged(root,characters.source_role(c.id)));row=dependencies.Asset('Father',parm.unexpandedString(),'','Pending',parm.path(),'Houdini parameter',parm,True)
        dependencies.apply([(row,'$NEW/Father.usda')]);self.assertEqual(h.load(root).characters[0].path,'$NEW/Father.usda');self.assertEqual(characters.file_parm(h.tagged(root,characters.reference_role(c.id,shot.id))).evalAsString(),'$NEW/Father.usda')

def load_tests(loader,tests,pattern):return unittest.TestSuite(UpdateTests(n) for n in UpdateTests.__dict__ if n.startswith('test_'))
