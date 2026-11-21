"""Structural regression tests with a minimal HOM double, not live Houdini tests."""
import json
import copy
import sys
import types
import unittest
from unittest.mock import Mock, patch
from contextlib import nullcontext
from dataclasses import replace
from soulshot import houdini as h, batch
from soulshot.model import Project, Shot


class Vec(tuple):
    def __add__(self, other): return Vec(a+b for a,b in zip(self,other))
    def __sub__(self, other): return Vec(a-b for a,b in zip(self,other))


class Parm:
    def __init__(self, name): self.key, self.value = name, None
    def set(self, value, **kwargs):
        if self.key in ('target_prims','num_rules','pruneunselected','materials','num_links','num_files'):
            if type(value) is not int:
                raise TypeError('Cannot set a numeric parm to a non-numeric value: '+self.key)
        self.value = value
        if hasattr(self,'expression_code'):del self.expression_code
    def __deepcopy__(self,memo):
        result=Parm(self.key);memo[id(self)]=result
        for key,value in self.__dict__.items():setattr(result,key,value if key=='owner' or isinstance(value,Parm) else copy.deepcopy(value,memo))
        return result
    def __iter__(self):return iter(())
    def name(self): return self.key
    def setName(self, name, unique_name=False): self.key=name
    def setExpression(self, code, *args, **kwargs):self.expression_code=code
    def deleteAllKeyframes(self): pass
    def lock(self,value): pass
    def rawValue(self):return getattr(self,'expression_code',self.evalAsString())
    def unexpandedString(self):return self.rawValue()
    def isAtDefault(self):return self.value is None and not hasattr(self,'expression_code')
    def evalAsString(self):return self.value.evalAsString() if isinstance(self.value,Parm) else str(self.value or '')
    def evalAsInt(self): return int(self.value or 0)
    def eval(self): return (0,0) if self.key=="resolution" and self.value is None else self.value
    def path(self):return self.owner.path()+'/'+self.key
    def node(self):return self.owner
    def getReferencedParm(self):return self.value if isinstance(self.value,Parm) else self
    def menuItems(self):
        return ('No Denoiser','oidn','optix') if self.key=='denoiser' else ()
    def menuLabels(self):
        return ('No Denoiser','Intel Open Image Denoise','NVIDIA OptiX') if self.key=='denoiser' else ()
    def keyframes(self):return ()
    def containingFolders(self):return ()
    def parmTemplate(self):return types.SimpleNamespace(type=lambda:'string' if self.key in ('denoiser','engine') else 'toggle',tags=lambda:{},label=lambda:{'samples':'Primary Samples','skip_existing':'Skip Existing Frames','override_range':'Override Frame Range','range_start':'File Range Start','range_length':'File Range Length','shift_start':'Shift to Start at Frame','still':'Still Image','linearize':'Linearize Non-linear Images','depth_mode':'File Raster Depth'}.get(self.key,self.key))


class Box:
    def __init__(self,parent,name): self.parent,self.key,self.contents=parent,name,[]
    def name(self): return self.key
    def setComment(self,*args): pass
    def setColor(self,color): self.color=color
    def addItem(self,n):
        if n not in self.contents: self.contents.append(n)
    def items(self): return tuple(n for n in self.contents if not n.destroyed)
    def removeItem(self,n): self.contents.remove(n)
    def fitAroundContents(self):
        points=[n.position() for n in self.items()]
        self.xy=Vec((min(p[0] for p in points)-0.5,min(p[1] for p in points)-0.5))
        self.wh=Vec((max(p[0] for p in points)-self.xy[0]+1,max(p[1] for p in points)-self.xy[1]+1))
    def setAutoFit(self,value): pass
    def position(self): return self.xy
    def size(self): return self.wh
    def setPosition(self,value): self.xy=value
    def setSize(self,value): self.wh=value
    def setBounds(self,bounds): self.xy,self.wh=bounds[0],bounds[1]-bounds[0]
    def destroy(self): self.parent.boxes.remove(self)


class Note(Box):
    def __init__(self, parent, name):
        super().__init__(parent,name)
        self.xy,self.wh=Vec((0,0)),Vec((0,0))
    def setText(self,text): self.text=text
    def setTextSize(self,size): self.text_size=size
    def setDrawBackground(self,value): self.background=value
    def setTextColor(self,color): self.color=color
    def destroy(self): self.parent.notes.remove(self)


