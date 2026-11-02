import unittest
from unittest.mock import patch
import test_adapters
from soulshot.paths import preserve_alias
from soulshot import houdini as h

class PathTests(unittest.TestCase):
    def alias(self,selected,original,expanded):
        with patch.object(h.hou,'expandString',return_value=expanded,create=True):
            return preserve_alias(selected,original)
    def test_windows_variable_and_braces_preserved(self):
        self.assertEqual(self.alias('F:/Show/renders/new','$SHOW/renders','F:/Show'),'$SHOW/renders/new')
        self.assertEqual(self.alias('f:/show/assets/Dad.usda','${SHOW}/assets','F:/Show'),'${SHOW}/assets/Dad.usda')
    def test_sibling_and_different_drive_remain_explicit(self):
        self.assertEqual(self.alias('F:/Show2/a.usd','$SHOW/a','F:/Show'),'F:/Show2/a.usd')
        self.assertEqual(self.alias('G:/a.usd','$SHOW/a','F:/Show'),'G:/a.usd')
    def test_posix_and_network_alias(self):
        self.assertEqual(self.alias('/show/assets/a.usd','$SHOW/old','/show'),'$SHOW/assets/a.usd')
        self.assertEqual(self.alias('//server/show/a.usd','$SHOW/old','//server/show'),'$SHOW/a.usd')
    def test_unresolved_and_cancelled_alias_not_invented(self):
        self.assertEqual(self.alias('/else/a.usd','$MISSING/a','$MISSING'),'/else/a.usd')
        self.assertEqual(self.alias('$SHOW/a.usd','$SHOW/a','/show'),'$SHOW/a.usd')
        self.assertEqual(self.alias('/show/a.usd','/show/old','/show'),'/show/a.usd')


class AutomaticAliasTests(unittest.TestCase):
    def roots(self,values,listing=''):
        from soulshot.paths import variable_roots
        import os
        with patch.dict(os.environ,{},clear=True),patch.object(h.hou,'hscript',return_value=(listing,''),create=True),patch.object(h.hou,'expandString',side_effect=lambda p:values.get(p[1:],p),create=True):
            return variable_roots()
    def test_houdini_globals_and_custom_tie_preference(self):
        from soulshot.paths import automatic_alias
        roots=self.roots({'MON':'F:/PROIECTE/2609_MuzeulOrasuluiNecunoscut','HIP':'F:/PROIECTE/2609_MuzeulOrasuluiNecunoscut'},'MON = F:/PROIECTE/2609_MuzeulOrasuluiNecunoscut')
        self.assertEqual(automatic_alias('F:/PROIECTE/2609_MuzeulOrasuluiNecunoscut/rig.bgeo.sc',roots),'$MON/rig.bgeo.sc')
    def test_longest_prefix_and_windows_case(self):
        from soulshot.paths import automatic_alias
        roots=self.roots({'MON':'F:/Show','RIGS':'F:/Show/characters/rigs'},'MON = F:/Show\nRIGS = F:/Show/characters/rigs')
        self.assertEqual(automatic_alias('f:/show/characters/rigs/Dad.bgeo.sc',roots),'$RIGS/Dad.bgeo.sc')
        self.assertEqual(automatic_alias('F:/Show2/Dad.usd',roots),'F:/Show2/Dad.usd')
    def test_existing_variables_expressions_and_frame_tokens(self):
        from soulshot.paths import automatic_alias
        roots=[('MON','F:/Show',True)]
        for path in ('$OLD/Dad.usd','${OLD}/Dad.usd','`chs("../asset")`'):
            self.assertEqual(automatic_alias(path,roots),path)
        self.assertEqual(automatic_alias('F:/Show/cache/rig.$F4.bgeo.sc',roots),'$MON/cache/rig.$F4.bgeo.sc')
    def test_posix_unc_and_unmatched_paths(self):
        from soulshot.paths import automatic_alias
        self.assertEqual(automatic_alias('/show/dad.usd',[('SHOW','/show',False)]),'$SHOW/dad.usd')
        self.assertEqual(automatic_alias('/SHOW/dad.usd',[('SHOW','/show',False)]),'/SHOW/dad.usd')
        self.assertEqual(automatic_alias('//SERVER/Show/dad.usd',[('SHOW','//server/show',True)]),'$SHOW/dad.usd')
        self.assertEqual(automatic_alias('relative/dad.usd',[('SHOW','/show',False)]),'relative/dad.usd')
    def test_invalid_and_search_path_variables_not_used(self):
        roots=self.roots({'ROOT':'F:/','PATHS':'F:/a;F:/b','POSIX':'/a:/b','MISSING':'$MISSING'},'ROOT = F:/\nPATHS = F:/a;F:/b\nPOSIX = /a:/b\nMISSING = $MISSING')
        self.assertFalse(roots)
