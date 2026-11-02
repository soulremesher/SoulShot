"""Scoped cache safety, theme lifecycle and UI work-count regressions."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest,tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import test_adapters
from test_flat_graph import FlatGraphTests
from PySide6 import QtCore,QtWidgets
from soulshot import houdini as h,compositor,ui_style,resolutions

class Audit202Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    def setUp(self):
        self.fixture=FlatGraphTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.root=self.fixture.create()
    def tearDown(self):
        for widget in self.app.topLevelWidgets():widget.close();widget.deleteLater()
        self.app.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete);self.app.processEvents()

    def test_theme_filter_is_safe_before_constructor_state_exists(self):
        self.assertFalse(ui_style.ThemeBinding.eventFilter(SimpleNamespace(),None,QtCore.QEvent(QtCore.QEvent.Type.PaletteChange)))

    def test_theme_event_storm_coalesces_and_hidden_timers_stop(self):
        widget=QtWidgets.QWidget();binding=ui_style.install(widget)
        widget.show();self.app.processEvents();binding.timer.stop()
        with patch.object(ui_style,'_host_colors',wraps=ui_style._host_colors) as query:
            for _ in range(100):binding.eventFilter(widget,QtCore.QEvent(QtCore.QEvent.Type.PaletteChange))
            self.app.processEvents();self.assertEqual(query.call_count,1)
        widget.hide();self.assertFalse(binding.timer.isActive());self.assertFalse(binding.debounce.isActive())

    def test_paint_palette_reads_do_not_query_host_resources(self):
        widget=QtWidgets.QWidget();ui_style.install(widget)
        with patch.object(ui_style,'_host_colors',side_effect=AssertionError('paint queried host')):
            for _ in range(100):ui_style.colors(widget)

    def test_role_scope_sees_new_nodes_and_expires_missing_results(self):
        from soulshot.graph import optional
        @h.role_scoped
        def operation(root):
            with patch.object(h,'managed_nodes',wraps=h.managed_nodes) as scan:
                for _ in range(20):self.assertIsNone(optional(root,'optional_missing'))
                self.assertEqual(scan.call_count,1)
                node=h.tag(self.fixture.stage.createNode('null','NEW'),h._read(root),'optional_missing')
                self.assertIs(h.tagged(root,'optional_missing'),node)
        operation(self.root);self.assertFalse(h._role_scopes)
        @h.role_scoped
        def missing(root):self.assertIsNone(optional(root,'later'))
        missing(self.root)
        node=self.fixture.stage.createNode('null','RESTORED')
        node.setUserData(h.OWNER,h._read(self.root).id);node.setUserData(h.ROLE,'later')
        self.assertIs(h.tagged(self.root,'later'),node)

    def test_output_sync_uses_at_most_one_role_scan_per_operation(self):
        shot=h.load(self.root).shots[0]
        with patch.object(h,'managed_nodes',wraps=h.managed_nodes) as scan:
            for _ in range(10):h.update_output_parameters(self.root,shot)
            self.assertLessEqual(scan.call_count,10)

    def test_cop_named_controls_skip_full_inventory(self):
        shot=h.load(self.root).shots[0];node=h.tagged(self.root,'comp_input:'+shot.id)
        with patch.object(node,'parms',side_effect=AssertionError('unnecessary full COP inventory')):
            self.assertIs(compositor.optional_control(node,('still',)),node.parm('still'))

    def test_duration_edits_do_not_clone_entire_project(self):
        from soulshot.ui import ShotDialog
        dialog=ShotDialog(None,self.root,h.load(self.root).shots[0])
        with patch.object(h,'load',side_effect=AssertionError('duration cloned project')):
            for i in range(20):dialog.duration.setValue(100+i)

    def test_resolution_menu_cache_returns_independent_lists(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'FBres';path.write_text('\"1920 1080 1\" \"HD\"\n')
            with patch.object(h.hou,'findFile',return_value=str(path),create=True),patch.object(resolutions,'parse',wraps=resolutions.parse) as parse:
                first=resolutions.installed();first.clear();self.assertTrue(resolutions.installed())
                self.assertEqual(parse.call_count,1)
                path.write_text('\"1280 720 1\" \"HD 720\"\n')
                self.assertEqual(resolutions.installed()[0][1],1280);self.assertEqual(parse.call_count,2)

    def test_unchanged_asset_display_preserves_items_and_restores_fix_button(self):
        from soulshot.asset_ui import LinkedAssetsPage
        from soulshot.dependencies import Asset
        page=LinkedAssetsPage(SimpleNamespace())
        page.rows=[Asset('asset','C:/asset.usd','C:/asset.usd','Missing','source','parameter')]
        page.display();item=page.table.item(0);page.fix_button.setEnabled(False);page.display()
        self.assertIs(page.table.item(0),item);self.assertTrue(page.fix_button.isEnabled())

    def test_scoped_inventory_is_discarded_after_failure(self):
        @h.role_scoped
        def failed(root):h.tagged(root,'does_not_exist')
        with self.assertRaises(ValueError):failed(self.root)
        self.assertFalse(h._role_scopes)

    def test_closed_asset_page_cancels_worker_scan(self):
        from concurrent.futures import Future
        from soulshot import asset_ui
        page=asset_ui.LinkedAssetsPage(SimpleNamespace())
        with patch.object(asset_ui._workers,'submit',return_value=Future()) as submit:
            page.inspect(0,[]);cancelled=submit.call_args.args[2]
            self.assertFalse(cancelled());page.deleteLater()
            self.app.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete)
            self.assertTrue(cancelled())

    def test_unchanged_character_registry_keeps_row_identity(self):
        from soulshot.asset_ui import CharactersPage
        from soulshot.model import Character
        project=h.load(self.root);project.characters=[Character('Father','$ASSETS/Father.usd')];h.save(self.root,project)
        page=CharactersPage(SimpleNamespace(root=lambda:self.root));page.refresh();item=page.registry.topLevelItem(0)
        with patch.object(h,'load',side_effect=AssertionError('registry cloned all shots')):
            for _ in range(20):page.refresh()
        self.assertIs(item,page.registry.topLevelItem(0))

    def test_repeated_camera_import_does_not_rewrite_parameters(self):
        from unittest.mock import Mock
        from dataclasses import replace
        from test_flat_graph import Parm
        from soulshot import cameras
        shot=replace(h.load(self.root).shots[0],obj_camera='/obj/cam1')
        source=Mock();source.path.return_value=shot.obj_camera;source.name.return_value='cam1'
        original=h.node_of
        def create(parent,types,name):
            return parent.createNode(types[0],name) if types==('sceneimport::2.0',) else original(parent,types,name)
        with patch.object(cameras,'validate_source',return_value=source),patch.object(h,'node_of',side_effect=create):
            cameras.apply(self.root,shot)
            with patch.object(Parm,'set',side_effect=AssertionError('unchanged importer wrote parameter')):
                cameras.apply(self.root,shot)

    def test_cancelled_add_shot_dialogs_are_released(self):
        from soulshot.ui import Panel,ShotDialog
        panel=Panel()
        with patch.object(ShotDialog,'exec',return_value=QtWidgets.QDialog.DialogCode.Rejected):
            for _ in range(5):panel.add_shot()
        self.app.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete)
        self.assertEqual(panel.findChildren(ShotDialog),[])

if __name__=='__main__':unittest.main()

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(Audit202Tests)
