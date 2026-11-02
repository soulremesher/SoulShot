"""Rig assignment/preservation regressions with HOM doubles, not native cooks."""
import json
import unittest
from dataclasses import replace
from unittest.mock import patch
import test_adapters
from test_flat_graph import FlatGraphTests,Node
from soulshot import houdini as h,characters,obj_workspace
from soulshot.model import Character,Shot,Project

class RigImportTests(unittest.TestCase):
    def setUp(self):
        self.fixture=FlatGraphTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.root=self.fixture.create()
        h.add_shot(self.root,Shot(name='Shot_01_B'))
        self.obj=Node(None,'objnet','obj')
        lookup=h.hou.node
        from types import SimpleNamespace
        category=Node.childTypeCategory
        def child_category(node):
            c=category(node)
            return SimpleNamespace(name=c.name,nodeTypes=lambda:{**c.nodeTypes(),'lopimport':None})
        def node(path):
            if path=='/obj':return self.obj
            return lookup(path)
        for p in (patch.object(Node,'childTypeCategory',child_category),patch.object(h.hou,'node',side_effect=node),
                  patch.object(Node,'setRenderFlag',lambda n,v:None,create=True),
                  patch.object(obj_workspace,'organize'),patch.object(obj_workspace,'show_shot')):
            p.start();self.addCleanup(p.stop)
        for shot in h.load(self.root).shots:
            h.tag(self.obj.createNode('lopimportcam',shot.name),h.load(self.root),'obj_mirror:'+shot.id)
    def role(self,role):
        return next(n for n in self.obj.allSubChildren() if n.userData(h.ROLE)==role)
    def test_per_character_per_assigned_shot_no_duplicate_and_no_wiring(self):
        a=Character('Father','$ASSETS/Father.usd',rig_path='$RIGS/Father.bgeo.sc')
        b=Character('Girl','$ASSETS/Girl.usd',rig_path='$RIGS/Girl.bgeo.sc')
        characters.upsert(self.root,a);characters.upsert(self.root,b)
        shots=h.load(self.root).shots
        for shot in shots:characters.assign(self.root,shot.id,a.id,True)
        characters.assign(self.root,shots[0].id,b.id,True)
        for shot in shots:
            node=self.role('obj_rig:'+a.id+':'+shot.id)
            self.assertEqual(node.name(),'RIG_Father');self.assertEqual(node.parm('file').unexpandedString(),a.rig_path)
            self.assertEqual(node.parent(),self.role('obj_animation:'+shot.id));self.assertEqual(node.inputs(),())
        self.assertEqual(len([n for n in self.obj.allSubChildren() if (n.userData(h.ROLE) or '').startswith('obj_rig:')]),3)
        snapshot={n:(n.position(),n.inputs()) for n in self.obj.allSubChildren()}
        obj_workspace.sync(self.root);obj_workspace.sync(self.root)
        self.assertEqual(snapshot,{n:(n.position(),n.inputs()) for n in self.obj.allSubChildren()})
    def test_path_change_rename_and_user_overrides(self):
        c=Character('Father','$ASSETS/Father.usd',rig_path='$RIGS/old.bgeo.sc')
        characters.upsert(self.root,c);shots=h.load(self.root).shots
        for s in shots:characters.assign(self.root,s.id,c.id,True)
        first=self.role('obj_rig:'+c.id+':'+shots[0].id);second=self.role('obj_rig:'+c.id+':'+shots[1].id)
        second.parm('file').set('$ARTIST/custom.bgeo.sc')
        artist=first.parent().createNode('null','MY_ANIMATION');artist.setInput(0,first)
        first.setPosition((7,-12))
        characters.upsert(self.root,replace(c,name='Dad',rig_path='$RIGS/new.bgeo.sc'))
        self.assertEqual(first.name(),'RIG_Dad');self.assertEqual(first.parm('file').unexpandedString(),'$RIGS/new.bgeo.sc')
        self.assertEqual(second.parm('file').unexpandedString(),'$ARTIST/custom.bgeo.sc')
        self.assertEqual(artist.inputs(),(first,));self.assertEqual(first.position(),(7,-12))
        self.assertIn('customized rig path preserved',self.root.userData('soulshot.obj_warnings'))
        characters.assign(self.root,shots[0].id,c.id,False)
        self.assertFalse(first.destroyed);self.assertEqual(artist.inputs(),(first,))
        characters.assign(self.root,shots[0].id,c.id,True)
        self.assertIs(first,self.role('obj_rig:'+c.id+':'+shots[0].id))
    def test_old_data_and_optional_rig(self):
        c=Character('Legacy','$ASSETS/Legacy.usd');p=h.load(self.root);p.characters=[c]
        data=json.loads(p.dumps());data['characters'][0].pop('rig_path')
        self.assertEqual(Project.loads(json.dumps(data)).characters[0].rig_path,'')
        characters.upsert(self.root,c);shot=h.load(self.root).shots[0]
        characters.assign(self.root,shot.id,c.id,True)
        self.assertEqual(self.role('obj_animation:'+shot.id).children(),())
        characters.upsert(self.root,replace(c,rig_path='$RIGS/legacy.bgeo.sc'))
        self.assertEqual(self.role('obj_rig:'+c.id+':'+shot.id).parm('file').unexpandedString(),'$RIGS/legacy.bgeo.sc')
    def test_save_converts_both_paths_before_configuring_nodes(self):
        roots=[('MON','F:/PROIECTE/2609_MuzeulOrasuluiNecunoscut',True)]
        c=Character('Dad',roots[0][1]+'/usd/Dad.usd',rig_path=roots[0][1]+'/rigs/Dad.bgeo.sc')
        with patch('soulshot.paths.variable_roots',return_value=roots):characters.upsert(self.root,c)
        saved=h.load(self.root).characters[0]
        self.assertEqual(saved.path,'$MON/usd/Dad.usd');self.assertEqual(saved.rig_path,'$MON/rigs/Dad.bgeo.sc')
        source=h.tagged(self.root,characters.source_role(c.id))
        self.assertEqual(characters.file_parm(source).unexpandedString(),saved.path)
        shot=h.load(self.root).shots[0];characters.assign(self.root,shot.id,c.id,True)
        self.assertEqual(self.role('obj_rig:'+c.id+':'+shot.id).parm('file').unexpandedString(),saved.rig_path)

    def test_existing_name_collision_and_repair_preserve_artist_work(self):
        c=Character('Dad','$ASSETS/Dad.usd',rig_path='$RIGS/Dad.bgeo.sc')
        geo=self.obj.createNode('geo','Animation');artist=geo.createNode('file','RIG_Dad')
        artist.parm('file').set('$ARTIST/own.bgeo.sc')
        p=h.load(self.root);p.characters=[c];shot=p.shots[0];shot.characters=[c.id]
        warnings=[];obj_workspace.sync_rigs(p,shot,geo,warnings)
        managed=next(n for n in geo.children() if n.userData(h.ROLE))
        managed.setPosition((11,-7));name=managed.name()
        obj_workspace.sync_rigs(p,shot,geo,warnings)
        self.assertEqual(len(geo.children()),2);self.assertEqual(managed.name(),name)
        self.assertEqual(managed.position(),(11,-7));self.assertEqual(artist.parm('file').unexpandedString(),'$ARTIST/own.bgeo.sc')
        managed.destroy();obj_workspace.sync_rigs(p,shot,geo,warnings)
        self.assertEqual(len(geo.children()),2);self.assertFalse(artist.destroyed)

    def test_failed_new_file_is_removed_without_deleting_artist_nodes(self):
        c=Character('Dad','$ASSETS/Dad.usd',rig_path='$RIGS/Dad.bgeo.sc')
        geo=self.obj.createNode('geo','Animation');artist=geo.createNode('null','KEEP')
        from test_flat_graph import Parm
        original=Parm.set
        def fail(parm,value,**kwargs):
            if parm.name()=='file':raise RuntimeError('injected failure')
            return original(parm,value,**kwargs)
        p=h.load(self.root);p.characters=[c];s=p.shots[0];s.characters=[c.id];warnings=[]
        with patch.object(Parm,'set',fail):obj_workspace.sync_rigs(p,s,geo,warnings)
        self.assertEqual(geo.children(),(artist,));self.assertIn('injected failure',warnings[0])

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(RigImportTests)