class Node:
    serial = 0
    def __init__(self,parent,kind,name):
        Node.serial += 1
        self.sid,self.up,self.kind,self.key = Node.serial,parent,kind,name
        self.kids,self.wires,self.data,self.params,self.boxes = [],[],{},{},[]
        self.xy=Vec((0,0))
        self.destroyed=False
        self.notes=[]
        self.bypassed=False
    def createNode(self,kind,node_name,**kwargs):
        name=node_name
        while any(n.key==name for n in self.kids): name += '1'
        n=Node(self,kind,name); self.kids.append(n)
        if kind in ('karmarendersettings','karmarenderproperties'):n.parm('samples').set(64)
        if kind=='usdrender_rop':n.parm('skip_existing').set(0)
        if kind=='file':
            for key in ('override_range','range_start','range_length','shift_start','still','linearize','depth_mode'):n.parm(key).set(0)
        return n
    def parent(self): return self.up
    def name(self): return self.key
    def setName(self, name, unique_name=False): self.key=name
    def path(self): return (self.up.path() if self.up else '') + '/' + self.key
    def sessionId(self): return self.sid
    def type(self): return types.SimpleNamespace(name=lambda:self.kind)
    def childTypeCategory(self):
        return types.SimpleNamespace(name=lambda:'Cop' if self.kind=='copnet' else 'Lop',
            nodeTypes=lambda:dict.fromkeys(('ropnet','flipbook','createxform','attribwrangle','inlineusd','restructurescenegraph','cache','sublayer','null','switch','camera','pythonscript','usdrender_rop',
                 'light','reference','prune','materiallibrary','materiallinker','karmaphysicalsky','domelight','layerbreak','fetch','editcontextoptions','karmacryptomatte','karmarenderproperties','copnet','topnet','localscheduler','file','cryptomatte','rop_image','ropfetch','pythonprocessor','merge')))
    def setUserData(self,k,v): self.data[k]=v
    def userData(self,k): return self.data.get(k)
    def destroyUserData(self,k): self.data.pop(k,None)
    def children(self): return tuple(self.kids)
    def allSubChildren(self):
        return tuple(n for c in self.kids for n in (c,*c.allSubChildren()))
    def setInput(self,i,n):
        while len(self.wires)<=i: self.wires.append(None)
        self.wires[i]=n
    def inputs(self): return tuple(self.wires)
    def position(self): return self.xy
    def setPosition(self,p): self.xy=Vec(p)
    def setColor(self,color): self.color=color
    def size(self): return Vec((1,0.5))
    def setComment(self,*args): pass
    def setGenericFlag(self,*args): pass
    def setDisplayFlag(self,*args): pass
    def parm(self,n):
        result=self.params.setdefault(n,Parm(n));result.owner=self;return result
    def parms(self):return tuple(self.params.values())
    def parmTuple(self,n): return self.parm(n)
    def parmTemplateGroup(self): return Mock()
    def setParmTemplateGroup(self,*args): pass
    def findNetworkBox(self,name): return next((b for b in self.boxes if b.key==name),None)
    def createNetworkBox(self,name):
        b=Box(self,name); self.boxes.append(b); return b
    def bypass(self,value): self.bypassed=value
    def isBypassed(self): return self.bypassed
    def findStickyNote(self,name): return next((n for n in self.notes if n.key==name),None)
    def createStickyNote(self,name):
        note=Note(self,name); self.notes.append(note); return note
    def networkBoxes(self): return tuple(self.boxes)
    def destroy(self):
        if self.destroyed: return
        for n in tuple(self.kids): n.destroy()
        for sibling in self.up.kids:
            sibling.wires=[None if n==self else n for n in sibling.wires]
        self.up.kids.remove(self)
        self.destroyed=True
    def changeNodeType(self,kind,**kwargs):
        self.kind=kind
        self.params={}
        return self


