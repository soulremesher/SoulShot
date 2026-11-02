"""Regression for H22 light menu labels: exercise real menu selection."""
import types
import unittest
from unittest.mock import patch
from test_flat_graph import FlatGraphTests, Parm
from soulshot import houdini as h
from soulshot.houdini import set_menu as real_set_menu

LABELS=('Cylinder','Distant','Disk','Point','Rectangle','Sphere')
TOKENS=('cylinder','distant','disk','point','rectangle','sphere')


class LightCompatibilityTests(FlatGraphTests):
    def native_light_menu(self):
        # All other fake-HOM menus retain the original harness behavior.
        fallback=h.set_menu
        def select(parm,labels):
            return real_set_menu(parm,labels) if parm.name()=='lighttype' else fallback(parm,labels)
        return (patch.object(h,'set_menu',select),
                patch.object(Parm,'menuLabels',lambda p:LABELS,create=True),
                patch.object(Parm,'path',lambda p:'/stage/test_light/'+p.name(),create=True),
                patch.object(Parm,'menuItems',lambda p:TOKENS,create=True),
                patch.object(h.hou,'parmTemplateType',types.SimpleNamespace(String='string',Toggle='toggle'),create=True))

    def test_init_succeeds_with_reported_h22_light_menu(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            for p in self.native_light_menu(): stack.enter_context(p)
            root=self.create()
        shot=h.load(root).shots[0]
        for label,index in (('SPOT_LIGHT',3),('AREA_LIGHT',4),('POINT_LIGHT',3)):
            node=h.tagged(root,'starter:lighting:'+label+':'+shot.id)
            self.assertEqual(node.parm('lighttype').eval(),index)
            self.assertTrue(node.isBypassed())
        spot=h.tagged(root,'starter:lighting:SPOT_LIGHT:'+shot.id)
        self.assertEqual(spot.parm('spotlightenable').eval(),1)
        self.assertNotIn('coneenable',spot.params)

    def test_old_long_label_reproduces_the_reported_failure(self):
        from contextlib import ExitStack
        parm=Parm('lighttype')
        with ExitStack() as stack:
            for p in self.native_light_menu(): stack.enter_context(p)
            with self.assertRaises(h.CompatibilityError) as caught:
                real_set_menu(parm,('Point Light',))
            self.assertIn("'Point'",str(caught.exception))

    def test_light_type_selection_accepts_builds_with_long_labels(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            for p in self.native_light_menu(): stack.enter_context(p)
            stack.enter_context(patch.object(Parm,'menuLabels',lambda p:tuple(n+' Light' for n in LABELS)))
            root=self.create()
        shot=h.load(root).shots[0]
        self.assertEqual(h.tagged(root,'starter:lighting:AREA_LIGHT:'+shot.id).parm('lighttype').eval(),4)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(LightCompatibilityTests(name) for name in LightCompatibilityTests.__dict__ if name.startswith('test_'))
