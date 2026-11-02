"""Shared Base migration/layout and disabled shot-light preset behavior."""
import json
import unittest
from unittest.mock import patch
from test_flat_graph import FlatGraphTests, Node, Vec
from soulshot import houdini as h, base, pipeline, graph
from soulshot.model import Shot


class BaseTests(FlatGraphTests):
    def base_nodes(self,root):
        return {n for n in h.managed_nodes(root) if (n.userData(h.ROLE) or '').startswith('base_')}

    def strip_base(self,root,source=None):
        root.setInput(0,None)
        for node in self.base_nodes(root): node.destroy()
        for frame in tuple(self.stage.networkBoxes()):
            if '__box_base_' in frame.name():
                label=self.stage.findStickyNote(frame.name()+'__label')
                if label: label.destroy()
                frame.destroy()
        root.destroyUserData('soulshot.base_version')
        root.destroyUserData('soulshot.layout_origin')
        if source is not None: root.setInput(0,source)

    def test_base_created_as_connected_sections_without_unrelated_input(self):
        colors={}
        self.existing.parm('artist_value').set(37)
        with patch.object(Node,'setColor',lambda n,color:colors.__setitem__(n,color)):
            root=self.create()
        previous=None
        for section,_,_,specs in base.SECTIONS:
            entry=h.tagged(root,base.role('input',section))
            self.assertEqual(entry.inputs(),(previous,) if previous else ())
            self.assertEqual(colors[entry],(1,1,1))
            previous=entry
            for kind,label in specs:
                node=h.tagged(root,'base_starter:'+section+':'+label+':base')
                self.assertEqual(node.kind,kind)
                self.assertEqual(node.inputs(),(previous,));previous=node
            end=h.tagged(root,base.role('terminal',section))
            self.assertEqual(end.inputs(),(previous,));previous=end
            self.assertEqual(colors[end],(0,0,0))
        self.assertEqual(root.inputs(),(previous,))
        self.assertEqual(self.existing.position(),(10,5))
        self.assertEqual(self.existing.parm('artist_value').eval(),37)
        self.assertFalse(any(self.existing in n.inputs() for n in self.base_nodes(root)))

    def test_new_shot_lights_are_spot_area_point_and_disabled(self):
        root=self.create();shot=h.load(root).shots[0]
        previous=h.tagged(root,'lighting:'+shot.id)
        for label,light_type,spot in (('SPOT_LIGHT','Point',1),
                                     ('AREA_LIGHT','Rectangle',0),
                                     ('POINT_LIGHT','Point',0)):
            node=h.tagged(root,'starter:lighting:'+label+':'+shot.id)
            self.assertEqual(node.kind,'light')
            self.assertEqual(node.parm('lighttype').eval(),light_type)
            self.assertEqual(node.parm('spotlightenable').eval(),spot)
            self.assertTrue(node.isBypassed())
            self.assertEqual(node.inputs(),(previous,));previous=node
        self.assertEqual(h.tagged(root,'terminal:lighting:'+shot.id).inputs(),(previous,))
        self.assertFalse(any(n.kind in ('karmaphysicalsky','domelight') and
                             (n.userData(h.ROLE) or '').endswith(':'+shot.id)
                             for n in h.managed_nodes(root)))

    def test_legacy_base_input_and_active_lighting_are_preserved(self):
        root=self.create();shot=h.load(root).shots[0]
        self.strip_base(root,self.existing)
        for label in ('SPOT_LIGHT','AREA_LIGHT','POINT_LIGHT'):
            h.tagged(root,'starter:lighting:'+label+':'+shot.id).destroy()
        previous=h.tagged(root,'lighting:'+shot.id)
        old=[]
        for kind,label in (('karmaphysicalsky','PHYSICAL_SKY'),('domelight','DOME_LIGHT')):
            node=h.tag(self.stage.createNode(kind,'ARTIST_'+label),h.load(root),
                       'starter:lighting:'+label+':'+shot.id)
            node.setInput(0,previous);node.parm('intensity').set(17)
            node.bypass(False);previous=node;old.append(node)
        h.tagged(root,'terminal:lighting:'+shot.id).setInput(0,previous)
        wires={n:n.inputs() for n in old}
        h.organize(root)
        self.assertEqual(h.tagged(root,base.role('input','layout')).inputs(),(self.existing,))
        self.assertEqual(wires,{n:n.inputs() for n in old})
        for node in old:
            self.assertFalse(node.isBypassed());self.assertEqual(node.parm('intensity').eval(),17)
        self.assertFalse(any((n.userData(h.ROLE) or '').startswith('starter:lighting:SPOT_LIGHT:')
                             for n in h.managed_nodes(root)))
        count=len(self.base_nodes(root));nodes=set(self.stage.children())
        h.organize(root)
        self.assertEqual(len(self.base_nodes(root)),count)
        self.assertEqual(set(self.stage.children()),nodes)

    def test_repeated_initialization_cannot_duplicate_base(self):
        root=self.create();before=set(self.stage.children())
        with self.assertRaises(ValueError): self.create()
        self.assertEqual(before,set(self.stage.children()))
        self.assertFalse(base.ensure(root))

    def test_base_is_centered_and_layout_is_idempotent_with_wide_shot(self):
        root=self.create();h.add_shot(root,Shot(name='Shot_02_A'));h.add_shot(root,Shot(name='Shot_03_A'))
        shot=h.load(root).shots[-1]
        end=h.tagged(root,'terminal:layout:'+shot.id)
        merge=self.stage.createNode('merge','WIDE_BRANCH')
        merge.setInput(0,end.inputs()[0]);end.setInput(0,merge)
        side=self.stage.createNode('null','SIDE');side.setPosition(Vec((100,5)));merge.setInput(1,side)
        h.organize(root)
        extents=json.loads(root.userData('soulshot.layout_extents'))
        xs={s.id:h.tagged(root,'layout:'+s.id).position()[0] for s in h.load(root).shots}
        expected=(min(xs[s]+extents[s][0] for s in xs)+max(xs[s]+extents[s][1] for s in xs))/2-.5
        self.assertEqual(root.position()[0],expected)
        frames=[self.stage.findNetworkBox(root.name()+'__box_base_'+s) for s,*_ in base.SECTIONS]
        self.assertEqual(len({f.size()[0] for f in frames}),1)
        for frame in frames:
            self.assertAlmostEqual(frame.position()[0]+frame.size()[0]/2,expected+.5)
            label=self.stage.findStickyNote(frame.name()+'__label')
            self.assertEqual(label.position()[1]+label.size()[1],frame.position()[1]+frame.size()[1])
        before={n:n.position() for n in self.stage.children()}
        h.organize(root);self.assertEqual(before,{n:n.position() for n in self.stage.children()})

    def test_base_artist_edits_and_settings_are_not_overwritten(self):
        root=self.create()
        entry=h.tagged(root,base.role('input','shading'))
        material=h.tagged(root,'base_starter:shading:MATERIALS:base')
        artist=self.stage.createNode('null','MY_BASE_EDIT')
        artist.setInput(0,entry);material.setInput(0,artist)
        artist.parm('animation').set(29);material.parm('materials').set(7)
        sky=h.tagged(root,'base_starter:lighting:PHYSICAL_SKY:base')
        sky.bypass(False);sky.parm('exposure').set(3)
        h.organize(root)
        self.assertEqual(material.inputs(),(artist,))
        self.assertEqual(material.parm('materials').eval(),7)
        self.assertEqual(artist.parm('animation').eval(),29)
        self.assertFalse(sky.isBypassed());self.assertEqual(sky.parm('exposure').eval(),3)

    def test_base_is_excluded_from_all_shot_toggles_and_menu_definitions(self):
        root=self.create();shot=h.load(root).shots[0]
        nodes=self.base_nodes(root)
        before={n:(n.isBypassed(),n.inputs()) for n in nodes}
        for key in pipeline.TOGGLE_KEYS:
            self.assertFalse(nodes & pipeline.groups(root)[shot.id,key])
            pipeline.set_enabled(root,shot.id,key,False)
        self.assertEqual(before,{n:(n.isBypassed(),n.inputs()) for n in nodes})
        self.assertEqual(pipeline.KEYS,('layout','camera_anim','lighting','shading','render','comp','batch'))

    def test_base_failure_restores_original_input_and_rolls_back_created_nodes(self):
        root=self.create();self.strip_base(root,self.existing)
        before=set(self.stage.children())
        with patch.object(base,'configure_starter',side_effect=RuntimeError('unsupported parameter')):
            with self.assertRaises(RuntimeError): base.ensure(root)
        self.assertEqual(root.inputs(),(self.existing,))
        self.assertEqual(set(self.stage.children()),before)
        self.assertIsNone(root.userData('soulshot.base_version'))


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(BaseTests(name) for name in BaseTests.__dict__ if name.startswith('test_'))
