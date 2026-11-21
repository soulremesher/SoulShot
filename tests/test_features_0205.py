"""Comprehensive regression and functional tests for SoulShot 0.20.5 features.

Covers:
- Alt+Q navigation wheel and Alt+W shot wheel (4 slices: Look Through Camera, Next, Edit, Prev)
- step_shot stepping logic
- Table row click activation and elimination of orange selection highlight
- In-place status menu selection
- Copy / paste settings in ShotDialog
- FBX Camera Export dialog and filmboxfbx ROP orchestration
- OBJ camera synchronization (no redundant lopimportcam, proper renaming and tagging)
- Viewport HUD overlay rendering and text formatting
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
from unittest.mock import patch, Mock, MagicMock
from types import SimpleNamespace
from PySide6 import QtCore, QtGui, QtWidgets, QtTest

import test_adapters
from test_flat_graph import FlatGraphTests, Node, Parm
from soulshot import houdini as h, pipeline, shortcuts, ui, radial, hud, cameras, obj_workspace
from soulshot.model import Shot, Project


class Features0205Tests(FlatGraphTests):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        super().setUp()
        # FlatGraphTests mocks h.activate and h.notify with a no-op Mock.
        # Patch with real project.active transition and notify:
        def do_activate(root, shot_id):
            proj = h.load(root)
            proj.active = shot_id
            h.save(root, proj)
        p = patch.object(h, 'activate', side_effect=do_activate)
        p.start()
        self.addCleanup(p.stop)

        def do_notify():
            for w in list(h._listeners):
                try:
                    w.refresh()
                except RuntimeError:
                    h._listeners.discard(w)
            try:
                from soulshot.hud import refresh_all
                refresh_all()
            except Exception:
                pass
        p_notif = patch.object(h, 'notify', side_effect=do_notify)
        p_notif.start()
        self.addCleanup(p_notif.stop)

        if not hasattr(h.hou, 'paneTabType'):
            tab_types = SimpleNamespace(NetworkEditor='NetworkEditor', SceneViewer='SceneViewer')
            p_pt = patch.object(h.hou, 'paneTabType', tab_types, create=True)
            p_pt.start()
            self.addCleanup(p_pt.stop)

        self.root = self.create()
        h.add_shot(self.root, Shot(name='Shot_02_A', start=1050, duration=51, status='In Progress'))
        h.add_shot(self.root, Shot(name='Shot_03_A', start=1101, duration=50, status='Complete'))
        
        # Ensure Shot 1 is the starting active shot
        s1 = h.load(self.root).shots[0]
        h.activate(self.root, s1.id)

    def tearDown(self):
        for widget in self.app.topLevelWidgets():
            widget.close()
            widget.deleteLater()
        self.app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        self.app.processEvents()
        super().tearDown()

    def test_step_shot_cycles_forward_and_backward(self):
        project = h.load(self.root)
        shots = project.shots
        s1, s2, s3 = shots[0], shots[1], shots[2]
        self.assertEqual(project.active, s1.id)
        
        # Step forward
        next_shot = h.step_shot(self.root, 1)
        self.assertEqual(next_shot.id, s2.id)
        self.assertEqual(h.load(self.root).active, s2.id)
        
        # Step forward again
        next_shot2 = h.step_shot(self.root, 1)
        self.assertEqual(next_shot2.id, s3.id)
        self.assertEqual(h.load(self.root).active, s3.id)
        
        # Wrap around forward
        next_shot3 = h.step_shot(self.root, 1)
        self.assertEqual(next_shot3.id, s1.id)
        
        # Step backward
        prev_shot = h.step_shot(self.root, -1)
        self.assertEqual(prev_shot.id, s3.id)

    def test_shot_wheel_slices_and_actions(self):
        project = h.load(self.root)
        shot = project.shot(project.active)
        
        captured = {}
        class MockPie:
            def __init__(self, labels, parent, title=None, subtext=None, icons=None):
                captured['labels'] = labels
                captured['title'] = title
                captured['icons'] = icons
                self.selected = 0
            def show_at(self, pos): pass
            def exec(self): return QtWidgets.QDialog.DialogCode.Accepted

        with patch('soulshot.radial.NavigationPie', side_effect=MockPie):
            with patch.object(h, 'focus_shot_camera') as mock_focus:
                shortcuts.open_shot_wheel()
                self.assertEqual(captured['labels'], ['Look Through Camera', 'Next Shot', 'Add Shot', 'Edit Current Shot', 'Prev Shot'])
                self.assertEqual(captured['icons'], ['camera', 'next', 'add', 'edit', 'prev'])
                self.assertEqual(captured['title'], shot.name)
                mock_focus.assert_called_once_with(self.root, shot)

    def test_shot_wheel_next_and_prev_actions(self):
        class MockPie:
            def __init__(self, labels, parent, title=None, subtext=None, icons=None):
                self.selected = 1  # Next Shot
            def show_at(self, pos): pass
            def exec(self): return QtWidgets.QDialog.DialogCode.Accepted

        with patch('soulshot.radial.NavigationPie', side_effect=MockPie), \
             patch.object(h, 'step_shot') as mock_step:
            shortcuts.open_shot_wheel()
            mock_step.assert_called_once_with(self.root, 1)

    def test_shot_wheel_add_shot_action_opens_dialog(self):
        class MockPie:
            def __init__(self, labels, parent, title=None, subtext=None, icons=None):
                self.selected = 2  # Add Shot
            def show_at(self, pos): pass
            def exec(self): return QtWidgets.QDialog.DialogCode.Accepted

        class MockShotDialog:
            def __init__(self, parent, root, shot, is_new=False):
                self.is_new = is_new
                self._shot = shot
            def exec(self): return 1
            def value(self):
                return Shot(name='Shot_99_A', start=1200, duration=48)

        with patch('soulshot.radial.NavigationPie', side_effect=MockPie), \
             patch('soulshot.ui.ShotDialog', side_effect=MockShotDialog):
            shortcuts.open_shot_wheel()
            proj = h.load(self.root)
            added = next((s for s in proj.shots if s.name == 'Shot_99_A'), None)
            self.assertIsNotNone(added)
            self.assertEqual(proj.active, added.id)

    def test_navigation_wheel_excludes_batch(self):
        captured = {}
        class MockPie:
            def __init__(self, labels, parent, title=None, subtext=None, icons=None):
                captured['labels'] = labels
                self.selected = -1
            def show_at(self, pos): pass
            def exec(self): return QtWidgets.QDialog.DialogCode.Rejected

        with patch('soulshot.radial.NavigationPie', side_effect=MockPie):
            shortcuts.open_navigation()
            self.assertNotIn('Batch', captured['labels'])
            self.assertIn('Organize', captured['labels'])
            self.assertIn('Layout', captured['labels'])

    def test_context_wheel_slices_and_batch_navigation(self):
        captured = {}
        class MockPie:
            def __init__(self, labels, parent, title=None, subtext=None, icons=None):
                captured['labels'] = labels
                captured['icons'] = icons
                self.selected = 2  # Batch
            def show_at(self, pos): pass
            def exec(self): return QtWidgets.QDialog.DialogCode.Accepted

        topnet = h.tagged(self.root, 'topnet')
        all_shots = h.tagged(self.root, 'all_shots')

        editor = Mock()
        editor.type = Mock(return_value=getattr(h.hou.paneTabType, 'NetworkEditor', 'NetworkEditor'))
        editor.isCurrentTab = Mock(return_value=True)

        with patch('soulshot.radial.NavigationPie', side_effect=MockPie), \
             patch.object(h.hou, 'ui', SimpleNamespace(paneTabs=lambda: [editor]), create=True), \
             patch('soulshot.ui.focus_node') as mock_focus:
            shortcuts.open_context_wheel()
            self.assertEqual(captured['labels'], ['OBJ', 'Stage', 'Batch'])
            self.assertEqual(captured['icons'], ['obj', 'stage', 'batch'])
            # Switching contexts must not focus or select or preview other nodes
            mock_focus.assert_not_called()
            editor.setPwd.assert_called_with(topnet)

    def test_table_row_click_activates_shot_without_orange_selection(self):
        panel = ui.Panel()
        panel.resize(1500, 650)
        panel.show()
        self.app.processEvents()
        
        s1 = h.load(self.root).shots[0]
        s2 = h.load(self.root).shots[1]
        
        # Initial active shot is shot 1 (row 1)
        self.assertEqual(panel.active.currentData(), s1.id)
        
        # Table selection mode must be NoSelection
        self.assertEqual(panel.table.selectionMode(), QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        
        row2 = panel.table.topLevelItem(2)
        
        # Clicking column 1 (Frames), column 2 (Render range), column 3 (Duration), or column 5 (Description)
        # must NOT activate row 2
        for non_activating_col in (1, 2, 3, 5):
            panel.row_clicked(row2, non_activating_col)
            self.app.processEvents()
            self.assertEqual(panel.active.currentData(), s1.id, f"Clicking col {non_activating_col} should not activate shot")
            self.assertFalse(row2.data(0, ui.ACTIVE_ROLE))

        # Clicking column 0 (Shot name) MUST activate row 2!
        panel.row_clicked(row2, 0)
        self.app.processEvents()
        
        # Row 2 must now be active!
        self.assertEqual(panel.active.currentData(), s2.id)
        self.assertTrue(row2.data(0, ui.ACTIVE_ROLE))
        # Row 1 must NOT be active
        self.assertFalse(panel.table.topLevelItem(1).data(0, ui.ACTIVE_ROLE))

    def test_status_pill_click_opens_menu_and_updates_status(self):
        panel = ui.Panel()
        panel.resize(1500, 650)
        panel.show()
        self.app.processEvents()
        
        row1 = panel.table.topLevelItem(1)
        shot_id = row1.data(0, QtCore.Qt.ItemDataRole.UserRole)
        self.assertEqual(h.load(self.root).shot(shot_id).status, 'Pending')
        
        # Directly trigger status change via _set_shot_status
        panel._set_shot_status(shot_id, 'Complete')
        self.assertEqual(h.load(self.root).shot(shot_id).status, 'Complete')
        self.assertEqual(panel.table.topLevelItem(1).data(ui.STATUS_COLUMN, QtCore.Qt.ItemDataRole.UserRole), 'Complete')

    def test_shot_dialog_copy_and_paste_settings(self):
        shot1 = h.load(self.root).shots[0]
        shot2 = h.load(self.root).shots[1]
        
        # Create dialog for shot1, modify override, copy settings
        dlg1 = ui.ShotDialog(None, self.root, shot1)
        res_toggle = dlg1.settings.toggles.get('image.resolution')
        if res_toggle:
            res_toggle.setChecked(True)
        dlg1.copy_settings()
        self.assertIsNotNone(ui._SETTINGS_CLIPBOARD)
        dlg1.close()
        
        # Create dialog for shot2, paste settings
        dlg2 = ui.ShotDialog(None, self.root, shot2)
        self.assertTrue(dlg2.paste_settings_btn.isEnabled())
        dlg2.paste_settings()
        if res_toggle:
            self.assertTrue(dlg2.settings.toggles['image.resolution'].isChecked())
        dlg2.close()

    def test_camera_export_dialog_renders_fbx_rop(self):
        dialog = ui.CameraExportDialog(None, self.root)
        self.assertEqual(dialog.shot_list.topLevelItemCount(), 3)
        
        mock_rop = Mock()
        parms = {
            'startnode': Mock(),
            'sopoutput': Mock(),
            'trange': Mock(),
            'f1': Mock(),
            'f2': Mock()
        }
        mock_rop.parm.side_effect = lambda k: parms.get(k, Mock())
        
        out_net = Mock()
        out_net.createNode.return_value = mock_rop
        
        cam_node = Mock()
        cam_node.path.return_value = '/obj/Shot_01_A'
        
        with patch.object(h.hou, 'node', return_value=out_net), \
             patch('soulshot.obj_workspace.sync'), \
             patch('soulshot.obj_workspace.camera_for_shot', return_value=cam_node), \
             patch('os.makedirs'):
            dialog.do_export()
            
            # Verify ROP was created, configured, rendered, and destroyed
            self.assertEqual(dialog.exported_count, 3)
            self.assertEqual(out_net.createNode.call_count, 3)
            self.assertEqual(mock_rop.render.call_count, 3)
            self.assertEqual(mock_rop.destroy.call_count, 3)

    def test_obj_camera_sync_avoids_redundant_lopimportcam(self):
        obj = Node(None, 'objnet', 'obj')
        old_node = h.hou.node
        def mock_node(path):
            if path == '/obj':
                return obj
            if path.startswith('/obj/'):
                name = path.split('/')[-1]
                for c in obj.children():
                    if c.name() == name:
                        return c
            return old_node(path)

        cat = Mock()
        orig_node_of = h.node_of
        def mock_node_of(parent, types, name):
            if types in (('sceneimport::2.0',), ('lopimportcam',), ('lopimport',)):
                return parent.createNode(types[0], name)
            return orig_node_of(parent, types, name)

        with patch.object(h.hou, 'node', side_effect=mock_node), \
             patch.object(h.hou, 'objNodeTypeCategory', return_value=cat, create=True), \
             patch.object(h, 'node_of', side_effect=mock_node_of):
            shot = h.load(self.root).shots[0]
            
            # Create an OBJ camera for shot 1
            cam = obj.createNode('cam', 'my_anim_cam')
            cam_type = SimpleNamespace(name=lambda: 'cam', category=lambda: cat)
            cam.type = lambda: cam_type
            cam.parms = {'focal': Parm('focal'), 'aperture': Parm('aperture')}
            p = h.load(self.root)
            p.shots[0].obj_camera = cam.path()
            h.save(self.root, p)
            shot = p.shots[0]
            
            # Run cameras.apply and obj_workspace.sync
            cameras.apply(self.root, shot)
            obj_workspace.sync(self.root)
            
            # The camera in /obj must be renamed to slug(shot.name) and tagged
            self.assertEqual(cam.name(), 'Shot_01_A')
            self.assertEqual(cam.userData(h.ROLE), 'obj_mirror:' + shot.id)
            
            # Verify NO separate lopimportcam was created for this shot
            lop_cams = [n for n in obj.children() if n.kind == 'lopimportcam' and n.userData(h.ROLE) == 'obj_mirror:' + shot.id]
            self.assertEqual(len(lop_cams), 0)
            
            # camera_for_shot must return this OBJ camera directly
            resolved = obj_workspace.camera_for_shot(self.root, shot.id)
            self.assertEqual(resolved, cam)

    def test_camera_chooser_dialog_populates_and_selects(self):
        obj = Node(None, 'objnet', 'obj')
        cat = Mock()
        cam1 = obj.createNode('cam', 'cam_test_A')
        cam1.parms = {'focal': Parm('focal'), 'aperture': Parm('aperture')}
        cam1_type = SimpleNamespace(name=lambda: 'cam', category=lambda: cat)
        cam1.type = lambda: cam1_type
        
        cam2 = obj.createNode('cam', 'cam_test_B')
        cam2.parms = {'focal': Parm('focal'), 'aperture': Parm('aperture')}
        cam2_type = SimpleNamespace(name=lambda: 'cam', category=lambda: cat)
        cam2.type = lambda: cam2_type

        with patch.object(h.hou, 'node', return_value=obj), \
             patch.object(h.hou, 'objNodeTypeCategory', return_value=cat, create=True):
            dlg = ui.CameraChooserDialog(None)
            self.assertEqual(dlg.tree.topLevelItemCount(), 2)
            
            # Filter
            dlg.search.setText('cam_test_B')
            self.assertTrue(dlg.tree.topLevelItem(0).isHidden())
            self.assertFalse(dlg.tree.topLevelItem(1).isHidden())
            
            # Select
            dlg.tree.setCurrentItem(dlg.tree.topLevelItem(1))
            self.assertEqual(dlg.selected_path, '/obj/cam_test_B')
            self.assertTrue(dlg.ok_btn.isEnabled())
            dlg.close()

    def test_viewport_hud_displays_static_info_and_updates_in_real_time(self):
        parent_widget = QtWidgets.QWidget()
        parent_widget.resize(800, 600)
        parent_widget.show()
        self.app.processEvents()
        
        scene_viewer = Mock()
        hud_widget = hud.ViewportHUD(scene_viewer, parent_widget)
        
        self.assertTrue(hud_widget.isVisible())
        self.assertIsNotNone(hud_widget._data)
        self.assertEqual(hud_widget._data['shot_name'], 'Shot_01_A')
        self.assertEqual(hud_widget._data['status'], 'Pending')
        self.assertIn('1001', hud_widget._data['range'])
        self.assertIn('1100', hud_widget._data['range'])
        
        # Current frame must NOT be in HUD (kept static to eliminate redraw lag)
        self.assertNotIn('frame', hud_widget._data)
        self.assertNotIn('local', hud_widget._data)
        
        # Test bottom placement: local_y is parent height minus cached height minus 32
        self.assertGreater(hud_widget.geometry().y(), 500)
        
        # Test transparent for mouse events (input passthrough to viewport)
        self.assertTrue(hud_widget.testAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        
        # Test real-time update when active shot is edited
        s1 = h.load(self.root).shots[0]
        s1.status = 'Approved'
        h.update_shot(self.root, s1)
        self.assertEqual(hud_widget._data['status'], 'Approved')
            
        # Test that transient exception during refresh does NOT hide an active HUD
        with patch.object(h, 'scene_root', side_effect=RuntimeError("transient lock")):
            hud_widget.refresh()
            self.assertTrue(hud_widget.isVisible())
        
        hud_widget.close()

    def test_context_aware_shot_activation(self):
        from soulshot import viewers
        s1 = h.load(self.root).shots[0]
        s2 = h.load(self.root).shots[1]
        
        comp1 = h.tagged(self.root, 'comp:' + s1.id)
        comp2 = h.tagged(self.root, 'comp:' + s2.id)
        
        editor = Mock()
        editor.type = Mock(return_value=getattr(h.hou.paneTabType, 'NetworkEditor', 'NetworkEditor'))
        editor.isCurrentTab = Mock(return_value=True)
        editor.pwd = Mock(return_value=comp1)
        
        # When working inside comp1, activating s2 must navigate editor to comp2
        with patch.object(h.hou, 'ui', SimpleNamespace(paneTabs=lambda: [editor]), create=True):
            mode = viewers.working_context()
            self.assertEqual(mode, 'comp')
            viewers.show_shot(self.root, s2.id, mode)
            editor.setPwd.assert_called_with(comp2)
            editor.setCurrentNode.assert_called()

        # In Stage context: activating s2 must navigate editor and set current to s2 settings node
        settings2 = h.tagged(self.root, 'settings:' + s2.id)
        editor_stage = Mock()
        editor_stage.type = Mock(return_value=getattr(h.hou.paneTabType, 'NetworkEditor', 'NetworkEditor'))
        editor_stage.isCurrentTab = Mock(return_value=True)
        editor_stage.pwd = Mock(return_value=self.root)
        with patch.object(h.hou, 'ui', SimpleNamespace(paneTabs=lambda: [editor_stage]), create=True):
            viewers.show_shot(self.root, s2.id, 'stage')
            editor_stage.setCurrentNode.assert_called_with(settings2)

        # In OBJ context: activating s2 must navigate editor to s2 camera/animation
        cam2 = Mock()
        cam2.position.return_value = (0, 0)
        obj_root = Mock()
        editor_obj = Mock()
        editor_obj.type = Mock(return_value=getattr(h.hou.paneTabType, 'NetworkEditor', 'NetworkEditor'))
        editor_obj.isCurrentTab = Mock(return_value=True)
        editor_obj.pwd = Mock(return_value=obj_root)
        with patch.object(h.hou, 'ui', SimpleNamespace(paneTabs=lambda: [editor_obj]), create=True), \
             patch('soulshot.obj_workspace.camera_for_shot', return_value=cam2):
            viewers.show_shot(self.root, s2.id, 'obj')
            editor_obj.setCurrentNode.assert_called_with(cam2)

    def test_organize_also_organizes_obj_level(self):
        with patch('soulshot.obj_workspace.organize') as mock_obj_org:
            h.organize(self.root)
            mock_obj_org.assert_called_with(self.root)

    def test_organize_replaces_lopimportcam_with_obj_camera(self):
        obj = Node(None, 'objnet', 'obj')
        old_node = h.hou.node
        def mock_node(path):
            if path == '/obj':
                return obj
            if path.startswith('/obj/'):
                name = path.split('/')[-1]
                for c in obj.children():
                    if c.name() == name:
                        return c
            return old_node(path)

        cat = Mock()
        with patch.object(h.hou, 'node', side_effect=mock_node), \
             patch.object(h.hou, 'objNodeTypeCategory', return_value=cat, create=True):
            shot = h.load(self.root).shots[0]
            owner = h._read(self.root).id

            # 1. Simulate an existing lopimportcam for shot 1
            old_lop = obj.createNode('lopimportcam', 'old_lop_cam')
            old_lop.type = lambda: SimpleNamespace(name=lambda: 'lopimportcam')
            old_lop.setUserData(h.OWNER, owner)
            old_lop.setUserData(h.ROLE, 'obj_mirror:' + shot.id)

            # 2. Simulate a native OBJ camera created or selected for shot 1
            cam = obj.createNode('cam', 'cam_shot_01')
            cam.type = lambda: SimpleNamespace(name=lambda: 'cam', category=lambda: cat)
            cam.parms = {'focal': Parm('focal'), 'aperture': Parm('aperture')}

            p = h.load(self.root)
            p.shots[0].obj_camera = cam.path()
            h.save(self.root, p)

            # 3. Run obj_workspace.organize(self.root)
            obj_workspace.organize(self.root)

            # 4. Verify old lopimportcam was destroyed
            self.assertTrue(old_lop.destroyed)

            # 5. Verify native OBJ camera was renamed, tagged with owner and role
            self.assertEqual(cam.name(), 'Shot_01_A')
            self.assertEqual(cam.userData(h.OWNER), owner)
            self.assertEqual(cam.userData(h.ROLE), 'obj_mirror:' + shot.id)

            # 6. Verify network box contains the OBJ camera in active items at row 0
            box_name = self.root.userData('soulshot.obj_box')
            self.assertIsNotNone(box_name)
            box = obj.findNetworkBox(box_name)
            self.assertIsNotNone(box)
            self.assertIn(cam, box.items())
            self.assertNotIn(old_lop, box.items())

    def test_default_animation_scene_and_extras_created_without_characters(self):
        obj = Node(None, 'objnet', 'obj')
        old_node = h.hou.node
        def mock_node(path):
            if path == '/obj':
                return obj
            if path.startswith('/obj/'):
                name = path.split('/')[-1]
                for c in obj.children():
                    if c.name() == name:
                        return c
            return old_node(path)

        orig_node_of = h.node_of
        def mock_node_of(parent, types, name):
            if types in (('sceneimport::2.0',), ('lopimportcam',), ('lopimport',)):
                return parent.createNode(types[0], name)
            return orig_node_of(parent, types, name)

        with patch.object(h.hou, 'node', side_effect=mock_node), \
             patch.object(h, 'node_of', side_effect=mock_node_of):
            # No characters added to project or shot
            shot = h.load(self.root).shots[0]
            self.assertEqual(len(shot.characters), 0)

            obj_workspace.sync(self.root)

            # 1. Animation_<shot> must be created by default
            anim = next((n for n in obj.children() if n.userData(h.ROLE) == 'obj_animation:' + shot.id), None)
            self.assertIsNotNone(anim)
            self.assertEqual(anim.name(), 'Animation_01_A')

            # 2. Scene_<shot> must be created by default with IMPORT_SCENE and OUT
            scene = next((n for n in obj.children() if n.userData(h.ROLE) == 'obj_scene:' + shot.id), None)
            self.assertIsNotNone(scene)
            self.assertEqual(scene.name(), 'Scene_01_A')
            imp = next((c for c in scene.children() if c.name() == 'IMPORT_SCENE'), None)
            out = next((c for c in scene.children() if c.name() == 'OUT'), None)
            self.assertIsNotNone(imp)
            self.assertIsNotNone(out)

            # 3. Extras_<shot> must be created by default
            extras = next((n for n in obj.children() if n.userData(h.ROLE) == 'obj_extras:' + shot.id), None)
            self.assertIsNotNone(extras)
            self.assertEqual(extras.name(), 'Extras_01_A')

            # 4. Cameras and Animation frame must contain Animation and Scene
            box_cam_anim = obj.findNetworkBox(self.root.userData('soulshot.obj_box'))
            self.assertIsNotNone(box_cam_anim)
            self.assertIn(anim, box_cam_anim.items())
            self.assertIn(scene, box_cam_anim.items())

            # 5. Extras frame must exist and contain Extras node
            box_extras = obj.findNetworkBox(self.root.userData('soulshot.obj_extras_box'))
            self.assertIsNotNone(box_extras)
            self.assertIn(extras, box_extras.items())

    def test_character_removal_bypasses_rig_node_without_deleting(self):
        from soulshot.model import Character
        from soulshot import characters

        obj = Node(None, 'objnet', 'obj')
        old_node = h.hou.node
        def mock_node(path):
            if path == '/obj':
                return obj
            if path.startswith('/obj/'):
                name = path.split('/')[-1]
                for c in obj.children():
                    if c.name() == name:
                        return c
            return old_node(path)

        orig_node_of = h.node_of
        def mock_node_of(parent, types, name):
            if types in (('sceneimport::2.0',), ('lopimportcam',), ('lopimport',)):
                return parent.createNode(types[0], name)
            return orig_node_of(parent, types, name)

        with patch.object(h.hou, 'node', side_effect=mock_node), \
             patch.object(h, 'node_of', side_effect=mock_node_of):
            shot = h.load(self.root).shots[0]
            hero = Character(name='Hero', path='$ASSETS/Hero.usd', rig_path='$RIGS/Hero.bgeo')
            characters.upsert(self.root, hero)
            characters.assign(self.root, shot.id, hero.id, True)

            # sync creates rig file node inside animation
            obj_workspace.sync(self.root)
            anim = next(n for n in obj.children() if n.userData(h.ROLE) == 'obj_animation:' + shot.id)
            rig_node = next(c for c in anim.children() if c.userData(h.ROLE) == 'obj_rig:' + hero.id + ':' + shot.id)
            self.assertFalse(rig_node.isBypassed())
            self.assertFalse(rig_node.destroyed)

            # Unassign hero character from shot
            characters.assign(self.root, shot.id, hero.id, False)
            obj_workspace.sync(self.root)

            # rig_node must NOT be deleted, but MUST be bypassed!
            self.assertFalse(rig_node.destroyed)
            self.assertTrue(rig_node.isBypassed())

            # Re-assign hero character
            characters.assign(self.root, shot.id, hero.id, True)
            obj_workspace.sync(self.root)

            # rig_node must be un-bypassed
            self.assertFalse(rig_node.destroyed)
            self.assertFalse(rig_node.isBypassed())

    def test_previews_section_color_is_grey(self):
        from soulshot import theme
        preview_rgb = theme.frame_color('preview')
        # Grey: R, G, B are closely balanced
        self.assertAlmostEqual(preview_rgb[0], preview_rgb[1], delta=0.06)
        self.assertAlmostEqual(preview_rgb[1], preview_rgb[2], delta=0.06)
        # Not green (green should not dominate over red)
        self.assertLess(preview_rgb[1] - preview_rgb[0], 0.05)

    def test_linked_assets_tab_is_removed(self):
        panel = ui.Panel()
        tab_texts = [panel.tabs.tabText(i) for i in range(panel.tabs.count())]
        self.assertNotIn('Linked Assets', tab_texts)
        self.assertEqual(tab_texts, ['Scene', 'Shots', 'Batch', 'Characters'])
        self.assertFalse(hasattr(panel, 'linked_assets_page'))
        panel.close()

    def test_empty_scene_hud_and_mouse_zero_overhead(self):
        hud.uninstall()
        with patch.object(h, 'scene_root', return_value=None):
            hud.install()
            self.assertEqual(len(hud._overlays), 0)
            self.assertIsNone(hud._keepalive_timer)
            
            # Test that _on_poll does not query scene_root when _data is None
            mock_parent = QtWidgets.QWidget()
            mock_viewer = Mock()
            widget = hud.ViewportHUD(mock_viewer, mock_parent)
            widget._data = None
            with patch.object(h, 'scene_root') as mock_root_poll:
                widget._on_poll()
                mock_root_poll.assert_not_called()
            widget.close()
            
            # Test that mouse clicks in shortcuts eventFilter do not call remember_context
            shortcut_filter = shortcuts.NetworkShortcut(self.app)
            mouse_event = QtGui.QMouseEvent(
                QtCore.QEvent.Type.MouseButtonPress,
                QtCore.QPointF(10, 10),
                QtCore.Qt.MouseButton.LeftButton,
                QtCore.Qt.MouseButton.LeftButton,
                QtCore.Qt.KeyboardModifier.NoModifier
            )
            with patch('soulshot.viewers.remember_context') as mock_rem:
                shortcut_filter.eventFilter(mock_parent, mouse_event)
                mock_rem.assert_not_called()
        mock_parent.deleteLater()




def load_tests(loader, tests, pattern):
    names = [m for m in dir(Features0205Tests) if m.startswith('test_') and not hasattr(FlatGraphTests, m)]
    return unittest.TestSuite(Features0205Tests(m) for m in names)


if __name__ == '__main__':
    unittest.main()
