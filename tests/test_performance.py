"""Performance regressions: equivalent JSON, editable snapshots and live graph queries."""
import json
import unittest
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import Mock,patch
import test_adapters
from test_flat_graph import FlatGraphTests
from soulshot import houdini as h,graph,pipeline
from soulshot.model import Character
class PerformanceTests(unittest.TestCase):
    def setUp(self):
        self.fixture=FlatGraphTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.root=self.fixture.create()
    def test_serialization_identical_to_asdict(self):
        p=h.load(self.root);p.characters=[Character('Father','$MON/Father.usd',rig_path='$MON/Father.bgeo.sc')]
        p.global_aovs={'albedo':True,'hitN':False};p.shots[0].characters=[p.characters[0].id]
        p.shots[0].description='Unicode: '+chr(233)+chr(54620)
        self.assertEqual(p.dumps(),json.dumps(asdict(p),ensure_ascii=False,sort_keys=True))
        p.shots[0].duration=0
        with self.assertRaises(ValueError):p.dumps()
    def test_all_editable_containers_are_independent(self):
        p=h.load(self.root);p.characters=[Character('Dad','$MON/Dad.usd')]
        p.shots[0].characters=[p.characters[0].id];p.global_aovs={'albedo':True};h.save(self.root,p)
        edit=h.load(self.root);edit.shots[0].characters.clear();edit.shots[0].sections_enabled['layout']=False
        edit.shots[0].inherit['layout']='changed';edit.characters[0].path='changed';edit.global_aovs['albedo']=False
        original=h.load(self.root)
        self.assertEqual(original.shots[0].characters,[p.characters[0].id]);self.assertEqual(original.shots[0].sections_enabled,{})
        self.assertEqual(original.shots[0].inherit,{});self.assertEqual(original.characters[0].path,'$MON/Dad.usd')
        self.assertTrue(original.global_aovs['albedo'])
    def test_connectivity_matches_live_and_refreshes_after_rewire(self):
        shot=h.load(self.root).shots[0];entry=h.tagged(self.root,'layout:'+shot.id);end=h.tagged(self.root,'terminal:layout:'+shot.id)
        snapshot=graph.connectivity(self.root)
        self.assertEqual(graph.members(self.root,entry,end,shot.id),graph.members(self.root,entry,end,shot.id,snapshot))
        artist=self.fixture.stage.createNode('null','NEW_ARTIST_NODE');artist.setInput(0,end.inputs()[0]);end.setInput(0,artist)
        self.assertIn(artist,graph.members(self.root,entry,end,shot.id))
        with patch.object(graph,'connectivity',wraps=graph.connectivity) as collect:graph.organize(self.root)
        self.assertEqual(collect.call_count,1);self.assertEqual(end.inputs()[0],artist)
        with patch.object(graph,'connectivity',wraps=graph.connectivity) as collect:pipeline.groups(self.root)
        self.assertEqual(collect.call_count,1)
    def test_missing_optional_parameter_avoids_irrelevant_scan(self):
        node=Mock();node.parm.return_value=None;node.parms.side_effect=AssertionError('unnecessary scan')
        self.assertIsNone(h.parameter(node,('missing',),required=False))
    def test_exact_lookup_and_namespace_fallback_priority(self):
        parent=Mock();category=parent.childTypeCategory.return_value
        category.nodeTypes.side_effect=AssertionError('unnecessary registry enumeration')
        with patch.object(h.hou,'nodeType',return_value=SimpleNamespace(name=lambda:'null'),create=True):h.node_of(parent,('null',),'FAST_NULL')
        parent.createNode.assert_called_once_with('null',node_name='FAST_NULL')
        parent.reset_mock();category.nodeTypes.side_effect=None;category.nodeTypes.return_value={'preferred::2.0':None,'fallback':None}
        with patch.object(h.hou,'nodeType',return_value=None,create=True):h.node_of(parent,('preferred','fallback'),'KEEP_PRIORITY')
        parent.createNode.assert_called_once_with('preferred::2.0',node_name='KEEP_PRIORITY')
def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(PerformanceTests)
