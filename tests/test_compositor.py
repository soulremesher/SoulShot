"""Compositor integration through HOM doubles; no COP image cook or renderer."""
import unittest
from dataclasses import replace
from unittest.mock import patch
import test_adapters
from test_flat_graph import FlatGraphTests
from soulshot import houdini as h,aovs,compositor as comp,render_pipeline as rp


class CompositorTests(FlatGraphTests):
    def test_existing_output_compression_is_corrected_without_rebuilding(self):
        root=self.create();shot=h.load(root).shots[0]
        aovs.apply(root,shot.id,{},True,True)
        native=h.tagged(root,'render_native:'+shot.id)
        writer=h.tagged(root,'comp_output:'+shot.id)
        crypto=h.tagged(root,'crypto:'+shot.id)
        before=set(root.allSubChildren())
        native.parm('image_exr_compression').set('zip')
        writer.parm('vm_image_exr_compression').set('zip')
        crypto.parm('xn__driverparametersOpenEXRcompression_gwbkh').set('dwab')
        h.update_output_parameters(root,shot)
        self.assertEqual(native.parm('image_exr_compression').eval(),'DWAB')
        self.assertEqual(writer.parm('vm_image_exr_compression').eval(),'DWAB')
        self.assertEqual(crypto.parm('xn__driverparametersOpenEXRcompression_gwbkh').eval(),'ZIP')
        self.assertEqual(set(root.allSubChildren()),before)
        layer=rp.output_layer(h.tagged(root,'beauty_links:'+shot.id))
        self.assertIn('OpenEXR:compression = "dwab"',layer)
        self.assertIn('OpenEXR:compression = "zip"',layer)

    def test_beauty_follows_native_path_and_version_without_expanding_variables(self):
        root=self.create();shot=h.load(root).shots[0]
        native=h.tagged(root,'render_native:'+shot.id);reader=h.tagged(root,'comp_input:'+shot.id)
        native.parm('picture').set('$MY_RENDER/custom/v012/beauty.$F4.exr')
        self.assertIs(comp.file_parm(reader).getReferencedParm(),native.parm('picture'))
        self.assertEqual(comp.file_parm(reader).evalAsString(),'$MY_RENDER/custom/v012/beauty.$F4.exr')

    def test_crypto_toggle_adds_reader_and_selector_and_reuses_them(self):
        root=self.create();shot=h.load(root).shots[0]
        beauty=h.tagged(root,'comp_input:'+shot.id);output=h.tagged(root,'comp_output:'+shot.id)
        wires=output.inputs()
        aovs.apply(root,shot.id,{},True,True)
        reader=h.tagged(root,'comp_crypto_input:'+shot.id);selector=h.tagged(root,'comp_crypto:'+shot.id)
        crypto=h.tagged(root,'crypto:'+shot.id)
        self.assertIs(comp.file_parm(reader).getReferencedParm(),crypto.parm('cryptopicture'))
        self.assertEqual(selector.inputs(),(reader,));self.assertEqual(output.inputs(),wires)
        self.assertEqual(reader.parm('linearize').eval(),0);self.assertEqual(reader.parm('depth_mode').eval(),'Natural Depth')
        selector.parm('selection').set('Father')
        nodes=set(beauty.parent().children())
        aovs.apply(root,shot.id,{},False,False)
        self.assertTrue(reader.isBypassed());self.assertTrue(selector.isBypassed())
        aovs.apply(root,shot.id,{},False,True)
        self.assertIs(h.tagged(root,'comp_crypto_input:'+shot.id),reader)
        self.assertIs(h.tagged(root,'comp_crypto:'+shot.id),selector)
        self.assertEqual(selector.parm('selection').eval(),'Father');self.assertFalse(selector.isBypassed())
        self.assertEqual(set(beauty.parent().children()),nodes)

    def test_custom_crypto_output_changes_are_followed_live(self):
        root=self.create();shot=h.load(root).shots[0];aovs.apply(root,shot.id,{},True,False)
        crypto=h.tagged(root,'crypto:'+shot.id);reader=h.tagged(root,'comp_crypto_input:'+shot.id)
        for value in ('$CRYPTO/custom/v007/mattes.$F4.exr','$CRYPTO/custom/v008/mattes.$F4.exr'):
            crypto.parm('cryptopicture').set(value)
            self.assertEqual(comp.file_parm(reader).evalAsString(),value)

    def test_partial_frame_range_does_not_shift_sequence_to_frame_one(self):
        root=self.create();shot=h.load(root).shots[0];aovs.apply(root,shot.id,{},True,False)
        shot=replace(h.load(root).shot(shot.id),render_start=1011,render_end=1020)
        h.update_shot(root,shot)
        for role in ('comp_input:','comp_crypto_input:'):
            reader=h.tagged(root,role+shot.id)
            self.assertEqual([reader.parm(n).eval() for n in ('override_range','range_start','range_length','shift_start','still')],[1,1011,10,1011,0])
        self.assertEqual(h.tagged(root,'comp_output:'+shot.id).parmTuple('f').eval(),(1011,1020,1))

    def test_artist_processing_and_custom_output_are_not_replaced(self):
        root=self.create();shot=h.load(root).shots[0]
        output=h.tagged(root,'comp_output:'+shot.id);reader=h.tagged(root,'comp_input:'+shot.id)
        artist=reader.parent().createNode('color','ARTIST_GRADE');artist.setInput(0,reader);output.setInput(0,artist)
        output.parm('picture').set('$ARTIST/final.$F4.exr')
        aovs.apply(root,shot.id,{},True,False)
        before=set(reader.parent().children())
        for _ in range(3):h.update_output_parameters(root,h.load(root).shot(shot.id))
        self.assertIs(output.inputs()[0],artist);self.assertEqual(output.parm('picture').eval(),'$ARTIST/final.$F4.exr')
        self.assertEqual(set(reader.parent().children()),before)

    def test_generated_comp_output_follows_current_metadata_version(self):
        root=self.create();p=h.load(root);shot=p.shots[0];shot.render_version=5;shot.comp_version=5;h.save(root,p)
        h.update_output_parameters(root,shot)
        self.assertIn('/v005/',h.tagged(root,'comp_input:'+shot.id).parm('filename').evalAsString())
        self.assertIn('/v005/',h.tagged(root,'comp_output:'+shot.id).parm('picture').evalAsString())

    def test_failed_selector_creation_removes_new_reader(self):
        root=self.create();shot=h.load(root).shots[0]
        original=h.node_of
        def fail(parent,types,name):
            if types==('cryptomatte',):raise h.CompatibilityError('cryptomatte not installed')
            return original(parent,types,name)
        before=set(h.tagged(root,'comp:'+shot.id).children())
        with patch.object(h,'node_of',side_effect=fail):
            with self.assertRaisesRegex(h.CompatibilityError,'not installed'):aovs.apply(root,shot.id,{},True,False)
        self.assertEqual(set(h.tagged(root,'comp:'+shot.id).children()),before)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(CompositorTests(name) for name in CompositorTests.__dict__ if name.startswith('test_'))
