import unittest
from dataclasses import replace
from soulshot.model import Project, Shot, slug


class ModelTests(unittest.TestCase):
    def project(self):
        s = Shot()
        return Project("Film", "$HIP/renders", shots=[s], active=s.id)

    def test_duration_inclusive(self):
        self.assertEqual(Shot(start=1001,duration=80).end,1080)

    def test_one_frame(self):
        self.assertEqual(Shot(start=0,duration=1).end,0)

    def test_handles(self):
        self.assertEqual(Shot(start=1001,duration=80,handles_before=8,handles_after=8).render_range,(993,1088))

    def test_negative_frames(self):
        shot = Shot(start=-10,duration=5)
        shot.validate()
        self.assertEqual(shot.end,-6)

    def test_roundtrip(self):
        p=self.project()
        self.assertEqual(Project.loads(p.dumps()),p)

    def test_rename_preserves_identity_and_paths(self):
        p=self.project(); s=p.shots[0]
        updated=replace(s,name="New display name")
        self.assertEqual(s.id,updated.id)
        self.assertEqual(p.output(s),p.output(updated))

    def test_duplicate_independent_identity(self):
        p=self.project(); s=p.shots[0]
        d=p.duplicate(s.id,"shot_020")
        self.assertNotEqual(d.id,s.id)
        self.assertNotEqual(d.key,s.key)
        self.assertEqual(d.duration,s.duration)

    def test_duplicate_collision(self):
        p=self.project()
        with self.assertRaises(ValueError): p.duplicate(p.active,"SHOT_01_A")

    def test_slug_collision(self):
        p=self.project()
        p.shots=[Shot(name="Shot A"),Shot(name="Shot_A")]
        p.active=""
        with self.assertRaises(ValueError): p.validate()

    def test_no_duration(self):
        with self.assertRaises(ValueError): Shot(duration=0).validate()

    def test_negative_handles(self):
        with self.assertRaises(ValueError): Shot(handles_before=-1).validate()

    def test_partial_resolution(self):
        with self.assertRaises(ValueError): Shot(width=1920).validate()

    def test_bad_camera(self):
        with self.assertRaises(ValueError): Shot(camera="obj/cam1").validate()

    def test_shot_aspect_validation_and_legacy_metadata(self):
        import json
        for aspect in (-1,float('nan'),float('inf'),True,'1.0'):
            with self.assertRaises(ValueError): Shot(pixel_aspect=aspect).validate()
        data=json.loads(self.project().dumps())
        del data['shots'][0]['pixel_aspect']
        data['shots'][0]['comp_enabled']=True
        data['shots'][0]['render_version']=4
        restored=Project.loads(json.dumps(data)).shots[0]
        self.assertEqual(restored.pixel_aspect,0)
        self.assertTrue(restored.comp_enabled)
        self.assertEqual(restored.render_version,4)

    def test_output_version_independence(self):
        p=self.project(); s=p.shots[0]
        modified=replace(s,comp_version=3)
        self.assertEqual(p.output(s),p.output(modified))
        self.assertIn("comp/v003",p.output(modified,"comp"))

    def test_output_paths(self):
        p=self.project()
        self.assertEqual(p.output(p.shots[0]),"$HIP/renders/Film/Shot_01_A/render/v001/Shot_01_A_render.$F4.exr")

    def test_invalid_version(self):
        with self.assertRaises(ValueError): Shot(render_version=0).validate()

    def test_unsupported_schema(self):
        with self.assertRaises(ValueError): Project.loads('{"schema":99}')

    def test_missing_active(self):
        p=self.project(); p.active="missing"
        with self.assertRaises(ValueError): p.validate()

    def test_windows_reserved(self):
        self.assertEqual(slug("CON"),"shot_CON")

    def test_path_traversal(self):
        self.assertEqual(slug("../../outside"),"outside")
        with self.assertRaises(ValueError): Shot(key="../outside").validate()

    def test_project_settings(self):
        p=self.project(); p.fps=0
        with self.assertRaises(ValueError): p.validate()

    def test_hierarchical_names_and_order(self):
        from soulshot.model import next_shot_name, shot_sort_key
        shots=[Shot(name=n) for n in ('Shot_10_A','Shot_02_B','Shot_01_C','Shot_02_A','Shot_01_A','Shot_01_B')]
        self.assertEqual([s.name for s in sorted(shots,key=shot_sort_key)],
                         ['Shot_01_A','Shot_01_B','Shot_01_C','Shot_02_A','Shot_02_B','Shot_10_A'])
        self.assertEqual(next_shot_name([]),'Shot_01_A')
        self.assertEqual(next_shot_name(shots),'Shot_11_A')

    def test_duplicate_ids(self):
        p=self.project(); p.shots.append(replace(p.shots[0],name="Different",key="different"))
        with self.assertRaises(ValueError): p.validate()

if __name__ == '__main__':
    unittest.main()
