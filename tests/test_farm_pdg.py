"""Tests for parallel chunked PDG Farm TOP graph builder."""
import types
import unittest
from unittest.mock import patch
import test_adapters
from test_flat_graph import FlatGraphTests
from soulshot import batch, farm_pdg, houdini as h
from soulshot.model import Shot


class PDGFarmTests(unittest.TestCase):
    def setUp(self):
        f = FlatGraphTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.root = f.create()
        h.add_shot(self.root, Shot(name='Shot_02_A'))
        project = h.load(self.root)
        for shot in project.shots:
            shot.comp_enabled = True
        project.farm = {'backend': 'pdg_farm', 'chunk_size': 3, 'comp_chunk_size': 10}
        h.save(self.root, project)
        self.tops = h.tagged(self.root, 'topnet')

        orig_category = self.tops.childTypeCategory

        def extended_category():
            cat = orig_category()
            orig_types = cat.nodeTypes
            cat.nodeTypes = lambda: dict(orig_types(), hqueuescheduler=None, waitforall=None)
            return cat

        self.tops.childTypeCategory = extended_category

    def test_parallel_chunked_graph_creates_wait_barriers_and_preserves_local_mode(self):
        project = h.load(self.root)
        cfg = {'chunk_size': 3, 'comp_chunk_size': 10, 'skip_comp_on_farm': False, 'scheduler_node': ''}
        machine = {'hqueue_server': 'http://100.64.0.5:5000', 'hqueue_hqroot': '//HOME/hqroot'}
        final = farm_pdg.build_parallel_queue(self.root, project, None, '$GDRIVE/job.hip', cfg, machine)

        self.assertEqual(self.tops.userData('soulshot.queue_mode'), 'pdg_farm')
        sched = next(n for n in self.tops.children() if n.kind == 'hqueuescheduler')
        self.assertEqual(sched.parm('hq_server').eval(), 'http://100.64.0.5:5000')
        self.assertEqual(sched.parm('hq_shared_dir').eval(), '//HOME/hqroot')

        fetches = [n for n in self.tops.children() if n.kind == 'ropfetch' and n.userData('soulshot.canonical')]
        self.assertEqual(len(fetches), 4)
        for node in fetches:
            self.assertEqual(node.parm('singletask').eval(), 0)
            self.assertEqual(node.parm('externalhip').eval(), '$GDRIVE/job.hip')
            self.assertEqual(node.parm('topscheduler').eval(), sched.path())

        waits = [n for n in self.tops.children() if n.kind == 'waitforall']
        self.assertEqual(len(waits), 2)
        self.assertEqual(len([i for i in final.inputs() if i is not None]), 2)

        # Switching back to Local serial rebuild replaces parallel graph cleanly
        batch.rebuild(self.root, None, 'both', '$HIP/local.hip', reuse=True)
        self.assertEqual(self.tops.userData('soulshot.queue_mode'), 'both')
        local_fetches = [n for n in self.tops.children() if n.kind == 'ropfetch' and n.userData('soulshot.canonical')]
        self.assertTrue(all(n.parm('singletask').eval() == 1 for n in local_fetches))


def load_tests(loader, tests, pattern):
    return loader.loadTestsFromTestCase(PDGFarmTests)
