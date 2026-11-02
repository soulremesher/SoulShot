"""Settings regression tests: Python, Qt, and HOM doubles; no live renderer."""
import copy
import json
import unittest
from dataclasses import replace
from unittest.mock import patch
import test_adapters
from test_flat_graph import FlatGraphTests
from soulshot import houdini as h, aovs, batch
from soulshot.model import Project, Shot
from soulshot.settings import resolve_shot_settings as resolve
from soulshot import settings_houdini as native


class ResolverTests(unittest.TestCase):
    def test_sparse_dynamic_inheritance_and_removal(self):
        p=Project('Demo','$HIP/render',shots=[Shot(),Shot(name='Shot_02_A'),Shot(name='Shot_03_A')])
        p.shots[1].overrides={'karma.samples':128}
        p.shots[2].overrides={'karma.engine':'cpu'}
        p.karma['samples']=96
        self.assertEqual([resolve(p,s)['karma']['samples'] for s in p.shots],[96,128,96])
        p.shots[1].overrides.clear()
        self.assertEqual(resolve(p,p.shots[1])['karma']['samples'],96)
        self.assertEqual(resolve(p,p.shots[2])['karma']['engine'],'cpu')
        self.assertEqual(p.shots[0].overrides,{})

    def test_roundtrip_paths_ranges_and_resolution(self):
        shot=Shot(render_start=1005,render_end=1010,overrides={'output_root':'$LIB/custom/../render', 'karma.resolution':[3333,1444], 'aovs.hitN':True})
        p=Project('Original','$HIP/render',shots=[shot]);q=Project.loads(p.dumps())
        self.assertEqual(q.shots[0].overrides,shot.overrides)
        self.assertEqual(q.shots[0].render_range,(1005,1010))
        self.assertTrue(q.output(q.shots[0]).startswith('$LIB/custom/../render/Original/Shot_01_A/render/v001/'))
        self.assertEqual(resolve(q,q.shots[0])['karma']['resolution'],[3333,1444])
        self.assertEqual(q.shots[0].full_range,(1001,1100))

    def test_validation_rejects_invalid_effective_combination(self):
        p=Project('Demo','$HIP',shots=[Shot(overrides={'karma.samples':4})])
        with self.assertRaisesRegex(ValueError,'Minimum samples'):p.validate()
        for override in ({'karma.pixel_aspect':0},{'karma.samples':True},{'karma.resolution':[0,10]},{'fps':30}):
            p.shots[0].overrides=override
            with self.assertRaises(ValueError):p.validate()

    def test_resolver_has_no_shared_mutable_values(self):
        p=Project('Demo','$HIP',global_aovs={'hitN':True});s=Shot(overrides={'karma.resolution':[4000,2000]})
        value=resolve(p,s);value['karma']['resolution'][0]=1;value['aovs'].clear()
        self.assertEqual(s.overrides['karma.resolution'],[4000,2000]);self.assertEqual(p.global_aovs,{'hitN':True})


