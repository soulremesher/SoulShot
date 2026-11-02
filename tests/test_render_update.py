import unittest
import types
from dataclasses import replace
from unittest.mock import patch
from test_flat_graph import FlatGraphTests,Parm
from soulshot import aovs,houdini as h,render_pipeline as rp
from soulshot.model import Shot

class RenderTests(FlatGraphTests):
    def test_new_defaults_xpu_and_full_shot_name(self):
        root=self.create();shot=h.load(root).shots[0];n=h.tagged(root,'render_native:'+shot.id)
        for key,value in {'dooutputcs':1,'outputcs':'ACEScg','pathtracedsamples':64,'denoiser':'No Denoiser','image_exr_compression':'DWAB','oracle':'Variance','oracle_minsamples':16,'oracle_variance':.1,'primpath':'/Render/SoulShot/settings','engine':'xpu'}.items():self.assertEqual(n.parm(key).eval(),value)
        self.assertEqual(h.tagged(root,'beauty_product:'+shot.id).parm('primnewname').eval(),'Beauty')
    def test_menu_tokens_handle_native_string_menus(self):
        root=self.create();n=h.tagged(root,'render_native:'+h.load(root).shots[0].id)
        choices={'outputcs':('scene_linear','ACEScg'),'denoiser':('off','oidn'),'oracle':('uniform','variance'),'image_exr_compression':('zips','zip','dwab')}
        with patch.object(Parm,'menuItems',lambda p:choices[p.name()],create=True),patch.object(Parm,'parmTemplate',lambda p:types.SimpleNamespace(type=lambda:h.hou.parmTemplateType.String)):rp.defaults(n)
        self.assertEqual(n.parm('denoiser').eval(),'off');self.assertEqual(n.parm('oracle').eval(),'variance');self.assertEqual(n.parm('image_exr_compression').eval(),'dwab')
    def test_crypto_has_separate_product_shared_settings_and_zip(self):
        root=self.create();shot=h.load(root).shots[0];aovs.apply(root,shot.id,{},True,True)
        n=h.tagged(root,'render_native:'+shot.id);c=h.tagged(root,'crypto:'+shot.id)
        self.assertEqual(c.parm('renderproductpath').evalAsString(),'/Render/Products/Crypto')
        self.assertIs(c.parm('rendersettings').getReferencedParm(),n.parm('primpath'))
        self.assertIs(h.tagged(root,'render:'+shot.id).parm('rendersettings').getReferencedParm(),n.parm('primpath'))
        self.assertEqual(c.parm('xn__driverparametersOpenEXRcompression_gwbkh').eval(),'ZIP');self.assertEqual(n.parm('image_exr_compression').eval(),'DWAB')
        links=h.tagged(root,'beauty_links:'+shot.id);self.assertIs(links.inputs()[0],c);self.assertIs(h.tagged(root,'settings:'+shot.id).inputs()[0],links)
    def test_crypto_tracks_live_beauty_location_and_frame_tokens(self):
        root=self.create();shot=h.load(root).shots[0];aovs.apply(root,shot.id,{},True,True);c=h.tagged(root,'crypto:'+shot.id);n=h.tagged(root,'render_native:'+shot.id)
        for beauty,expected in (('$HIP/r/shot.$F4.exr','$HIP/r/shot_crypto.$F4.exr'),('$OUTPUT/r/shot.1001.exr','$OUTPUT/r/shot_crypto.1001.exr'),('$DIR/shot_%04d.exr','$DIR/shot_crypto_%04d.exr')):
            n.parm('picture').set(beauty);self.assertEqual(rp.crypto_output(c),expected)
        self.assertEqual(c.parm('cryptopicture').rawValue(),rp.CRYPTO_EXPRESSION)
    def test_existing_quality_and_beauty_path_are_preserved(self):
        root=self.create();shot=h.load(root).shots[0];n=h.tagged(root,'render_native:'+shot.id)
        changes={'dooutputcs':0,'outputcs':'Linear Rec.709 (sRGB)','pathtracedsamples':512,'denoiser':'oidn','oracle':'uniform','oracle_minsamples':32,'oracle_variance':.003,'picture':'$CUSTOM/beauty.$F4.exr'}
        for key,value in changes.items():n.parm(key).set(value)
        h.update_shot(root,replace(shot,cryptomatte=True,description='Notes'))
        for key,value in changes.items():self.assertEqual(n.parm(key).eval(),value)
    def test_rename_and_alpha_suffix_paths_remain_independent(self):
        root=self.create();first=h.load(root).shots[0];aovs.apply(root,first.id,{},True,True);s=Shot(name='Shot_01_B',cryptomatte=True);h.add_shot(root,s)
        h.update_shot(root,replace(h.load(root).shot(s.id),name='Shot_02_C'))
        self.assertEqual(h.tagged(root,'render_native:'+s.id).parm('primpath').evalAsString(),'/Render/SoulShot/settings')
        self.assertEqual(h.tagged(root,'crypto:'+s.id).parm('renderproductpath').evalAsString(),'/Render/Products/Crypto')
        self.assertEqual(h.tagged(root,'beauty_product:'+s.id).parm('primnewname').eval(),'Beauty')
        self.assertEqual(h.tagged(root,'render_native:'+first.id).parm('primpath').evalAsString(),'/Render/SoulShot/settings')
    def test_duplicate_keeps_quality_but_separates_output_identity(self):
        root=self.create();s=h.load(root).shots[0];aovs.apply(root,s.id,{},True,True);a=h.tagged(root,'render_native:'+s.id);a.parm('pathtracedsamples').set(512)
        b=Shot(name='Shot_02_A',cryptomatte=True);h.add_shot(root,b,duplicate_id=s.id);n=h.tagged(root,'render_native:'+b.id);c=h.tagged(root,'crypto:'+b.id)
        self.assertEqual(n.parm('pathtracedsamples').eval(),512);self.assertEqual(n.parm('primpath').evalAsString(),'/Render/SoulShot/settings')
        self.assertEqual(c.parm('rendersettings').evalAsString(),'/Render/SoulShot/settings');self.assertNotEqual(n.parm('picture').eval(),a.parm('picture').eval())
    def test_scene_output_change_updates_only_managed_paths(self):
        root=self.create();first=h.load(root).shots[0];s=Shot(name='Shot_01_B');h.add_shot(root,s);n=h.tagged(root,'render_native:'+s.id);n.parm('picture').set('$CUSTOM/image.$F4.exr')
        project=h.load(root);project.output_root='$NEW';h.save(root,project)
        for shot in project.shots:h.update_shot(root,shot)
        self.assertTrue(h.tagged(root,'render_native:'+first.id).parm('picture').evalAsString().startswith('$NEW/'));self.assertEqual(n.parm('picture').evalAsString(),'$CUSTOM/image.$F4.exr')
    def test_custom_crypto_output_is_preserved_on_rename(self):
        root=self.create();s=h.load(root).shots[0];aovs.apply(root,s.id,{},True,True);c=h.tagged(root,'crypto:'+s.id)
        c.parm('cryptopicture').set('$CUSTOM/crypto.$F4.exr');c.parm('renderproductpath').set('/Render/ArtistCrypto')
        h.update_shot(root,replace(h.load(root).shot(s.id),name='Shot_03_B'))
        self.assertEqual(c.parm('cryptopicture').rawValue(),'$CUSTOM/crypto.$F4.exr');self.assertEqual(c.parm('renderproductpath').evalAsString(),'/Render/ArtistCrypto')
    def test_comp_reads_actual_beauty_path(self):
        root=self.create();s=h.load(root).shots[0];n=h.tagged(root,'render_native:'+s.id);n.parm('picture').set('$CUSTOM/beauty.1001.exr')
        self.assertEqual(h.tagged(root,'comp_input:'+s.id).parm('filename').evalAsString(),'$CUSTOM/beauty.1001.exr')
    def test_sanitized_name_conflicts_rollback_without_node_damage(self):
        root=self.create();h.add_shot(root,Shot(name='Shot-02_A'));before=set(self.stage.children());data=root.userData(h.DATA)
        with self.assertRaises(ValueError):h.add_shot(root,Shot(name='Shot_02_A'))
        self.assertEqual(before,set(self.stage.children()));self.assertEqual(data,root.userData(h.DATA))

    def test_legacy_aov_color_toggle_does_not_disable_new_shot_defaults(self):
        root=self.create();project=h.load(root);first=project.shots[0]
        node=h.tagged(root,'render_native:'+first.id)
        node.parm('dooutputcs').set(0);node.parm('outputcs').set('Linear Rec.709 (sRGB)')
        project.global_aovs['dooutputcs']=False;h.save(root,project)
        shot=Shot(name='Shot_02_A');h.add_shot(root,shot)
        new=h.tagged(root,'render_native:'+shot.id)
        self.assertEqual(new.parm('dooutputcs').eval(),1)
        self.assertEqual(new.parm('outputcs').eval(),'ACEScg')
        aovs.sync_shot(root,h.load(root).shot(first.id))
        self.assertEqual(node.parm('dooutputcs').eval(),0)
        self.assertEqual(node.parm('outputcs').eval(),'Linear Rec.709 (sRGB)')

def load_tests(loader,tests,pattern):return unittest.TestSuite(RenderTests(n) for n in RenderTests.__dict__ if n.startswith('test_'))
