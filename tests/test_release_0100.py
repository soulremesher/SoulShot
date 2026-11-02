"""Regression checks for settings, optional passes and repeatable graph layout."""
import json
from dataclasses import replace
from unittest.mock import patch
from test_flat_graph import FlatGraphTests, Vec
from soulshot import aovs,houdini as h
from soulshot.model import Project, Shot


class ReleaseTests(FlatGraphTests):
    # Inherit the HOM fixture, not its tests (the loader below selects this class's methods).
    def test_xpu_default_and_cpu_change(self):
        root = self.create()
        project = h.load(root)
        self.assertEqual(project.render_engine, 'xpu')
        shot = project.shots[0]
        native = h.tagged(root,'render_native:'+shot.id)
        self.assertEqual(native.parm('engine').value,'xpu')
        self.assertEqual(h.tagged(root,'render:'+shot.id).parm('renderer').value,'BRAY_HdKarmaXPU')
        project.render_engine = 'cpu'
        h.save(root,project)
        h.update_shot(root,shot)
        self.assertEqual(native.parm('engine').value,'cpu')
        self.assertEqual(h.tagged(root,'render:'+shot.id).parm('renderer').value,'BRAY_HdKarma')

    def test_duplicate_crypto_copies_settings_without_sharing_wires(self):
        root=self.create()
        first=h.load(root).shots[0]
        aovs.apply(root,first.id,{},True,True)
        original=h.tagged(root,'crypto:'+first.id)
        original.parm('primcryptomaxoverlap').set(9)
        duplicate=Shot(name='Shot_02_A',cryptomatte=True)
        h.add_shot(root,duplicate,duplicate_id=first.id)
        copied=h.tagged(root,'crypto:'+duplicate.id)
        self.assertIsNot(copied,original)
        self.assertEqual(copied.parm('primcryptomaxoverlap').value,9)
        self.assertIs(copied.inputs()[0],h.tagged(root,'beauty_product:'+duplicate.id))
        self.assertIs(h.tagged(root,'beauty_links:'+duplicate.id).inputs()[0],copied)

    def test_cryptomatte_insert_toggle_rename_preserves_artist(self):
        root = self.create()
        shot = h.load(root).shots[0]
        with self.assertRaises(ValueError): h.tagged(root,'crypto:'+shot.id)
        output = h.tagged(root,'settings:'+shot.id)
        artist = self.stage.createNode('null','CUSTOM_RENDER_EDIT')
        artist.setInput(0,output.inputs()[0])
        output.setInput(0,artist)
        aovs.apply(root,shot.id,{},True,True)
        crypto = h.tagged(root,'crypto:'+shot.id)
        self.assertEqual(crypto.kind,'karmacryptomatte')
        self.assertIs(crypto.inputs()[0],artist)
        self.assertIs(h.tagged(root,'beauty_links:'+shot.id).inputs()[0],crypto)
        self.assertEqual(crypto.parm('renderproductpath').value,'/Render/Products/Crypto')
        self.assertEqual(crypto.parm('domtlcrypto').value,1)
        crypto.parm('primcryptomaxoverlap').set(7)
        aovs.apply(root,shot.id,{},False,False)
        h.update_shot(root,replace(h.load(root).shots[0],name='Shot_01_B'))
        self.assertTrue(crypto.bypassed)
        self.assertEqual(crypto.name(),'Shot_01_B_CRYPTOMATTE')
        aovs.apply(root,shot.id,{},True,True)
        self.assertIs(h.tagged(root,'crypto:'+shot.id),crypto)
        self.assertFalse(crypto.bypassed)
        self.assertEqual(crypto.parm('primcryptomaxoverlap').value,7)
        self.assertIs(crypto.inputs()[0],artist)

    def test_labels_and_batch_are_stable_and_owned(self):
        root=self.create()
        foreign=self.stage.createStickyNote('ARTIST_NOTE')
        h.add_shot(root,Shot(name='Shot_02_A',cryptomatte=True))
        frames=self.stage.networkBoxes()
        self.assertEqual(len(self.stage.notes),len(frames)+1)
        for frame in frames:
            label=self.stage.findStickyNote(frame.name()+'__label')
            self.assertFalse(label.background)
            self.assertLess(label.position()[0]+label.size()[0],frame.position()[0])
            self.assertEqual(label.position()[1]+label.size()[1],frame.position()[1]+frame.size()[1])
        batch=self.stage.findNetworkBox(root.name()+'__box_batch')
        comp=self.stage.findNetworkBox(root.name()+'__box_comp')
        self.assertLess(batch.position()[1]+batch.size()[1],comp.position()[1])
        self.assertLess(batch.size()[0],10)
        before=[(n.name(),n.position(),n.size()) for n in self.stage.notes]
        wires={n:n.inputs() for n in self.stage.allSubChildren()}
        h.organize(root)
        self.assertEqual(before,[(n.name(),n.position(),n.size()) for n in self.stage.notes])
        self.assertEqual(wires,{n:n.inputs() for n in self.stage.allSubChildren()})
        h.destroy_project(root)
        self.assertEqual(self.stage.notes,[foreign])

    def test_legacy_metadata_and_new_fields_roundtrip(self):
        project=Project('Scene','$HIP/render',shots=[Shot(cryptomatte=True)])
        self.assertTrue(Project.loads(project.dumps()).shots[0].cryptomatte)
        old=json.loads(project.dumps())
        del old['render_engine']; del old['shots'][0]['cryptomatte']
        loaded=Project.loads(json.dumps(old))
        self.assertFalse(loaded.shots[0].cryptomatte)
        self.assertEqual(loaded.render_engine,'xpu')


def load_tests(loader, tests, pattern):
    import unittest
    return unittest.TestSuite(ReleaseTests(name) for name in ReleaseTests.__dict__ if name.startswith('test_'))