class NativeSettingsTests(FlatGraphTests):
    def test_three_shot_inheritance_reaches_native_and_reuses_nodes(self):
        root=self.create();first=h.load(root).shots[0]
        h.add_shot(root,Shot(name='Shot_02_A',overrides={'karma.samples':128}))
        h.add_shot(root,Shot(name='Shot_03_A'))
        project=h.load(root);project.karma['samples']=96
        before=set(self.stage.children());tops=h.tagged(root,'topnet');tasks=set(tops.children())
        native.save_scene(root,project)
        project=h.load(root)
        self.assertEqual([h.tagged(root,'render_native:'+s.id).parm('pathtracedsamples').eval() for s in project.shots],[96,128,96])
        second=project.shots[1];h.update_shot(root,replace(second,overrides={}))
        self.assertEqual(h.tagged(root,'render_native:'+second.id).parm('pathtracedsamples').eval(),96)
        self.assertEqual(set(self.stage.children()),before);self.assertEqual(set(tops.children()),tasks)

    def test_resolution_pixel_aspect_engine_and_denoiser(self):
        root=self.create();shot=h.load(root).shots[0]
        shot.overrides={'karma.resolution':[3840,2160],'karma.pixel_aspect':1.5,'karma.engine':'cpu',
                        'karma.denoise':True,'karma.denoiser':'oidn'}
        h.update_shot(root,shot)
        node=h.tagged(root,'render_native:'+shot.id)
        self.assertEqual(node.parmTuple('resolution').eval(),(3840,2160));self.assertEqual(node.parm('pixelAspectRatio').eval(),1.5)
        self.assertEqual(node.parm('engine').eval(),'cpu');self.assertEqual(node.parm('samples').eval(),64)
        self.assertEqual(native.menu_token(node.parm('denoiser')),'oidn')
        self.assertEqual(h.tagged(root,'render:'+shot.id).parm('renderer').eval(),'BRAY_HdKarma')
        h.update_shot(root,replace(h.load(root).shot(shot.id),overrides={}))
        self.assertEqual(node.parm('engine').eval(),'xpu');self.assertEqual(node.parmTuple('resolution').eval(),(1920,1080))
        self.assertFalse(native.snapshot(node)['denoise'])

    def test_individual_aov_and_crypto_overrides(self):
        root=self.create();shot=h.load(root).shots[0]
        aovs.apply(root,shot.id,{'hitN':True,'motionvectors':False},True,False)
        shot=h.load(root).shot(shot.id);shot.overrides={'aovs.hitN':False,'aovs.motionvectors':True,'crypto.primitives':False}
        h.update_shot(root,shot);node=h.tagged(root,'render_native:'+shot.id)
        self.assertEqual(node.parm('hitN').evalAsInt(),0);self.assertEqual(node.parm('motionvectors').evalAsInt(),1)
        self.assertEqual(aovs.crypto_state(root,shot.id),(False,False))
        h.update_shot(root,replace(h.load(root).shot(shot.id),overrides={}))
        self.assertEqual(node.parm('hitN').evalAsInt(),1);self.assertEqual(aovs.crypto_state(root,shot.id),(True,False))

    def test_migration_preserves_differences_and_is_idempotent(self):
        root=self.create();first=h.load(root).shots[0];h.add_shot(root,Shot(name='Shot_02_A'))
        p=h.load(root);p.active=first.id;p.settings_version=0;p.global_aovs={'hitN':True}
        h.save(root,p)
        a=h.tagged(root,'render_native:'+first.id);b=h.tagged(root,'render_native:'+p.shots[1].id)
        a.parm('pathtracedsamples').set(80);b.parm('pathtracedsamples').set(128)
        a.parm('hitN').set(1);b.parm('hitN').set(0)
        before={node:node.inputs() for node in self.stage.children()};original=root.userData(h.DATA)
        q=native.adopt(root)
        self.assertEqual(q.karma['samples'],80);self.assertNotIn('karma.samples',q.shots[0].overrides)
        self.assertEqual(q.shots[1].overrides['karma.samples'],128);self.assertFalse(q.shots[1].overrides['aovs.hitN'])
        self.assertEqual(root.userData('soulshot.settings_migration_backup'),original)
        saved=q.dumps();native.adopt(root);self.assertEqual(h.load(root).dumps(),saved)
        self.assertEqual({node:node.inputs() for node in self.stage.children()},before)

    def test_native_edit_is_adopted_then_ui_edit_can_replace_it(self):
        root=self.create();shot=h.load(root).shots[0];node=h.tagged(root,'render_native:'+shot.id)
        node.parm('pathtracedsamples').set(512)
        project=native.adopt(root);self.assertEqual(project.shot(shot.id).overrides['karma.samples'],512)
        shot=project.shot(shot.id);shot.overrides['karma.samples']=128;h.update_shot(root,shot)
        self.assertEqual(node.parm('pathtracedsamples').eval(),128)

    def test_settings_failure_rolls_back_metadata_and_native_parameters(self):
        root=self.create();project=h.load(root);node=h.tagged(root,'render_native:'+project.shots[0].id)
        original=root.userData(h.DATA);project.karma.update(samples=96,denoise=True,denoiser='unsupported')
        with self.assertRaises(h.CompatibilityError):native.save_scene(root,project)
        self.assertEqual(root.userData(h.DATA),original);self.assertEqual(node.parm('pathtracedsamples').eval(),64)

    def test_disabled_tasks_keep_identity_and_selected_chain_excludes_them(self):
        root=self.create();shot=h.load(root).shots[0];node=h.tagged(root,'batch_render:'+shot.id)
        h.set_queue_flags(root,[shot.id],'render_enabled',False)
        self.assertIs(h.tagged(root,'batch_render:'+shot.id),node)
        self.assertFalse(any(h.tagged(root,'all_shots').inputs()))
        h.set_queue_flags(root,[shot.id],'render_enabled',True)
        self.assertIs(h.tagged(root,'batch_render:'+shot.id),node)

    def test_metadata_snapshots_do_not_share_overrides(self):
        root=self.create();p=h.load(root);p.shots[0].overrides['karma.resolution']=[4000,2000];h.save(root,p)
        p=h.load(root);p.shots[0].overrides['karma.resolution'][0]=1;p.karma['samples']=999
        self.assertEqual(h.load(root).shots[0].overrides['karma.resolution'],[4000,2000]);self.assertNotIn('samples',h.load(root).karma)


class QtSettingsTests(FlatGraphTests):
    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets
        cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        from PySide6 import QtCore
        for widget in self.app.topLevelWidgets():
            widget.close();widget.deleteLater()
        self.app.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def test_scene_and_shot_dialog_roundtrip_and_toggle(self):
        from soulshot.ui import SceneDialog,ShotDialog
        root=self.create();project=h.load(root);shot=project.shots[0]
        scene=SceneDialog(None,editing=True,root=root)
        scene.settings.controls['karma.resolution'].set_value([3333,1444])
        scene.settings.controls['karma.samples'].setValue(96)
        result=scene.project();self.assertEqual((result.width,result.height),(3333,1444));self.assertEqual(result.karma['samples'],96)
        editor=ShotDialog(None,root,shot)
        controls=editor.settings
        self.assertFalse(controls.controls['karma.samples'].isEnabled())
        controls.toggles['karma.samples'].setChecked(True);controls.controls['karma.samples'].setValue(128)
        self.assertEqual(editor.value().overrides['karma.samples'],128)
        controls.toggles['karma.samples'].setChecked(False)
        self.assertEqual(controls.controls['karma.samples'].value(),64);self.assertNotIn('karma.samples',editor.value().overrides)
        new=ShotDialog(None,root,Shot(name='Shot_02_A'),is_new=True)
        self.assertEqual(new.value().overrides,{})
        new.close();scene.close();editor.close()


def load_tests(loader,tests,pattern):
    suite=unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(ResolverTests))
    for cls in (NativeSettingsTests,QtSettingsTests):
        suite.addTests(cls(name) for name in cls.__dict__ if name.startswith('test_'))
    return suite
