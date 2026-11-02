from unittest.mock import patch
from test_flat_graph import FlatGraphTests
from soulshot import houdini as h,migrations,characters
from soulshot.model import Character

class MigrationTests(FlatGraphTests):
    def test_new_projects_current_and_update_idempotent(self):
        root=self.create();self.assertEqual(h.load(root).pipeline_version,migrations.CURRENT)
        before=set(self.stage.children());migrations.update(root);migrations.update(root)
        self.assertEqual(before,set(self.stage.children()))
    def test_custom_settings_path_retained_and_reported(self):
        root=self.create();project=h.load(root);project.pipeline_version=0;h.save(root,project)
        node=h.tagged(root,'render_native:'+project.shots[0].id);node.parm('primpath').set('/Artist/Settings')
        before=set(self.stage.children());report=migrations.update(root)
        self.assertIn('customized',report);self.assertEqual(before,set(self.stage.children()))
        self.assertEqual(node.parm('primpath').value,'/Artist/Settings');self.assertEqual(h.load(root).pipeline_version,0)
    def test_no_version_metadata_is_accepted(self):
        import json
        root=self.create();data=json.loads(root.userData(h.DATA));del data['pipeline_version'];root.setUserData(h.DATA,json.dumps(data))
        self.assertEqual(h.load(root).pipeline_version,0)
        with patch.object(migrations,'validate_stage'),patch.object(migrations,'compatible',return_value=True):migrations.update(root)
        self.assertEqual(h.load(root).pipeline_version,migrations.CURRENT)
    def test_characters_above_base_centered_without_drift(self):
        root=self.create()
        for i in range(8):characters.upsert(root,Character('Character'+str(i),'$ASSETS/c.usd'))
        h.organize(root)
        frame=self.stage.findNetworkBox(root.name()+'__box_characters')
        base=[f for f in self.stage.networkBoxes() if '__box_base_' in f.name()]
        self.assertGreaterEqual(frame.position()[1],max(f.position()[1]+f.size()[1] for f in base)+3.99)
        self.assertAlmostEqual(frame.position()[0]+frame.size()[0]/2,root.position()[0]+.5)
        before={n:n.position() for n in self.stage.children()};h.organize(root)
        self.assertEqual(before,{n:n.position() for n in self.stage.children()})

    def test_update_adopts_acescg_only_for_unconfigured_old_defaults(self):
        root=self.create();p=h.load(root);p.pipeline_version=4;h.save(root,p)
        native=h.tagged(root,'render_native:'+p.shots[0].id)
        native.parm('dooutputcs').set(0);native.parm('outputcs').set('')
        before=set(self.stage.children())
        migrations.update(root)
        self.assertEqual(native.parm('dooutputcs').eval(),1)
        self.assertEqual(native.parm('outputcs').eval(),'ACEScg')
        self.assertEqual(h.load(root).pipeline_version,migrations.CURRENT)
        migrations.update(root);self.assertEqual(before,set(self.stage.children()))
    def test_update_preserves_custom_old_color_choices(self):
        root=self.create()
        for enabled,space in ((1,'Linear Rec.709 (sRGB)'),(0,'ACEScg')):
            p=h.load(root);p.pipeline_version=4;h.save(root,p)
            native=h.tagged(root,'render_native:'+p.shots[0].id)
            native.parm('dooutputcs').set(enabled);native.parm('outputcs').set(space)
            migrations.update(root)
            self.assertEqual(native.parm('dooutputcs').eval(),enabled)
            self.assertEqual(native.parm('outputcs').eval(),space)

def load_tests(loader,tests,pattern):return __import__('unittest').TestSuite(MigrationTests(n) for n in MigrationTests.__dict__ if n.startswith('test_'))
