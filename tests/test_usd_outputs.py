import hashlib
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from test_flat_graph import FlatGraphTests
from soulshot import aovs,houdini as h,render_pipeline as rp,dependencies
try:
    from pxr import Sdf,Usd,UsdRender
    USD_AVAILABLE=True
except ImportError:USD_AVAILABLE=False

@unittest.skipUnless(USD_AVAILABLE,'OpenUSD SDK not available')
class USDTests(FlatGraphTests):
    def test_real_usd_shared_settings_two_products_and_independent_compression(self):
        root=self.create();shot=h.load(root).shots[0];aovs.apply(root,shot.id,{},True,True)
        native=h.tagged(root,'render_native:'+shot.id);native.parm('picture').set('/renders/shot.1001.exr')
        base=Usd.Stage.CreateInMemory();setting=rp.settings_path(shot);old='/Render/Products/renderproduct';beauty=rp.beauty_path(shot);crypto=rp.product_path(shot)
        settings=UsdRender.Settings.Define(base,setting);p=UsdRender.Product.Define(base,old)
        p.GetPrim().CreateAttribute('driver:parameters:husk:OpenEXR:compression',Sdf.ValueTypeNames.String).Set('zip')
        settings.CreateProductsRel().SetTargets([Sdf.Path(old)])
        edit=Sdf.BatchNamespaceEdit();edit.Add(old,beauty);self.assertTrue(base.GetRootLayer().Apply(edit))
        c=UsdRender.Product.Define(base,crypto);c.CreateOrderedVarsRel().SetTargets(['/Render/Vars/Crypto'])
        settings.GetProductsRel().AddTarget(crypto)
        layer=Sdf.Layer.CreateAnonymous();self.assertTrue(layer.ImportFromString(rp.output_layer(h.tagged(root,'beauty_links:'+shot.id))))
        result=Usd.Stage.CreateInMemory();result.GetRootLayer().subLayerPaths=[layer.identifier,base.GetRootLayer().identifier]
        final=UsdRender.Settings.Get(result,setting)
        self.assertEqual(set(final.GetProductsRel().GetTargets()),{Sdf.Path(beauty),Sdf.Path(crypto)})
        self.assertEqual(sum(p.IsA(UsdRender.Settings) for p in result.Traverse()),1)
        self.assertEqual(sum(p.IsA(UsdRender.Product) for p in result.Traverse()),2)
        self.assertEqual(str(UsdRender.Product.Get(result,beauty).GetProductNameAttr().Get()),'/renders/shot.1001.exr')
        self.assertEqual(str(UsdRender.Product.Get(result,crypto).GetProductNameAttr().Get()),'/renders/shot_crypto.1001.exr')
        self.assertEqual(result.GetPrimAtPath(beauty).GetAttribute('driver:parameters:husk:OpenEXR:compression').Get(),'dwab')
        self.assertEqual(result.GetPrimAtPath(crypto).GetAttribute('driver:parameters:husk:OpenEXR:compression').Get(),'zip')
        self.assertEqual(UsdRender.Product.Get(result,crypto).GetOrderedVarsRel().GetTargets(),[Sdf.Path('/Render/Vars/Crypto')])
        extra=UsdRender.Product.Define(base,'/Render/Products/ArtistExtra');settings.GetProductsRel().AddTarget(extra.GetPath())
        self.assertIn(extra.GetPath(),final.GetProductsRel().GetTargets())
        native.parm('picture').set('/changed/shot.1002.exr');layer.ImportFromString(rp.output_layer(h.tagged(root,'beauty_links:'+shot.id)))
        self.assertEqual(str(UsdRender.Product.Get(result,crypto).GetProductNameAttr().Get()),'/changed/shot_crypto.1002.exr')
    def test_real_usd_dependency_scan_preserves_external_files_and_cycles(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);root=Sdf.Layer.CreateNew(str(folder/'root.usda'));child=Sdf.Layer.CreateNew(str(folder/'child.usda'))
            self.assertTrue(root.ImportFromString('#usda 1.0\n( subLayers = [@child.usda@] )\n'))
            self.assertTrue(child.ImportFromString('#usda 1.0\n( subLayers = [@root.usda@] )\ndef Shader "Shader" {\n    asset inputs:file = @textures/paint.<UDIM>.exr@\n}\n'))
            root.Save();child.Save();before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.glob('*.usda')}
            rows,warnings=dependencies.external([dependencies.Asset('root','root.usda',str(folder/'root.usda'),'Available','/stage/ref/filepath1','Houdini parameter')])
            self.assertEqual(warnings,[]);self.assertTrue(any(r.original=='textures/paint.<UDIM>.exr' and r.status=='Missing pattern' for r in rows))
            self.assertTrue(all(r.kind=='USD layer' and not r.editable and r.parm is None for r in rows))
            self.assertEqual(before,{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.glob('*.usda')})

def load_tests(loader,tests,pattern):return unittest.TestSuite(USDTests(n) for n in USDTests.__dict__ if n.startswith('test_'))
