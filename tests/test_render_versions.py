"""Disk-backed version planning and submission rollback; no image renderer."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch,Mock
from soulshot import houdini as h,render_versions as rv,batch,render_pipeline as rp
from soulshot.model import Shot
from test_flat_graph import FlatGraphTests

class RenderVersionTests(unittest.TestCase):
    def setUp(self):
        fixture=FlatGraphTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        self.root=fixture.create()
        scratch=(Path.cwd()/'work').resolve();self.assertTrue(scratch.is_relative_to(Path.cwd().resolve()));scratch.mkdir(exist_ok=True)
        temp=tempfile.TemporaryDirectory(dir=scratch);self.addCleanup(temp.cleanup);self.folder=Path(temp.name)
        p=h.load(self.root);p.output_root='$SOUL_RENDER';p.shots[0].start=1;p.shots[0].duration=3
        h.save(self.root,p);self.shot=p.shots[0];self.sid=self.shot.id
        def expand(text,frame=1):
            text=text.replace('$SOUL_RENDER',str(self.folder)).replace('$HIP',str(self.folder))
            return re.sub(r'\$F(\d*)',lambda m:str(int(frame)).zfill(int(m[1] or '0')),text)
        self.expand=expand
        for key,value in (('expandStringAtFrame',expand),('expandString',expand)):
            p=patch.object(h.hou,key,value,create=True);p.start();self.addCleanup(p.stop)
        self.picture=h.tagged(self.root,'render_native:'+self.sid).parm('picture')
        self.picture.set(h.load(self.root).output(self.shot))
        self.comp=h.tagged(self.root,'comp_output:'+self.sid).parm('picture')
        self.comp.set(h.load(self.root).output(self.shot,'comp'))
    def fill(self,version=1,frames=(1,2,3),crypto=False,empty=()):
        pattern=rv.version_path(self.picture.rawValue(),version)
        if crypto:pattern=rp.crypto_picture(pattern)
        for frame in frames:
            path=Path(self.expand(pattern,frame));path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(b'' if frame in empty else b'EXR_TEST_PLACEHOLDER')
    def planned(self):return rv.plan(self.root,[self.sid])
    def test_first_version_and_planning_does_not_create_folders(self):
        plan=self.planned();self.assertEqual(plan.project.shot(self.sid).render_version,1)
        self.assertEqual(list(self.folder.iterdir()),[])
        plan.apply();self.assertIn('/v001/',self.picture.rawValue())
        self.assertTrue(self.picture.rawValue().startswith('$SOUL_RENDER/'))
    def test_full_sequence_advances_then_empty_latest_is_reused(self):
        self.fill();plan=self.planned();self.assertEqual(plan.project.shot(self.sid).render_version,2)
        plan.apply();self.assertIn('/v002/',self.picture.rawValue());self.assertIn('/v002/',self.comp.rawValue())
        Path(self.expand(self.picture.rawValue())).parent.mkdir(parents=True)
        retry=self.planned();self.assertEqual(retry.project.shot(self.sid).render_version,2)
    def test_managed_comp_tracks_output_root_after_version_advance(self):
        self.fill();self.planned().apply()
        p=h.load(self.root);p.output_root='$NEW_RENDER';h.save(self.root,p)
        rp.link_comp(self.root,p.shot(self.sid))
        self.assertEqual(self.comp.rawValue(),p.output(p.shot(self.sid),'comp'))
        self.assertIn('/v002/',self.comp.rawValue())
    def test_partial_selected_interval_does_not_count_as_complete_shot(self):
        p=h.load(self.root);p.shots[0].render_start=2;p.shots[0].render_end=3;h.save(self.root,p)
        self.fill(frames=(2,3));self.assertEqual(self.planned().project.shot(self.sid).render_version,1)
        self.fill(frames=(1,));self.assertEqual(self.planned().project.shot(self.sid).render_version,2)
    def test_zero_byte_and_unrelated_files_do_not_complete_version(self):
        self.fill(empty=(2,));self.assertEqual(self.planned().project.shot(self.sid).render_version,1)
        self.fill(frames=(2,));self.assertEqual(self.planned().project.shot(self.sid).render_version,2)
    def test_disk_latest_recovers_stale_metadata_without_overwriting_old_versions(self):
        self.fill(1);self.fill(4,frames=(1,))
        self.assertEqual(self.planned().project.shot(self.sid).render_version,4)
        self.fill(4,frames=(2,3));self.assertEqual(self.planned().project.shot(self.sid).render_version,5)
    def test_handles_are_required_for_completion(self):
        p=h.load(self.root);p.shots[0].handles_before=1;p.shots[0].handles_after=1;h.save(self.root,p)
        self.fill();self.assertEqual(self.planned().project.shot(self.sid).render_version,1)
        self.fill(frames=(0,4));self.assertEqual(self.planned().project.shot(self.sid).render_version,2)
    def test_crypto_must_be_complete_and_expression_is_preserved(self):
        p=h.load(self.root);p.shots[0].cryptomatte=True;h.save(self.root,p)
        node=h.tag(self.root.parent().createNode('karmacryptomatte','CRYPTO_TEST'),p,'crypto:'+self.sid)
        node.parm('cryptopicture').setExpression(rp.CRYPTO_EXPRESSION)
        self.fill();self.assertEqual(self.planned().project.shot(self.sid).render_version,1)
        self.fill(crypto=True);plan=self.planned();self.assertEqual(plan.project.shot(self.sid).render_version,2)
        plan.apply();self.assertEqual(node.parm('cryptopicture').rawValue(),rp.CRYPTO_EXPRESSION)
        self.assertIn('/v002/',rp.crypto_picture(self.picture.rawValue()))
    def test_custom_beauty_directory_and_variables_preserved(self):
        self.picture.set('$SOUL_RENDER/custom/v007/beauty.$F4.exr');self.fill(7)
        plan=self.planned();plan.apply()
        self.assertEqual(self.picture.rawValue(),'$SOUL_RENDER/custom/v008/beauty.$F4.exr')
        self.assertEqual(h.load(self.root).shot(self.sid).render_version,8)
        current=h.load(self.root).shot(self.sid)
        h.update_shot(self.root,replace(current,description='Preserve my custom output'))
        self.assertEqual(self.picture.rawValue(),'$SOUL_RENDER/custom/v008/beauty.$F4.exr')
    def test_custom_comp_output_is_not_overwritten(self):
        self.comp.set('$SOUL_RENDER/artist_comp/result.$F4.exr');self.fill()
        plan=self.planned();plan.apply();self.assertEqual(self.comp.rawValue(),'$SOUL_RENDER/artist_comp/result.$F4.exr')
    def test_ambiguous_paths_fail_without_changing_anything(self):
        original=self.root.userData(h.DATA);self.picture.set('$SOUL_RENDER/custom/beauty.$F4.exr')
        with self.assertRaisesRegex(ValueError,'v001'):self.planned()
        self.assertEqual(self.root.userData(h.DATA),original)
        self.picture.setExpression('"/some/custom/path"')
        with self.assertRaisesRegex(ValueError,'v001'):self.planned()
        self.assertEqual(self.root.userData(h.DATA),original)
    def test_plan_apply_rollback_restores_data_paths_and_managed_markers(self):
        original=self.root.userData(h.DATA);picture=self.picture.rawValue();comp=self.comp.rawValue()
        native=h.tagged(self.root,'render_native:'+self.sid);fields=native.userData(rp.FIELDS)
        self.fill();plan=self.planned();plan.apply();plan.rollback()
        self.assertEqual(self.root.userData(h.DATA),original);self.assertEqual(self.picture.rawValue(),picture)
        self.assertEqual(self.comp.rawValue(),comp);self.assertEqual(native.userData(rp.FIELDS),fields)
    def test_unselected_and_comp_only_shots_do_not_advance(self):
        self.fill();p=h.load(self.root);p.shots[0].render_enabled=False;h.save(self.root,p)
        self.assertFalse(self.planned().changed);self.assertFalse(rv.plan(self.root,[]).changed)
    def submit_context(self):
        source=self.folder/'test.hip';source.write_bytes(b'HIP_TEST_PLACEHOLDER')
        hip=SimpleNamespace(path=lambda:str(source),isNewFile=lambda:False,save=Mock())
        return hip
    def test_submit_uses_versioned_paths_and_snapshot_without_range_override(self):
        self.fill();hip=self.submit_context();queue=Mock()
        with patch.object(h.hou,'hipFile',hip,create=True),patch.object(h,'validate',return_value=[]),patch.object(batch,'rebuild',return_value=queue) as build:
            result=batch.submit(self.root,[self.sid],'both')
        self.assertIs(result,queue);self.assertIn('/v002/',self.picture.rawValue())
        queue.cookWorkItems.assert_called_once_with(block=False)
        self.assertEqual(h.load(self.root).shot(self.sid).render_version,2)
        self.assertTrue(list(self.folder.glob('test_SoulShot_job_*.hip')))
        self.assertFalse(Path(self.expand(rv.version_path(self.comp.rawValue(),2))).parent.exists())
    def test_failed_queue_build_restores_state_and_allocates_no_version(self):
        self.fill();hip=self.submit_context();old=self.root.userData(h.DATA);picture=self.picture.rawValue()
        with patch.object(h.hou,'hipFile',hip,create=True),patch.object(h,'validate',return_value=[]),patch.object(batch,'rebuild',side_effect=RuntimeError('build failed')):
            with self.assertRaisesRegex(RuntimeError,'build failed'):batch.submit(self.root,[self.sid],'both')
        self.assertEqual(self.root.userData(h.DATA),old);self.assertEqual(self.picture.rawValue(),picture)
        self.assertFalse(Path(self.expand(rv.version_path(picture,2))).parent.exists())
    def test_build_only_does_not_version_outputs(self):
        self.fill();old=self.picture.rawValue()
        batch.rebuild(self.root)
        self.assertEqual(self.picture.rawValue(),old)
        self.assertEqual(h.load(self.root).shot(self.sid).render_version,1)

    def test_setup_failure_leaves_empty_version_reusable_without_advancing_again(self):
        self.fill();hip=self.submit_context();hip.save.side_effect=OSError('save failed');queue=Mock()
        old=self.root.userData(h.DATA);picture=self.picture.rawValue()
        with patch.object(h.hou,'hipFile',hip,create=True),patch.object(h,'validate',return_value=[]),patch.object(batch,'rebuild',return_value=queue):
            with self.assertRaisesRegex(OSError,'save failed'):batch.submit(self.root,[self.sid],'both')
        self.assertEqual(self.root.userData(h.DATA),old);self.assertEqual(self.picture.rawValue(),picture)
        self.assertTrue(Path(self.expand(rv.version_path(picture,2))).parent.is_dir())
        self.assertEqual(self.planned().project.shot(self.sid).render_version,2)
        queue.cookWorkItems.assert_not_called()
    def test_worker_failure_keeps_selected_version_for_retry(self):
        self.fill();hip=self.submit_context();queue=Mock();queue.cookWorkItems.side_effect=RuntimeError('worker failed')
        with patch.object(h.hou,'hipFile',hip,create=True),patch.object(h,'validate',return_value=[]),patch.object(batch,'rebuild',return_value=queue):
            with self.assertRaisesRegex(RuntimeError,'worker failed'):batch.submit(self.root,[self.sid],'both')
        self.assertEqual(h.load(self.root).shot(self.sid).render_version,2)
        self.assertIn('/v002/',self.picture.rawValue())
        self.assertEqual(self.planned().project.shot(self.sid).render_version,2)
    def test_invalid_later_shot_does_not_change_previously_planned_shot(self):
        h.add_shot(self.root,Shot(name='Shot_02_A'));second=h.load(self.root).shots[-1]
        h.tagged(self.root,'render_native:'+second.id).parm('picture').set('$SOUL_RENDER/no_version/file.$F4.exr')
        self.fill();old=self.root.userData(h.DATA);picture=self.picture.rawValue()
        with self.assertRaisesRegex(ValueError,'v001'):rv.plan(self.root,[self.sid,second.id])
        self.assertEqual(self.root.userData(h.DATA),old);self.assertEqual(self.picture.rawValue(),picture)

    def test_locked_later_parameter_rolls_back_already_updated_beauty(self):
        self.fill();old=self.picture.rawValue();data=self.root.userData(h.DATA)
        plan=self.planned()
        with patch.object(self.comp,'set',side_effect=RuntimeError('locked comp output')):
            with self.assertRaisesRegex(RuntimeError,'locked comp output'):plan.apply()
        self.assertEqual(self.picture.rawValue(),old)
        self.assertEqual(self.root.userData(h.DATA),data)
        plan.rollback()
        self.assertEqual(self.picture.rawValue(),old)
    def test_windows_path_spelling_and_frame_tokens_are_preserved(self):
        self.assertEqual(rv.version_path(r'$ROOT\Film\v001\image.$F4.exr',12),r'$ROOT\Film\v012\image.$F4.exr')

    def test_newer_artist_edit_is_preserved_if_plan_was_never_applied(self):
        self.fill();plan=self.planned();p=h.load(self.root)
        p.shots[0].description='Newer artist edit';h.save(self.root,p);newer=self.root.userData(h.DATA)
        with self.assertRaisesRegex(ValueError,'data changed'):plan.apply()
        plan.rollback()
        self.assertEqual(self.root.userData(h.DATA),newer)

    def test_custom_crypto_version_never_moves_backwards(self):
        p=h.load(self.root)
        node=h.tag(self.root.parent().createNode('karmacryptomatte','CUSTOM_CRYPTO'),p,'crypto:'+self.sid)
        node.parm('cryptopicture').set('$SOUL_RENDER/mattes/v003/custom.$F4.exr')
        self.fill()
        for frame in (1,2,3):
            path=Path(self.expand(node.parm('cryptopicture').rawValue(),frame));path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'CRYPTO_TEST')
        plan=self.planned();self.assertEqual(plan.project.shot(self.sid).render_version,3)
        plan.apply();self.assertIn('/v003/',self.picture.rawValue())
        self.assertEqual(node.parm('cryptopicture').rawValue(),'$SOUL_RENDER/mattes/v003/custom.$F4.exr')

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(RenderVersionTests)
