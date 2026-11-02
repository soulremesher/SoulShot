"""Partial final renders preserve editorial timing and preview duration."""
import json
import unittest
from dataclasses import replace
from unittest.mock import patch,Mock
from soulshot.model import Shot,Project
from soulshot import houdini as h,batch
from test_flat_graph import FlatGraphTests

class RenderRangeTests(unittest.TestCase):
    def test_default_tracks_duration_and_handles(self):
        shot=Shot(start=1,duration=48)
        self.assertEqual(shot.render_range,(1,48))
        self.assertEqual(replace(shot,duration=72,handles_before=2).render_range,(-1,72))
    def test_partial_is_inclusive_and_does_not_change_timing(self):
        shot=Shot(start=1001,duration=100,render_start=1051,render_end=1100)
        shot.validate()
        self.assertEqual(shot.render_range,(1051,1100))
        self.assertEqual((shot.start,shot.end,shot.duration),(1001,1100,100))
        self.assertEqual(replace(shot,name='Shot_02_B',duration=120).render_range,(1051,1100))
    def test_single_and_negative_frames(self):
        for start,end in ((5,5),(-10,-3),(0,0)):
            shot=Shot(render_start=start,render_end=end);shot.validate()
            self.assertEqual(shot.render_range,(start,end))
    def test_validation_rejects_partial_reversed_and_non_integer_ranges(self):
        for start,end in ((1,None),(None,2),(3,2),(True,4),(1,3.5),('1',3)):
            with self.assertRaises(ValueError):Shot(render_start=start,render_end=end).validate()
    def test_roundtrip_and_legacy_defaults(self):
        p=Project('Film','$HIP/render',shots=[Shot(render_start=1020,render_end=1050)])
        self.assertEqual(Project.loads(p.dumps()),p)
        data=json.loads(p.dumps())
        del data['shots'][0]['render_start'];del data['shots'][0]['render_end']
        legacy=Project.loads(json.dumps(data)).shots[0]
        self.assertEqual(legacy.render_range,legacy.full_range)
    def test_edit_configures_render_and_comp_but_not_preview(self):
        fixture=FlatGraphTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        root=fixture.create();shot=h.load(root).shots[0]
        preview=h.tagged(root,'preview:'+shot.id)
        original_preview=preview.parmTuple('f').value
        h.update_shot(root,replace(shot,render_start=1041,render_end=1060))
        for role in ('render:','comp_output:'):
            self.assertEqual(h.tagged(root,role+shot.id).parmTuple('f').value,(1041,1060,1))
        self.assertEqual(preview.parmTuple('f').value,original_preview)
        batch.rebuild(root)
        self.assertEqual(h.tagged(root,'batch_render:'+shot.id).parm('framegeneration').value,'ROP Node Configuration')
        restored=replace(h.load(root).shot(shot.id),render_start=None,render_end=None)
        h.update_shot(root,restored)
        self.assertEqual(h.tagged(root,'render:'+shot.id).parmTuple('f').value,(*shot.full_range,1))

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(RenderRangeTests)
