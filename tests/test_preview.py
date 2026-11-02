"""Preview data, graph isolation and ordered assembly regression tests."""
import json
import os
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch
from soulshot.model import Project,Shot
from soulshot import preview_files as files
from test_flat_graph import FlatGraphTests
from soulshot import houdini as h,batch,preview,migrations


def png(path,width=32,height=24,color=(255,0,0)):
    def chunk(kind,data):return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    data=b''.join(b'\0'+bytes(color)*width for _ in range(height))
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0))+
                          chunk(b'IDAT',zlib.compress(data))+chunk(b'IEND',b''))


class PreviewDataTests(unittest.TestCase):
    def test_old_json_defaults_preview_true_and_roundtrip_independent_flags(self):
        p=Project('Scene','$HIP/render',shots=[Shot(render_enabled=False,comp_enabled=True)])
        data=json.loads(p.dumps());del data['shots'][0]['preview_enabled']
        restored=Project.loads(json.dumps(data));shot=restored.shots[0]
        self.assertTrue(shot.preview_enabled)
        shot.preview_enabled=False
        restored=Project.loads(restored.dumps());shot=restored.shots[0]
        self.assertFalse(shot.preview_enabled);self.assertFalse(shot.render_enabled);self.assertTrue(shot.comp_enabled)
        self.assertEqual(restored.preview_root,'$HIP/render/Scene/previews')

    def test_selection_is_natural_ui_order_and_independent_of_final_flags(self):
        a=Shot(name='Shot_02_A',render_enabled=False,comp_enabled=False)
        b=Shot(name='Shot_01_B',preview_enabled=False)
        c=Shot(name='Shot_01_A',render_enabled=False,comp_enabled=False)
        p=Project('Scene','$HIP',shots=[a,b,c])
        self.assertEqual(preview.selected(p),[c,a])
        self.assertEqual(preview.selected(p,[a.id,b.id]),[a])
        self.assertEqual(batch.enabled_kinds(c,'preview'),['preview'])
        self.assertEqual(batch.enabled_kinds(c,'both'),[])

    def test_versions_include_incomplete_runs_and_manifest_exact_ranges(self):
        p=Project('Scene','$HIP',shots=[Shot(start=-2,duration=3),Shot(name='Shot_02_A',start=0,duration=2)])
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
            first=files.reserve(tmp,p,p.shots,'unused')
            second=files.reserve(tmp,p,p.shots,'unused')
            files.mark(second,'incomplete')
            third=files.reserve(tmp,p,p.shots,'unused')
            self.assertEqual([x.parent.name for x in (first,second,third)],['v001','v002','v003'])
            self.assertEqual([f.name for f in files.ordered_frames(files.load(first))],['-002.png','-001.png','0000.png','0000.png','0001.png'])
            with self.assertRaisesRegex(ValueError,'missing or empty'):files.assemble(first)
            self.assertFalse(Path(files.load(first)['output']).exists())

    def test_empty_preview_selection_rejected_before_submission(self):
        p=Project('Scene','$HIP',shots=[Shot(preview_enabled=False)])
        self.assertEqual(preview.selected(p),[])
        self.assertTrue(batch.enabled_kinds(p.shots[0],'render'))

    def test_single_frame_scene_and_ffmpeg_failure(self):
        try:ffmpeg=files.find_ffmpeg(os.getenv('HFS',r'D:\Houdini 22.0.459'))
        except ValueError:self.skipTest('FFmpeg not installed')
        project=Project('One','$HIP',width=32,height=24,shots=[Shot(duration=1)])
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
            manifest=files.reserve(tmp,project,project.shots,ffmpeg)
            for frame in files.ordered_frames(files.load(manifest)):png(frame)
            output=files.assemble(manifest)
            self.assertEqual(files.load(manifest)['frame_count'],1)
            self.assertTrue(Path(output).is_file())
            self.assertTrue(files.load(manifest)['frames_removed'])
            self.assertFalse((Path(output).parent/'frames').exists())
            self.assertFalse((Path(output).parent/'assembly').exists())
            second=files.reserve(tmp,project,project.shots,ffmpeg)
            for frame in files.ordered_frames(files.load(second)):png(frame)
            with patch.object(files,'encoder',return_value='invalid_encoder'):
                with self.assertRaisesRegex(RuntimeError,'FFmpeg failed'):files.assemble(second)
            self.assertEqual(files.load(second)['status'],'failed')
            self.assertFalse(Path(files.load(second)['output']).exists())
            self.assertTrue(all(f.is_file() for f in files.ordered_frames(files.load(second))))

    def test_completed_run_cannot_be_assembled_again(self):
        p=Project('Scene','$HIP',shots=[Shot(duration=1)])
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
            manifest=files.reserve(tmp,p,p.shots,'unused');files.mark(manifest,'complete')
            with self.assertRaisesRegex(ValueError,'already complete'):files.assemble(manifest)

    def test_h264_assembly_exact_order_fps_and_resolution(self):
        try:ffmpeg=files.find_ffmpeg(os.getenv('HFS',r'D:\Houdini 22.0.459'))
        except ValueError:self.skipTest('FFmpeg not installed')
        # Overlapping/nonconsecutive source numbering, different lengths/resolutions.
        shots=[Shot(start=1001,duration=2),Shot(name='Shot_01_B',start=1002,duration=3),Shot(name='Shot_02_A',start=-1,duration=1)]
        project=Project('Scene','$HIP',fps=30,width=32,height=24,shots=shots)
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
            manifest=files.reserve(tmp,project,shots,ffmpeg);data=files.load(manifest)
            colors=[(255,0,0),(0,255,0),(0,0,255)]
            for i,record in enumerate(data['shots']):
                for frame in record['frames']:png(frame,32+i*2,24,colors[i])
            output=files.assemble(manifest)
            self.assertEqual(files.load(manifest)['frame_count'],6)
            decoded=subprocess.run([ffmpeg,'-v','error','-i',output,'-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True,check=True)
            frame_size=32*24*3
            self.assertEqual(len(decoded.stdout),6*frame_size)
            order=[]
            for i in range(6):
                center=decoded.stdout[i*frame_size+(12*32+16)*3:i*frame_size+(12*32+16)*3+3]
                order.append(max(range(3),key=lambda c:center[c]))
            self.assertEqual(order,[0,0,1,1,1,2])
            self.assertTrue((Path(output).parent/'frames.ffconcat').is_file())


class PreviewGraphTests(FlatGraphTests):
    def test_native_output_context_and_final_settings_unchanged(self):
        root=self.create();shot=h.load(root).shots[0]
        node=h.tagged(root,'preview:'+shot.id)
        self.assertEqual(node.kind,'flipbook');self.assertEqual(node.parent().kind,'ropnet')
        self.assertFalse(node.inputs())
        self.assertEqual(node.parm('loppath').value,h.tagged(root,'settings:'+shot.id).path())
        self.assertEqual(node.parm('f').value,(shot.start,shot.end,1))
        beauty=h.tagged(root,'render_native:'+shot.id);beauty.parm('picture').set('$CUSTOM/beauty.$F4.exr')
        before=set(h.managed_nodes(root));h.organize(root);h.organize(root)
        self.assertEqual(before,set(h.managed_nodes(root)))
        self.assertEqual(beauty.parm('picture').value,'$CUSTOM/beauty.$F4.exr')

    def test_older_project_update_only_adds_missing_previews(self):
        root=self.create();project=h.load(root);project.pipeline_version=1;h.save(root,project)
        h.tagged(root,'preview_outputs').destroy();h._node_cache.clear()
        native=h.tagged(root,'render_native:'+project.shots[0].id)
        native.parm('artist_quality').set(99)
        with patch.object(migrations,'migrate_shot',return_value=False) as migrate:migrations.update(root);migrate.assert_called_once()
        self.assertEqual(native.parm('artist_quality').value,99)
        before=set(h.managed_nodes(root));migrations.update(root)
        self.assertEqual(before,set(h.managed_nodes(root)))
        self.assertEqual(h.load(root).pipeline_version,migrations.CURRENT)

    def test_preview_build_does_not_reserve_or_cook_stages(self):
        root=self.create()
        with patch.object(preview,'prepare') as prepare,patch.object(preview,'validate') as validate:
            final=batch.rebuild(root,None,'preview')
            prepare.assert_not_called();validate.assert_not_called()
        self.assertIsNone(final.userData('soulshot.preview_manifest'))
        guard=h.tagged(root,'batch_preview_guard')
        shot=h.load(root).shots[0]
        self.assertEqual(h.tagged(root,'batch_preview:'+shot.id).inputs(),(guard,))
        self.assertIn('Submit',guard.parm('script').value)

    def test_preview_top_chain_is_sequential_and_final_rebuild_is_independent(self):
        root=self.create();h.add_shot(root,Shot(name='Shot_02_A'))
        project=h.load(root);shots=preview.selected(project)
        with patch.object(preview,'prepare',return_value=(shots,Path('test_manifest.json'))):
            final=batch.rebuild(root,None,'preview',snapshot=Path('test.hip'))
        a=h.tagged(root,'batch_preview:'+shots[0].id);b=h.tagged(root,'batch_preview:'+shots[1].id)
        self.assertEqual(b.inputs(),(a,));self.assertEqual(final.inputs(),(b,))
        self.assertEqual(a.parm('singletask').value,1)
        self.assertEqual(final.kind,'pythonscript')
        wires={n:n.inputs() for n in h.tagged(root,'topnet').children()}
        batch.organize(root);self.assertEqual(wires,{n:n.inputs() for n in h.tagged(root,'topnet').children()})
        batch.rebuild(root,None,'both')
        self.assertEqual(h.tagged(root,'all_shots').kind,'merge')
        self.assertFalse(any((n.userData(h.ROLE) or '').startswith('batch_preview:') for n in h.managed_nodes(root)))


def load_tests(loader,tests,pattern):
    return unittest.TestSuite([loader.loadTestsFromTestCase(PreviewDataTests),
        unittest.TestSuite(PreviewGraphTests(n) for n in PreviewGraphTests.__dict__ if n.startswith('test_'))])
