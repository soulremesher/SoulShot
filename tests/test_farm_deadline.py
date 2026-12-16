"""Tests for Deadline CLI submission backend and rollback."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import test_adapters
from test_flat_graph import FlatGraphTests
from soulshot import batch, farm, farm_deadline, houdini as h, render_versions


class DeadlineBackendTests(unittest.TestCase):
    def setUp(self):
        f = FlatGraphTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.root = f.create()
        project = h.load(self.root)
        project.output_root = '$GDRIVE/renders'
        project.farm = {'backend': 'deadline', 'chunk_size': 4, 'comp_chunk_size': 10, 'client_group': 'gpu'}
        project.shots[0].start = 1001
        project.shots[0].duration = 8
        project.shots[0].comp_enabled = True
        project.shots[0].camera = '/cameras/Shot_01_A'
        h.save(self.root, project)
        h.update_output_parameters(self.root, project.shots[0])

    def test_submit_and_dependency_chain(self):
        calls = []

        def fake_run(exe, args, timeout=10.0):
            calls.append((exe, args, Path(args[0]).read_text(encoding='utf-8'), Path(args[1]).read_text(encoding='utf-8')))
            idx = len(calls)
            return SimpleNamespace(returncode=0, stdout=f'Result=Success\nJobID=dl_job_{idx}\n', stderr='')

        with tempfile.TemporaryDirectory() as tmp:
            hip_path = Path(tmp) / 'show.hip'
            hip_path.write_text('hip', encoding='utf-8')
            fake_exe = Path(tmp) / 'deadlinecommand.exe'
            fake_exe.write_text('exe', encoding='utf-8')
            with patch.object(farm_deadline, 'find_deadline_command', return_value=str(fake_exe)), \
                 patch.object(farm_deadline, '_run_deadline', side_effect=fake_run), \
                 patch.object(farm, 'load_machine_config', return_value={
                     'deadline_command': str(fake_exe),
                     'shared_soulshot_root': '$GDRIVE/Houdini/SoulShot',
                 }), \
                 patch.object(farm, 'portable_path', return_value='$GDRIVE/show_job.hip'), \
                 patch.object(h.hou, 'expandStringAtFrame', side_effect=lambda p, f: p.replace('$GDRIVE', tmp), create=True), \
                 patch.object(h.hou, 'expandString', side_effect=lambda p: p.replace('$GDRIVE', tmp), create=True), \
                 patch.object(h.hou, 'hipFile', SimpleNamespace(path=lambda: str(hip_path), isNewFile=lambda: False, save=lambda: None), create=True), \
                 patch.object(render_versions, 'complete', return_value=False), \
                 patch.object(h, 'validate', return_value=[]):
                result = batch.submit(self.root, None, 'both')

        self.assertEqual(result.backend, 'deadline')
        self.assertEqual(len(calls), 2)
        self.assertIn('ChunkSize=4', calls[0][2])
        self.assertIn('SceneFile=$GDRIVE/show_job.hip', calls[0][3])
        self.assertIn('JobDependencies=dl_job_1', calls[1][2])


def load_tests(loader, tests, pattern):
    return loader.loadTestsFromTestCase(DeadlineBackendTests)
