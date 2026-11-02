"""Linked Assets lists machine-specific production inputs, not all HIP strings."""
import unittest
from unittest.mock import Mock,patch
import test_adapters
from soulshot import dependencies as d

class AssetScopeTests(unittest.TestCase):
    def parm(self,path,kind='reference',name='filepath1',mode='read',locked=False):
        p=Mock();p.name.return_value=name;p.unexpandedString.return_value=path
        p.node.return_value.type.return_value.name.return_value=kind
        p.node.return_value.isInsideLockedHDA.return_value=locked
        p.parmTemplate.return_value.tags.return_value={'filechooser_mode':mode}
        p.parmTemplate.return_value.stringType.side_effect=AttributeError
        return p
    def test_production_inputs(self):
        for kind,name,path in [('reference','filepath1','F:/Assets/set.usd'),
            ('sublayer','filepath1',r'\\server/share/char.usdc'),
            ('file','file','/show/geo/cache.$F4.bgeo.sc'),
            ('usdfilecache','filepath','F:/cache/anim.usd'),
            ('domelight','texturefile','F:/tex/sky.exr'),
            ('mtlximage','file','F:/tex/wood.<UDIM>.exr'),
            ('assetreference','assetpath','F:/assets/car.usdz')]:
            with self.subTest(kind=kind):
                p=self.parm(path,kind,name,'write' if kind=='usdfilecache' else 'read')
                self.assertTrue(d.production_input(p,path))
    def test_portable_and_internal_paths_are_excluded(self):
        for path in ('$HIP/assets/set.usd','$JOB/tex/sky.exr','$LIBRARY/char.usd',
                     'assets/set.usd','op:/stage/assets','opdef:/foo?tex.exr',
                     'https://assets.test/set.usd','`chs("../file")`'):
            self.assertFalse(d.production_input(self.parm(path),path),path)
    def test_outputs_directories_resources_and_locked_internals_excluded(self):
        for path,kind,name,mode,locked in [
            ('F:/renders/img.$F4.exr','usdrender_rop','picture','write',False),
            ('F:/renders/img.exr','usdrender_rop','picture','read',False),
            ('F:/renders','null','folder','read',False),
            ('F:/tool.py','python','script','read',False),
            ('F:/icon.png','null','icon','read',False),
            ('F:/textures/internal.rat','shader','file','read',True)]:
            self.assertFalse(d.production_input(self.parm(path,kind,name,mode,locked),path))
    def test_external_relative_paths_not_reported_as_absolute(self):
        self.assertFalse(d.absolute_asset_path('../textures/wood.exr'))
        self.assertTrue(d.absolute_asset_path('F:/textures/wood.exr'))
        self.assertTrue(d.absolute_asset_path('/show/textures/wood.exr'))

    def test_inspect_checks_shared_asset_only_once_without_loading_usd(self):
        a=d.Asset('set.usd','F:/set.usd','F:/set.usd','Pending','/stage/a/file','Houdini parameter')
        b=d.Asset('set.usd','F:/set.usd','F:/set.usd','Pending','/stage/b/file','Houdini parameter')
        with patch.object(d,'availability',return_value='Missing') as check,patch.object(d,'external',side_effect=AssertionError('unexpected USD dependency scan')):
            rows,warnings=d.inspect([a,b])
        self.assertEqual(check.call_count,1);self.assertEqual(len(rows),2)
        self.assertEqual([row.status for row in rows],['Missing','Missing']);self.assertEqual(warnings,[])
