"""Tests for HQueue direct XML-RPC backend, worker script, dependencies, and rollback."""
import base64
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import test_adapters
from test_flat_graph import FlatGraphTests
from soulshot import batch, farm, farm_hqueue, houdini as h, render_versions
from soulshot.model import Shot


class HQueueBackendTests(unittest.TestCase):
    def setUp(self):
        f = FlatGraphTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.root = f.create()
        project = h.load(self.root)
        project.output_root = '$GDRIVE/renders'
        project.farm = {
            'backend': 'hqueue',
            'chunk_size': 2,
            'comp_chunk_size': 5,
            'client_group': 'gpu',
            'comp_client_group': 'home',
            'priority': 10,
            'sync_wait_seconds': 30,
            'skip_comp_on_farm': False,
        }
        project.shots[0].start = 1001
        project.shots[0].duration = 5
        project.shots[0].comp_enabled = True
        project.shots[0].camera = '/cameras/Shot_01_A'
        h.save(self.root, project)
        h.update_output_parameters(self.root, project.shots[0])

    def test_worker_command_decodes_and_preserves_var_expansion(self):
        cmd = farm_hqueue.build_worker_command(
            '$GDRIVE/proj/test_job.hip', '/stage/Shot_01_A_RENDER',
            1001, 1002, 'render', sync_wait_seconds=15,
        )
        m = re.search(r"b64decode\('([A-Za-z0-9+/=]+)'\)", cmd)
        self.assertIsNotNone(m)
        decoded = base64.b64decode(m.group(1)).decode('utf-8')
        self.assertIn("hip_expr = '$GDRIVE/proj/test_job.hip'", decoded)
        self.assertIn('hou.expandString(hip_expr)', decoded)
        self.assertIn('skip.set(1)', decoded)

    def test_submit_creates_chunked_render_and_dependent_comp_jobs(self):
        submitted_specs = []
        proxy = MagicMock()
        proxy.getClients.return_value = [{'name': 'pc1'}, {'name': 'pc2'}]
        proxy.getClientGroups.return_value = [{'name': 'gpu'}, {'name': 'home'}]

        def fake_newjob(spec):
            submitted_specs.append(spec)
            return len(submitted_specs) * 100

        proxy.newjob.side_effect = fake_newjob

        with tempfile.TemporaryDirectory() as tmp:
            hip_path = Path(tmp) / 'show.hip'
            hip_path.write_text('hip', encoding='utf-8')
            with patch.object(farm_hqueue, 'make_proxy', return_value=proxy), \
                 patch.object(farm, 'load_machine_config', return_value={
                     'hqueue_server': 'http://100.64.0.5:5000',
                     'hqueue_hqroot': '',
                     'hqueue_hfs': '',
                     'shared_soulshot_root': '$GDRIVE/Houdini/SoulShot',
                     'deadline_command': '',
                 }), \
                 patch.object(farm, 'portable_path', return_value='$GDRIVE/proj/show_job.hip'), \
                 patch.object(h.hou, 'expandStringAtFrame', side_effect=lambda p, f: p.replace('$GDRIVE', tmp), create=True), \
                 patch.object(h.hou, 'expandString', side_effect=lambda p: p.replace('$GDRIVE', tmp), create=True), \
                 patch.object(h.hou, 'hipFile', SimpleNamespace(path=lambda: str(hip_path), isNewFile=lambda: False, save=lambda: None), create=True), \
                 patch.object(render_versions, 'complete', return_value=False), \
                 patch.object(h, 'validate', return_value=[]):
                result = batch.submit(self.root, None, 'both')

        self.assertIsInstance(result, farm.SubmissionResult)
        self.assertEqual(result.backend, 'hqueue')
        self.assertEqual(len(submitted_specs), 2)
        render_spec, comp_spec = submitted_specs
        # 5 frames with chunk_size=2 -> 3 chunks (1001-1002, 1003-1004, 1005)
        self.assertEqual(len(render_spec['children']), 3)
        self.assertEqual(render_spec['children'][0]['conditions'], [{'type': 'clientGroup', 'name': 'gpu'}])
        self.assertEqual(render_spec['children'][0]['environment']['SOULSHOT_ROOT'], '$GDRIVE/Houdini/SoulShot')
        # Comp depends on Render job ID 100 and uses comp_client_group='home'
        self.assertEqual(comp_spec['dependencies'], [100])
        self.assertEqual(len(comp_spec['children']), 1)
        self.assertEqual(comp_spec['children'][0]['conditions'], [{'type': 'clientGroup', 'name': 'home'}])

    def test_submit_failure_rolls_back_version_and_skip_frames(self):
        proxy = MagicMock()
        proxy.getClients.return_value = [{'name': 'pc1'}]
        proxy.getClientGroups.return_value = []
        proxy.newjob.side_effect = RuntimeError('HQueue down')

        rop = h.tagged(self.root, 'render:' + h._read(self.root).shots[0].id)
        rop.parm('skiprenderedframes').set(0)

        with tempfile.TemporaryDirectory() as tmp:
            hip_path = Path(tmp) / 'show.hip'
            hip_path.write_text('hip', encoding='utf-8')
            with patch.object(farm_hqueue, 'make_proxy', return_value=proxy), \
                 patch.object(farm, 'load_machine_config', return_value={'hqueue_server': 'http://localhost:5000'}), \
                 patch.object(h.hou, 'expandStringAtFrame', side_effect=lambda p, f: p.replace('$GDRIVE', tmp), create=True), \
                 patch.object(h.hou, 'expandString', side_effect=lambda p: p.replace('$GDRIVE', tmp), create=True), \
                 patch.object(h.hou, 'hipFile', SimpleNamespace(path=lambda: str(hip_path), isNewFile=lambda: False, save=lambda: None), create=True), \
                 patch.object(render_versions, 'complete', return_value=True), \
                 patch.object(h, 'validate', return_value=[]):
                with self.assertRaisesRegex(RuntimeError, 'HQueue down'):
                    batch.submit(self.root, None, 'both')

        self.assertEqual(h._read(self.root).shots[0].render_version, 1)
        self.assertEqual(rop.parm('skiprenderedframes').eval(), 0)

    def test_status_and_cancel(self):
        proxy = MagicMock()
        proxy.getJobs.return_value = [{'id': 100, 'status': 'running'}, {'id': 200, 'status': 'queued'}]
        receipt = farm.SubmissionResult(
            backend='hqueue', batch_name='b',
            jobs=[{'shot': 'Shot_01_A', 'render_job_id': 100, 'comp_job_id': 200}],
        )
        backend = farm_hqueue.HQueueBackend()
        with patch.object(farm_hqueue, 'make_proxy', return_value=proxy):
            text, running = backend.status(receipt, {'hqueue_server': 'http://localhost:5000'})
            self.assertTrue(running)
            self.assertIn('1 running, 1 waiting', text)
            backend.cancel(receipt, {'hqueue_server': 'http://localhost:5000'})
            proxy.cancelJobs.assert_called_once_with([100, 200])


def load_tests(loader, tests, pattern):
    return loader.loadTestsFromTestCase(HQueueBackendTests)