class FlatGraphTests(unittest.TestCase):
    def setUp(self):
        self.stage=Node(None,'lopnet','stage')
        self.existing=self.stage.createNode('null','MY_EXISTING_SET')
        self.existing.setPosition(Vec((10,5)))
        def copy_nodes(nodes,parent):
            result=[]
            for old in nodes:
                new=parent.createNode(old.kind,old.name()+'_copy')
                new.data=copy.deepcopy(old.data)
                new.params=copy.deepcopy(old.params)
                new.xy=old.xy
                new.wires=list(old.wires)
                if old.kids:
                    children=copy_nodes(old.kids,new)
                    mapping=dict(zip(old.kids,children))
                    for child in children:
                        child.wires=[mapping.get(n,n) for n in child.wires]
                result.append(new)
            return tuple(result)
        self.mock_fps=24.0
        def set_fps(value,**kwargs):self.mock_fps=value
        fake=dict(fps=lambda:self.mock_fps,setFps=set_fps,node=lambda path:next((n for n in (self.stage,*self.stage.allSubChildren()) if n.path()==path),None),
                  copyNodesTo=copy_nodes,contextOptionNames=lambda:(),
                  Vector2=Vec,BoundingRect=lambda a,b:(a,b),Color=lambda x:x,StringParmTemplate=Mock(),
                  exprLanguage=types.SimpleNamespace(Python='python'),
                  undos=types.SimpleNamespace(group=lambda *a:nullcontext()),
                  nodeFlag=types.SimpleNamespace(DisplayComment=1),ObjectWasDeleted=RuntimeError)
        for key,value in fake.items():
            p=patch.object(h.hou,key,value,create=True); p.start(); self.addCleanup(p.stop)
        for key in ('install','notify','publish_options','activate'):
            p=patch.object(h,key); p.start(); self.addCleanup(p.stop)
        p=patch.object(h,'set_menu',lambda parm,labels:parm.set(labels[0])); p.start(); self.addCleanup(p.stop)
        h._node_cache.clear()

    def create(self):
        return h.create_project(Project('Demo','$HIP/render'),self.existing)

    def test_flat_project_camera_outputs_and_batch(self):
        root=self.create()
        shot=h.load(root).shots[0]
        self.assertEqual(root.type().name(),'null')
        self.assertIs(root.inputs()[0],h.tagged(root,'base_terminal:lighting:base'))
        self.assertEqual(h.tagged(root,'base_input:layout:base').inputs(),())
        self.assertEqual(self.existing.position(),(10,5))
        self.assertFalse(any(n.kind=='subnet' for n in self.stage.allSubChildren()))
        for section,*_ in h.SECTIONS:
            branch=h.tagged(root,section+':'+shot.id)
            terminal=h.tagged(root,'terminal:'+section+':'+shot.id)
            switch=h.tagged(root,'switch:'+section)
            self.assertIs(branch.parent(),self.stage)
            self.assertIn(branch,h.section_chain(branch,terminal))
            self.assertIs(switch.inputs()[1],terminal)
        camera=h.tagged(root,'camera_anim:'+shot.id)
        self.assertEqual(camera.kind,'camera')
        self.assertEqual(camera.name(),'Shot_01_A')
        self.assertEqual(camera.parm('primpath').value,'/cameras/Shot_01_A')
        for role,suffix in (('settings','RENDER_OUT'),('render','RENDER'),('comp','COMP')):
            node=h.tagged(root,role+':'+shot.id)
            self.assertIs(node.parent(),self.stage)
            self.assertEqual(node.name(),'Shot_01_A_'+suffix)
        tops=h.tagged(root,'topnet')
        fetches=[n for n in tops.children() if n.kind=='ropfetch']
        self.assertEqual(len(fetches),1)
        self.assertFalse(any(fetches[0].inputs()))
        self.assertFalse(any(n.kind=='pythonscript' for n in h.managed_nodes(root)))
        self.assertEqual(h.tagged(root,'render_native:'+shot.id).parm('picture').value,
                         h.load(root).output(shot))

    def test_failed_build_preserves_existing_stage_nodes(self):
        with patch.object(h,'build_outputs',side_effect=RuntimeError('injected failure')):
            with self.assertRaises(RuntimeError): self.create()
        self.assertEqual(self.stage.children(),(self.existing,))
        self.assertEqual(self.existing.position(),(10,5))
        self.assertFalse(self.existing.destroyed)

    def test_cleanup_does_not_touch_another_project(self):
        first=self.create()
        # Simulate an old multi-project HIP for backward-compatibility cleanup.
        with patch.object(h,'projects',return_value=[]):
            second=h.create_project(Project('Other','$HIP/render'))
        second_nodes=set(h.managed_nodes(second))
        h.destroy_project(first)
        self.assertTrue(second_nodes.issubset(set(self.stage.allSubChildren())))
        self.assertIn(self.existing,self.stage.children())

    def test_only_one_scene_can_be_initialized_per_hip(self):
        self.assertIsNone(h.scene_root())
        root=self.create()
        before=set(self.stage.allSubChildren())
        data=root.userData(h.DATA)
        self.assertIs(h.scene_root(),root)
        with self.assertRaisesRegex(ValueError,'already initialized'):
            h.create_project(Project('Different Scene','$HIP/different_renders'))
        self.assertEqual(set(self.stage.allSubChildren()),before)
        self.assertEqual(root.userData(h.DATA),data)
        # Resolving again uses the current HIP, not the previous root/path.
        h.destroy_project(root)
        self.assertIsNone(h.scene_root())
        replacement=self.create()
        self.assertIs(h.scene_root(),replacement)

    def test_rebuild_tops_replaces_generated_nodes_without_accumulation(self):
        root=self.create()
        first=h.load(root).shots[0]
        h.add_shot(root,Shot(name='Shot_02_A',comp_enabled=True))
        tops=h.tagged(root,'topnet')
        custom=tops.createNode('null','CUSTOM_TASK')
        custom.parm('artist_setting').set(37)
        custom.setPosition(Vec((99,99)))
        scheduler=next(n for n in tops.children() if n.kind=='localscheduler')
        scheduler.parm('artist_scheduler').set(12)
        batch.build(root,None,'both')
        retained_history=batch.history_nodes(tops)
        before=set(tops.children())
        final=batch.rebuild(root,None,'both')
        self.assertEqual(len(tops.children()),14)  # 3 tasks + 2 boundaries + final, 6 history nodes, scheduler/custom
        self.assertEqual(set(tops.children()) & before,{scheduler,custom}|retained_history)
        self.assertEqual(final.name(),'ALL_SHOTS')
        self.assertEqual(len(final.inputs()),1)
        names=sorted(n.name() for n in tops.children())
        batch.rebuild(root,None,'both')
        self.assertEqual(sorted(n.name() for n in tops.children()),names)
        self.assertEqual(len(tops.children()),14)
        self.assertEqual(custom.position(),(99,99))
        self.assertEqual(custom.parm('artist_setting').value,37)
        self.assertEqual(scheduler.parm('artist_scheduler').value,12)
        # Organize corrects TOP layout and remains stable on repeat.
        node=h.tagged(root,'batch_render:'+first.id)
        node.setPosition(Vec((-200,-200)))
        h.organize(root)
        self.assertNotEqual(node.position(),(-200,-200))
        positions={n:n.position() for n in tops.children()}
        h.organize(root)
        self.assertEqual(positions,{n:n.position() for n in tops.children()})

    def test_rebuild_failure_keeps_previous_queue_and_parameters(self):
        root=self.create()
        tops=h.tagged(root,'topnet')
        original=set(tops.children())
        wires={n:n.inputs() for n in original}
        with patch.object(batch,'create_task',side_effect=RuntimeError('injected build failure')):
            with self.assertRaisesRegex(RuntimeError,'injected'):
                batch.rebuild(root)
        self.assertEqual(set(tops.children()),original)
        self.assertEqual({n:n.inputs() for n in original},wires)
        self.assertIsNone(tops.userData('soulshot.queue_scope'))

    def test_rebuild_scope_mode_survive_checkbox_changes_and_organize(self):
        root=self.create();second=Shot(name='Shot_02_A',comp_enabled=True);h.add_shot(root,second)
        batch.rebuild(root,[second.id],'comp');tops=h.tagged(root,'topnet')
        final=h.tagged(root,'all_shots');comp=h.tagged(root,'batch_comp:'+second.id)
        self.assertEqual(final.inputs()[0].inputs(),(comp,));self.assertFalse(any(comp.inputs()))
        with self.assertRaises(ValueError):h.tagged(root,'batch_render:'+second.id)
        h.set_batch_enabled(root,second.id,False,True);h.organize(root)
        self.assertEqual(final.inputs()[0].inputs(),(comp,));self.assertFalse(any(comp.inputs()))
        self.assertEqual(json.loads(tops.userData('soulshot.queue_scope')),[second.id])

    def test_rebuild_preserves_custom_consumers_and_active_jobs(self):
        root=self.create()
        tops=h.tagged(root,'topnet')
        custom=tops.createNode('null','CUSTOM_CONSUMER')
        final=h.tagged(root,'all_shots')
        custom.setInput(0,final)
        original=set(tops.children())
        with self.assertRaisesRegex(ValueError,'custom node'):
            batch.rebuild(root)
        self.assertEqual(set(tops.children()),original)
        self.assertIs(custom.inputs()[0],final)
        custom.setInput(0,None)
        final.getPDGNode=lambda:types.SimpleNamespace(context=types.SimpleNamespace(cooking=True,canceling=False))
        with self.assertRaisesRegex(ValueError,'cook'):
            batch.rebuild(root)
        self.assertEqual(set(tops.children()),original)

    def test_rebuild_empty_selection_keeps_existing_queue(self):
        root=self.create()
        tops=h.tagged(root,'topnet')
        original=set(tops.children())
        with self.assertRaisesRegex(ValueError,'No enabled shots'):
            batch.rebuild(root,[])
        self.assertEqual(set(tops.children()),original)

    def test_submit_comp_preflight_does_not_replace_queue_on_missing_images(self):
        root=self.create()
        shot=h.load(root).shots[0]
        h.set_batch_enabled(root,shot.id,False,True)
        hip=types.SimpleNamespace(path=lambda:'/unused/test.hip',isNewFile=lambda:False)
        with patch.object(h,'validate',return_value=[]), \
             patch.object(h.hou,'hipFile',hip,create=True), \
             patch.object(h.hou,'expandString',lambda path:path,create=True), \
             patch.object(batch.Path,'is_file',return_value=False), \
             patch.object(batch,'rebuild') as rebuild:
            with self.assertRaisesRegex(ValueError,'source renders missing'):
                batch.submit(root,[shot.id],'comp')
            rebuild.assert_not_called()

    def test_render_comp_toggles_update_canonical_stream_without_rebuilding(self):
        root=self.create();shot=h.load(root).shots[0]
        final=h.tagged(root,'all_shots');render=h.tagged(root,'batch_render:'+shot.id)
        self.assertEqual(final.inputs()[0].inputs(),(render,))
        with self.assertRaises(ValueError):h.tagged(root,'batch_comp:'+shot.id)
        history,_=batch.build(root,[shot.id],'render')
        history_wires={n:n.inputs() for n in batch.history_nodes(h.tagged(root,'topnet'))}
        h.set_batch_enabled(root,shot.id,True,True)
        comp=h.tagged(root,'batch_comp:'+shot.id)
        self.assertEqual(final.inputs()[0].inputs(),(comp,));self.assertEqual(comp.inputs(),(render,))
        h.set_batch_enabled(root,shot.id,False,True)
        self.assertEqual(final.inputs()[0].inputs(),(comp,));self.assertFalse(any(comp.inputs()))
        self.assertIs(h.tagged(root,'batch_render:'+shot.id),render)
        h.set_batch_enabled(root,shot.id,False,False)
        self.assertFalse(any(final.inputs()))
        self.assertIs(h.tagged(root,'batch_comp:'+shot.id),comp)
        h.set_batch_enabled(root,shot.id,True,False)
        render=h.tagged(root,'batch_render:'+shot.id)
        self.assertEqual(final.inputs()[0].inputs(),(render,));self.assertFalse(any(render.inputs()))
        self.assertEqual({n:n.inputs() for n in history_wires},history_wires)

    def test_comp_only_selection_in_combined_queue(self):
        root=self.create()
        shot=h.load(root).shots[0]
        h.set_batch_enabled(root,shot.id,False,True)
        tops=h.tagged(root,'topnet')
        before=set(tops.children())
        final,_=batch.build(root,[shot.id],'both')
        fetches=[n for n in tops.children() if n not in before and n.kind=='ropfetch']
        self.assertEqual(len(fetches),1)
        self.assertTrue(fetches[0].userData(h.ROLE).startswith('history_comp:'+shot.id+':'))
        self.assertFalse(any(fetches[0].inputs()))
        self.assertIs(final.inputs()[0].inputs()[0],fetches[0])

    def test_resolution_preset_aspect_and_inherit_reach_native_settings(self):
        root=self.create()
        shot=h.load(root).shots[0]
        native=h.tagged(root,'render_native:'+shot.id)
        h.update_shot(root,replace(shot,width=720,height=576,pixel_aspect=1.0667))
        self.assertEqual(native.parmTuple('resolution').value,(720,576))
        self.assertEqual(native.parm('pixelAspectRatio').value,1.0667)
        h.update_shot(root,replace(h.load(root).shot(shot.id),width=0,height=0,pixel_aspect=0.0))
        scene=h.load(root)
        self.assertEqual(native.parmTuple('resolution').value,(scene.width,scene.height))
        self.assertEqual(native.parm('pixelAspectRatio').value,scene.pixel_aspect)

    def test_legacy_multiple_scenes_are_not_silently_selected_or_modified(self):
        first=self.create()
        with patch.object(h,'projects',return_value=[]):
            second=h.create_project(Project('Legacy Second','$HIP/render'))
        before=set(self.stage.allSubChildren())
        metadata=[n.userData(h.DATA) for n in (first,second)]
        with self.assertRaisesRegex(ValueError,'multiple legacy'):
            h.scene_root()
        self.assertEqual(set(self.stage.allSubChildren()),before)
        self.assertEqual([n.userData(h.DATA) for n in (first,second)],metadata)

    def test_settings_never_write_stage_metadata(self):
        root=self.create()
        shot=h.load(root).shots[0]
        node=h.tagged(root,'settings:'+shot.id)
        stage=Mock()
        stage.GetPrimAtPath.return_value.GetTypeName.return_value='Camera'
        stage.Traverse.return_value=[]
        node.editableStage=lambda:stage
        schema=Mock()
        schema.GetPath.return_value='/Render/SoulShot/settings'
        schema.CreateProductsRel.return_value.GetTargets.return_value=[]
        usd=types.SimpleNamespace(Settings=Mock(),Product=Mock(),Var=Mock())
        for entry in (usd.Settings,usd.Product,usd.Var): entry.Define.return_value=schema
        pxr=types.SimpleNamespace(UsdRender=usd,Sdf=types.SimpleNamespace(Path=str),
                                  Gf=types.SimpleNamespace(Vec2i=lambda x,y:(x,y)))
        with patch.dict(sys.modules,{'pxr':pxr}), \
             patch.object(h.hou,'expandStringAtFrame',lambda s,f:s,create=True), \
             patch.object(h.hou,'frame',lambda:1001,create=True):
            h.author_settings(node)
        for method in ('SetStartTimeCode','SetEndTimeCode','SetFramesPerSecond','SetTimeCodesPerSecond','SetMetadata'):
            getattr(stage,method).assert_not_called()
        schema.CreateCameraRel.return_value.SetTargets.assert_called_once_with([shot.camera])

    def test_failed_second_shot_preserves_first_and_artist_nodes(self):
        root=self.create()
        artist=self.stage.createNode('null','ARTIST_NODE')
        before=set(self.stage.allSubChildren())
        with patch.object(h,'build_outputs',side_effect=RuntimeError('injected failure')):
            with self.assertRaises(RuntimeError):
                h.add_shot(root,Shot(name='Shot_02'))
        self.assertEqual(set(self.stage.allSubChildren()),before)
        self.assertEqual(len(h.load(root).shots),1)
        self.assertFalse(artist.destroyed)

    def test_duplicate_flat_chain_keeps_artist_nodes(self):
        def copy_nodes(nodes,parent):
            result=[]
            for old in nodes:
                new=parent.createNode(old.kind,old.name()+'_copy')
                new.data=copy.deepcopy(old.data)
                new.params=copy.deepcopy(old.params)
                new.xy=old.xy
                new.wires=list(old.wires)
                if old.kids:
                    copies=copy_nodes(old.kids,new)
                    mapping=dict(zip(old.kids,copies))
                    for child in copies:
                        child.wires=[mapping.get(n,n) for n in child.wires]
                result.append(new)
            return tuple(result)
        root=self.create()
        original=h.load(root).shots[0]
        terminal=h.tagged(root,'terminal:layout:'+original.id)
        artist=self.stage.createNode('null','MY_LAYOUT_EDIT')
        artist.setInput(0,terminal.inputs()[0])
        terminal.setInput(0,artist)
        new=h.load(root).duplicate(original.id,'Shot_02')
        with patch.object(h.hou,'copyNodesTo',copy_nodes,create=True):
            h.add_shot(root,new,duplicate_id=original.id)
        new_camera=h.tagged(root,'camera_anim:'+new.id)
        self.assertEqual(new_camera.parm('primpath').value,'/cameras/Shot_02')
        new_end=h.tagged(root,'terminal:layout:'+new.id)
        self.assertIsNot(new_end.inputs()[0],artist)
        self.assertIs(terminal.inputs()[0],artist)
        self.assertEqual(len(h.load(root).shots),2)

    def test_rename_camera_nodes_and_live_batch_paths(self):
        root=self.create()
        original=h.load(root).shots[0]
        h.update_shot(root,replace(original,name='Opening'))
        updated=h.load(root).shots[0]
        self.assertEqual(updated.id,original.id)
        self.assertEqual(updated.key,'Opening')
        self.assertEqual(updated.camera,'/cameras/Opening')
        for role in ('render','settings','comp','render_native','camera_anim'):
            self.assertTrue(h.tagged(root,role+':'+updated.id).name().startswith('Opening'))
        target=h.tagged(root,'render:'+updated.id)
        task=h.tagged(root,'batch_render:'+updated.id)
        self.assertEqual(task.parm('roppath').value,target.path())
        camera=h.tagged(root,'camera_anim:'+updated.id)
        self.assertEqual(camera.parm('primpath').value,updated.camera)

    def test_all_shots_merge_connects_active_streams(self):
        root=self.create()
        second=Shot(name='Shot_02')
        h.add_shot(root,second)
        final=h.tagged(root,'all_shots')
        self.assertEqual(len([n for n in final.inputs() if n]),1)
        self.assertEqual(h.tagged(root,'batch_render:'+second.id).inputs(),(h.tagged(root,'batch_continue:'+h.load(root).shots[0].id),))
        first=h.load(root).shots[0]

    def test_insert_and_rename_sort_without_reconnecting_existing_branches(self):
        root=self.create()
        first=h.load(root).shots[0]
        second=Shot(name='Shot_02_A')
        h.add_shot(root,second)
        switches=[h.tagged(root,'switch:'+section) for section,*_ in h.SECTIONS]
        old_wires=[n.inputs() for n in switches]
        artist=self.stage.createNode('null','ARTIST_LAYOUT')
        entry=h.tagged(root,'layout:'+first.id)
        end=h.tagged(root,'terminal:layout:'+first.id)
        artist.setInput(0,entry)
        artist.parm('artist_value').set(27)
        end.setInput(0,artist)
        original_nodes=set(self.stage.allSubChildren())
        inserted=Shot(name='Shot_01_B',description='Keep these notes',width=800,height=600)
        h.add_shot(root,inserted)
        self.assertEqual([s.name for s in h.load(root).shots],['Shot_01_A','Shot_01_B','Shot_02_A'])
        self.assertTrue(original_nodes.issubset(set(self.stage.allSubChildren())))
        for switch,wires in zip(switches,old_wires):
            self.assertEqual(switch.inputs()[:len(wires)],wires)
            ids=json.loads(switch.parm('ss_shot_ids').evalAsString())
            self.assertEqual(ids,[first.id,second.id,inserted.id])
        old_key=h.load(root).shot(inserted.id).key
        h.update_shot(root,replace(h.load(root).shot(inserted.id),name='Shot_03_A'))
        self.assertEqual([s.id for s in h.load(root).shots],[first.id,second.id,inserted.id])
        self.assertEqual(h.load(root).shot(inserted.id).key,'Shot_03_A')
        self.assertNotEqual(h.load(root).shot(inserted.id).key,old_key)
        self.assertEqual(h.load(root).shot(inserted.id).description,'Keep these notes')
        self.assertIs(end.inputs()[0],artist)
        self.assertEqual(artist.parm('artist_value').value,27)
        xs=[h.tagged(root,'layout:'+s.id).position()[0] for s in h.load(root).shots]
        self.assertEqual(xs,sorted(xs))
        top_ys=[h.tagged(root,'batch_render:'+s.id).position()[1] for s in h.load(root).shots]
        self.assertEqual(top_ys,sorted(top_ys,reverse=True))

    def test_organize_is_idempotent_and_preserves_parameters(self):
        root=self.create()
        h.add_shot(root,Shot(name='Shot_02_A'))
        first=h.load(root).shots[0]
        native=h.tagged(root,'render_native:'+first.id)
        native.parm('quality_test').set(72)
        native.parmTuple('resolution').set((1234,567))
        h.refresh_project_structure(root)
        def snapshot():
            return ([(n.sid,n.name(),n.position(),n.inputs(),
                      {k:('reference',p.value.path()) if isinstance(p.value,Parm) else copy.deepcopy(p.value) for k,p in n.params.items()})
                     for n in self.stage.allSubChildren()],
                    [(b.name(),b.position(),b.size()) for b in self.stage.networkBoxes()],
                    root.userData(h.DATA))
        before=snapshot()
        h.refresh_project_structure(root)
        self.assertEqual(snapshot(),before)
        self.assertEqual(native.parmTuple('resolution').value,(1234,567))
        self.assertEqual(native.parm('quality_test').value,72)
        self.assertFalse(any(n.userData(h.ROLE)=='render_defaults' for n in h.managed_nodes(root)))

    def test_legacy_defaults_are_removed_only_when_no_artist_consumers(self):
        root=self.create()
        defaults=h.make(root,root,('karmarenderproperties',),'RENDER_DEFAULTS',
                        'render_defaults',h.tagged(root,'out:lighting'))
        artist=self.stage.createNode('null','KEEP_LEGACY_CONSUMER')
        artist.setInput(0,defaults)
        h.refresh_project_structure(root)
        self.assertFalse(defaults.destroyed)
        self.assertIs(artist.inputs()[0],defaults)
        artist.setInput(0,None)
        h.refresh_project_structure(root)
        self.assertTrue(defaults.destroyed)

    def test_native_settings_inherit_and_respect_shot_override(self):
        root=self.create()
        first=h.load(root).shots[0]
        shared=h.tagged(root,'render_native:'+first.id)
        shared.parm('quality_test').set(42)
        shot=Shot(name='Shot_02',width=640,height=360)
        h.add_shot(root,shot,duplicate_id=first.id)
        native=h.tagged(root,'render_native:'+shot.id)
        self.assertEqual(native.parm('quality_test').value,42)
        self.assertEqual(native.parmTuple('resolution').value,(640,360))
        self.assertEqual(native.parm('camera').value,'/cameras/Shot_02')
        native.parm('quality_test').set(99)
        h.update_shot(root,replace(h.load(root).shot(shot.id),duration=50))
        self.assertEqual(native.parm('quality_test').value,99)
        self.assertEqual(native.parmTuple('resolution').value,(640,360))

    def test_upgrade_keeps_artist_nodes_and_adds_frames(self):
        root=self.create()
        artist=self.stage.createNode('null','MY_ART')
        h.refresh_project_structure(root)
        self.assertFalse(artist.destroyed)
        frames=self.stage.networkBoxes()
        self.assertTrue(any(b.name().endswith('__box_comp') for b in frames))
        self.assertTrue(all(b.size()[0]>=10 and b.size()[1]>=5 for b in frames if not b.name().endswith(('box_batch','box_preview'))))

    def test_upgrade_replaces_python_with_native_chain(self):
        root=self.create()
        shot=h.load(root).shots[0]
        output=h.tagged(root,'settings:'+shot.id)
        output.kind='pythonscript'
        output.parm('python').set('legacy code')
        render=h.tagged(root,'render:'+shot.id)
        h.refresh_project_structure(root)
        self.assertEqual(output.kind,'null')
        self.assertEqual(output.userData('soulshot.previous_python'),'legacy code')
        self.assertIs(render.inputs()[0],output)
        self.assertIs(output.inputs()[0],h.tagged(root,'render_native:'+shot.id))

    def test_organize_aligns_endpoints_after_adding_longer_chain(self):
        root=self.create()
        first=h.load(root).shots[0]
        entry=h.tagged(root,'layout:'+first.id)
        end=h.tagged(root,'terminal:layout:'+first.id)
        last=entry
        art=[]
        for i in range(4):
            node=self.stage.createNode('null','ART_'+str(i))
            node.setInput(0,last)
            last=node
            art.append(node)
        end.setInput(0,last)
        outside=self.stage.createNode('null','UNRELATED')
        outside.setPosition(Vec((99,33)))
        second=Shot(name='Shot_02')
        h.add_shot(root,second)
        second_entry=h.tagged(root,'layout:'+second.id)
        second_end=h.tagged(root,'terminal:layout:'+second.id)
        self.assertEqual(entry.position()[1],second_entry.position()[1])
        self.assertEqual(end.position()[1],second_end.position()[1])
        self.assertIs(end.inputs()[0],last)
        self.assertTrue(all(end.position()[1]<n.position()[1]<entry.position()[1] for n in art))
        self.assertEqual(outside.position(),(99,33))
        for shot in h.load(root).shots:
            cam=h.tagged(root,'camera_anim:'+shot.id)
            self.assertIs(cam.inputs()[0],h.tagged(root,'autofocus_target:'+shot.id))
            self.assertIs(cam.inputs()[0].inputs()[0],h.tagged(root,'input:camera_anim:'+shot.id))
            native=h.tagged(root,'render_native:'+shot.id)
            self.assertIs(native.inputs()[0],h.tagged(root,'render_input:'+shot.id))

    def test_activation_selects_camera_output_without_resetting_editor(self):
        import ast
        from pathlib import Path
        root=self.create();project=h.load(root)
        shot=replace(project.shots[0],render_start=1040,render_end=1060)
        project.shots[0]=shot;h.save(root,project)
        source=Path(h.__file__).read_text()
        tree=ast.parse(source)
        function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='activate')
        playbar=Mock();playbar.frameRange.return_value=shot.full_range
        playbar.playbackRange.return_value=(shot.start,shot.end)
        ui=Mock()
        fake=types.SimpleNamespace(frame=lambda:shot.start,contextOption=lambda name:shot.id,
             setContextOption=Mock(),isUIAvailable=lambda:True,playbar=playbar,
             playMode=types.SimpleNamespace(Loop='loop'),setFrame=Mock(),ui=ui)
        ns={'__name__':'soulshot.houdini','__package__':'soulshot','_busy':False,'load':h.load,'save':h.save,'_last_frames':{},'hou':fake,'notify':Mock(),'focus_shot_camera':Mock(),'show_camera_output':Mock()}
        exec(compile(ast.Module(body=[function],type_ignores=[]),'activate','exec'),ns)
        from soulshot import viewers
        with patch.object(viewers,'working_context',return_value='stage'),patch.object(viewers,'show_shot') as preview:
            ns['activate'](root,shot.id)
        self.assertFalse(ui.mock_calls)
        preview.assert_called_once_with(root,shot.id,'stage')
        ns['show_camera_output'].assert_not_called()
        fake.setContextOption.assert_not_called()
        fake.setFrame.assert_not_called()
        playbar.setFrameRange.assert_not_called()
        playbar.setPlaybackRange.assert_not_called()


    def test_serial_artist_render_nodes_are_centered_without_rewiring(self):
        root=self.create();shot=h.load(root).shots[0]
        end=h.tagged(root,'settings:'+shot.id);previous=end.inputs()[0]
        chain=[]
        for i,position in enumerate(((0,6),(-8,2),(8,2),(0,-2))):
            node=self.stage.createNode('null','ArtistSerial_'+str(i))
            node.setInput(0,previous);node.setPosition(Vec(position))
            chain.append(node);previous=node
        end.setInput(0,previous)
        wires={n:n.inputs() for n in self.stage.children()}
        h.organize(root)
        self.assertEqual(len({n.position()[0] for n in chain}),1)
        self.assertTrue(all(a.position()[1]>b.position()[1] for a,b in zip(chain,chain[1:])))
        self.assertEqual(wires,{n:n.inputs() for n in self.stage.children()})
        positions={n:n.position() for n in self.stage.children()}
        h.organize(root)
        self.assertEqual(positions,{n:n.position() for n in self.stage.children()})

    def test_backdrop_bounds_are_changed_only_with_contents_detached(self):
        root=self.create()
        original=Box.setBounds
        def resize(frame,bounds):
            self.assertFalse(frame.items(),frame.name())
            return original(frame,bounds)
        with patch.object(Box,'setBounds',resize):
            h.organize(root)
        for frame in self.stage.networkBoxes():
            low=frame.position();high=low+frame.size()
            for node in frame.items():
                p=node.position();q=p+node.size()
                self.assertTrue(low[0]<=p[0] and low[1]<=p[1] and high[0]>=q[0] and high[1]>=q[1],node.name())

    def test_cached_project_loads_are_isolated_and_follow_raw_revisions(self):
        root=self.create();original=root.userData(h.DATA)
        value=h.load(root);sid=value.shots[0].id
        value.shots[0].description='Unsaved edit'
        value.shots[0].sections_enabled['lighting']=False
        value.shots[0].characters.append('not_saved')
        fresh=h.load(root)
        self.assertEqual(fresh.shot(sid).description,'')
        self.assertFalse(fresh.shot(sid).characters)
        self.assertNotIn('lighting',fresh.shot(sid).sections_enabled)
        fresh.shot(sid).description='Saved edit';h.save(root,fresh)
        self.assertEqual(h.load(root).shot(sid).description,'Saved edit')
        root.setUserData(h.DATA,original)
        self.assertEqual(h.load(root).shot(sid).description,'')

    def test_bulk_queue_flags_preserve_other_flags_and_support_overrides(self):
        root=self.create();h.add_shot(root,Shot(name='Shot_02_A'))
        original=h.load(root)
        h.set_queue_flags(root,None,'render_enabled',False)
        self.assertFalse(any(s.render_enabled for s in h.load(root).shots))
        self.assertEqual([s.comp_enabled for s in h.load(root).shots],[s.comp_enabled for s in original.shots])
        sid=original.shots[0].id;h.set_queue_flags(root,[sid],'render_enabled',True)
        self.assertEqual(sum(s.render_enabled for s in h.load(root).shots),1)
        h.set_queue_flags(root,None,'preview_enabled',False)
        self.assertFalse(any(s.preview_enabled for s in h.load(root).shots))
        self.assertEqual(sum(s.render_enabled for s in h.load(root).shots),1)

    def test_bulk_queue_flags_restore_metadata_and_wires_on_failure(self):
        root=self.create();old=root.userData(h.DATA);tops=h.tagged(root,'topnet')
        before=set(tops.children());wires={n:n.inputs() for n in before}
        with patch.object(batch,'sync_all_shots',side_effect=RuntimeError('injected failure')):
            with self.assertRaises(RuntimeError):h.set_queue_flags(root,None,'render_enabled',False)
        self.assertEqual(old,root.userData(h.DATA))
        self.assertEqual(before,set(tops.children()))
        self.assertEqual(wires,{n:n.inputs() for n in tops.children()})

    def test_project_aovs_inherited_by_existing_and_new_shots(self):
        from soulshot import aovs
        root=self.create();first=h.load(root).shots[0]
        h.add_shot(root,Shot(name='Shot_02_A'))
        aovs.apply(root,first.id,{'albedo':True,'hitN':True},True,False)
        h.add_shot(root,Shot(name='Shot_03_A'))
        for shot in h.load(root).shots:
            self.assertEqual(h.tagged(root,'render_native:'+shot.id).parm('albedo').eval(),1)
            self.assertEqual(aovs.crypto_state(root,shot.id),(True,False))
        value=h.load(root);value.global_aovs['albedo']=False
        self.assertTrue(h.load(root).global_aovs['albedo'])
        aovs.apply(root,first.id,{'albedo':False},False,False)
        self.assertFalse(any(s.cryptomatte for s in h.load(root).shots))
        for shot in h.load(root).shots:
            self.assertEqual(h.tagged(root,'render_native:'+shot.id).parm('albedo').eval(),0)
            self.assertTrue(h.tagged(root,'crypto:'+shot.id).isBypassed())

    def test_project_aov_failure_rolls_back_global_state_and_parameters(self):
        from soulshot import aovs
        root=self.create();shot=h.load(root).shots[0]
        old=root.userData(h.DATA);before=set(h.managed_nodes(root))
        with patch.object(h,'ensure_cryptomatte',side_effect=RuntimeError('injected failure')):
            with self.assertRaises(RuntimeError):aovs.apply(root,shot.id,{'albedo':True},True,False)
        self.assertEqual(old,root.userData(h.DATA))
        self.assertEqual(before,set(h.managed_nodes(root)))
        self.assertEqual(h.tagged(root,'render_native:'+shot.id).parm('albedo').evalAsInt(),0)
