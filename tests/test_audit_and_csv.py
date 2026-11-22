"""Regression tests for SoulStory CSV import, UI unification/renames, and Phase 1-4 bug fixes."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import test_adapters
from test_flat_graph import FlatGraphTests
from PySide6 import QtCore, QtGui, QtWidgets, QtTest

from soulshot import (
    aovs,
    compositor,
    csv_import,
    houdini as h,
    hud,
    preview_files,
    render_pipeline as rp,
    settings_houdini as native,
    ui,
    ui_style,
    viewers,
)
from soulshot.model import Project, Shot
from soulshot.radial import NavigationPie, sector_at


SAMPLE_SOULSTORY_CSV = (
    "\ufeffScene,Scene Title,Shot #,Continuous,Shot Size,Shot Type,Lens,Movement,Description\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,1,No,WS,Establishing,35mm,Static,Salt slowly falling from the sky. Cloudy overcast day. Cold and unsaturated look.\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,2A,No,MCU,Ground Level,24mm,Static,\"Salt falling on the ground, piling up. The little girl\u2019s foot stomps on the ground.\"\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,2B,Yes,,,,,\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,3,No,MS,Eye-Level,50mm,Track / Truck,The toy pig bounces up and down as the girl hops around with it in her arms.\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,4,No,WS,Master,24mm,Static,\"The girl stops in front of the door, ending her hopping abruptly. Has a large smile on her face. The dead rose is seen in the FG.\"\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,5,No,MS,High Angle,50mm,Static,\"Tilts her head, looking at the door, in a cute and playful way.\"\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,6,No,MCU,POV,,Track / Truck,Grabs the handle and tries opening the door. Nothing.\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,7A,No,MS,Low Angle,,Static,She lets go of the pig at her feet and goes in for the door handle.\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,7B,Yes,MS,Low Angle,,Static,Tries even harder. Nothing\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,8A,No,MS,High Angle,,Static,\"Steps back, giving up. The smile slowly fades. A bright light starts shining onto her face. She looks down. Its the pig.\"\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,8B,Yes,,,,,\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,9,No,MCU,POV,,Tilt,\"Picks up the pig and holds it up at eye level, looking at it.\"\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,10A,No,Medium Shot,Reaction,,Static,She is amazed by it.\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,10B,Yes,Medium Shot,Reaction,,Static,As she looks at it a sudden wind blows making her turn her head to the right\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,11,No,CU,Eye-Level,,Static,A growing smile appears on her face slowly.\r\n"
    "SC 01,EXT. MAGAZIN - PREZENT - DAY,12,No,Medium Shot,\"Two-Shot, Master\",,Static,The girl looking at her dad holding a huge salt sack on his shoulder.\r\n"
)

SAMPLE_TIMING_CSV = (
    "Shot Code,Scene,Shot #,Merged Parts,Duration (s),Frames,FPS,Start Frame,End Frame,Timeline Start Frame,Timeline End Frame,Size / Lens,Shot Types,Movement,Description\r\n"
    "SC01_SH001,SC 01,1,1,3.250,78,24,1001,1078,0,78,WS \u00b7 35mm,Establishing,Static,Salt slowly falling from the sky. Cloudy overcast day. Cold and unsaturated look.\r\n"
    "SC01_SH002,SC 01,2,2A + 2B,5.750,138,24,1001,1138,78,216,MCU \u00b7 24mm,Ground Level,Static,\"2A: Salt falling on the ground, piling up. The little girl\u2019s foot stomps on the ground.\"\r\n"
    "SC01_SH003,SC 01,3,3,3.000,72,24,1001,1072,216,288,MS \u00b7 50mm,Eye-Level,Track / Truck,The toy pig bounces up and down as the girl hops around with it in her arms.\r\n"
    "SC01_SH004,SC 01,4,4,3.000,72,24,1001,1072,288,360,WS \u00b7 24mm,Master,Static,\"The girl stops in front of the door, ending her hopping abruptly. Has a large smile on her face. The dead rose is seen in the FG.\"\r\n"
    "SC01_SH005,SC 01,5,5,3.000,72,24,1001,1072,360,432,MS \u00b7 50mm,High Angle,Static,\"Tilts her head, looking at the door, in a cute and playful way.\"\r\n"
    "SC01_SH006,SC 01,6,6,3.000,72,24,1001,1072,432,504,MCU,POV,Track / Truck,Grabs the handle and tries opening the door. Nothing.\r\n"
    "SC01_SH007,SC 01,7,7A + 7B,6.000,144,24,1001,1144,504,648,MS,Low Angle,Static,7A: She lets go of the pig at her feet and goes in for the door handle. | 7B: Tries even harder. Nothing\r\n"
    "SC01_SH008,SC 01,8,8A + 8B,6.000,144,24,1001,1144,648,792,MS,High Angle,Static,\"8A: Steps back, giving up. The smile slowly fades. A bright light starts shining onto her face. She looks down. Its the pig.\"\r\n"
    "SC01_SH009,SC 01,9,9,3.000,72,24,1001,1072,792,864,MCU,POV,Tilt,\"Picks up the pig and holds it up at eye level, looking at it.\"\r\n"
    "SC01_SH010,SC 01,10,10A + 10B,6.000,144,24,1001,1144,864,1008,Medium Shot,Reaction,Static,10A: She is amazed by it. | 10B: As she looks at it a sudden wind blows making her turn her head to the right\r\n"
    "SC01_SH011,SC 01,11,11,3.000,72,24,1001,1072,1008,1080,CU,Eye-Level,Static,A growing smile appears on her face slowly.\r\n"
    "SC01_SH012,SC 01,12,12,3.000,72,24,1001,1072,1080,1152,Medium Shot,\"Two-Shot, Master\",Static,The girl looking at her dad holding a huge salt sack on his shoulder."
)


class SoulStoryCSVTests(FlatGraphTests):
    def test_parses_sample_soulstory_csv_grouping_and_descriptions(self):
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
            path = Path(tmp) / 'NEVER_ENDING_STORY_SC01_ShotList.csv'
            path.write_text(SAMPLE_SOULSTORY_CSV, encoding='utf-8')
            parsed = csv_import.parse_csv(path)
        self.assertEqual(parsed.scene, 'SC 01')
        self.assertEqual(parsed.scene_title, 'EXT. MAGAZIN - PREZENT - DAY')
        self.assertEqual(parsed.row_count, 16)
        self.assertEqual(parsed.warnings, [])
        self.assertEqual([s.name for s in parsed.shots], [f'Shot_{i:02d}_A' for i in range(1, 13)])

        by_name = {s.name: s for s in parsed.shots}
        # 2A + empty 2B -> single description with no trailing newline
        self.assertEqual(by_name['Shot_02_A'].source_shots, ('2A', '2B'))
        self.assertEqual(by_name['Shot_02_A'].description,
                         'Salt falling on the ground, piling up. The little girl\u2019s foot stomps on the ground.')
        # 7A + 7B -> joined with a single line break
        self.assertEqual(by_name['Shot_07_A'].source_shots, ('7A', '7B'))
        self.assertEqual(by_name['Shot_07_A'].description,
                         'She lets go of the pig at her feet and goes in for the door handle.\nTries even harder. Nothing')
        # 8A + empty 8B -> no trailing newline
        self.assertEqual(by_name['Shot_08_A'].continuous_count, 2)
        self.assertFalse(by_name['Shot_08_A'].description.endswith('\n'))
        # 10A + 10B -> joined with a single line break
        self.assertEqual(by_name['Shot_10_A'].description,
                         'She is amazed by it.\nAs she looks at it a sudden wind blows making her turn her head to the right')

    def test_csv_edge_cases_and_validation(self):
        # Standalone 2B, 3-part continuous, cp1252, semicolon delimiter, warnings
        text = "Scene;Shot #;Continuous;Description\nSC 01;2A;No;First\nSC 01;2B;Yes;Second\nSC 01;2C;Yes;Third\nSC 01;3B;No;Standalone B\n"
        parsed = csv_import.parse_csv_text(text)
        self.assertEqual([s.name for s in parsed.shots], ['Shot_02_A', 'Shot_03_B'])
        self.assertEqual(parsed.shots[0].description, 'First\nSecond\nThird')
        self.assertEqual(parsed.shots[1].description, 'Standalone B')

        multi_scene = csv_import.parse_csv_text("Scene,Shot #,Continuous,Description\nSC 01,1,No,One\nSC 02,2,No,Two\n")
        self.assertTrue(any('multiple scenes' in w for w in multi_scene.warnings))

        first_cont = csv_import.parse_csv_text("Shot #,Continuous,Description\n1A,Yes,Start\n")
        self.assertEqual(first_cont.shots[0].name, 'Shot_01_A')
        self.assertEqual(len(first_cont.warnings), 1)

        with self.assertRaisesRegex(ValueError, 'Duplicate non-continuous'):
            csv_import.parse_csv_text("Shot #,Continuous,Description\n2A,No,One\n2,No,Dup\n")

        with self.assertRaisesRegex(ValueError, 'Shot #'):
            csv_import.parse_csv_text("Scene,Description\nSC 01,No shot col\n")

        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
            cp_path = Path(tmp) / 'win1252.csv'
            cp_path.write_bytes('Shot #,Description\r\n1,"Caf\xe9 \u2019 test"\r\n'.encode('cp1252'))
            cp_parsed = csv_import.parse_csv(cp_path)
            self.assertEqual(cp_parsed.shots[0].name, 'Shot_01_A')
            self.assertIn('Caf', cp_parsed.shots[0].description)

        for bad_frames in ('0', '-10', 'abc', '12.5'):
            with self.assertRaisesRegex(ValueError, 'Frames'):
                csv_import.parse_csv_text(f"Shot #,Frames,Description\n1,{bad_frames},Bad\n")

    def test_parses_premerged_timing_csv_with_frames_and_merged_parts(self):
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
            path = Path(tmp) / 'NEVER ENDING STORY_SC01_Timing_24fps.csv'
            path.write_text(SAMPLE_TIMING_CSV, encoding='utf-8')
            parsed = csv_import.parse_csv(path)
        self.assertEqual(parsed.scene, 'SC 01')
        self.assertEqual(parsed.row_count, 12)
        self.assertEqual(parsed.warnings, [])
        self.assertEqual([s.name for s in parsed.shots], [f'Shot_{i:02d}_A' for i in range(1, 13)])
        self.assertEqual(
            [s.duration for s in parsed.shots],
            [78, 138, 72, 72, 72, 72, 144, 144, 72, 144, 72, 72],
        )

        by_name = {s.name: s for s in parsed.shots}
        self.assertEqual(by_name['Shot_01_A'].source_shots, ('1',))
        self.assertEqual(by_name['Shot_01_A'].continuous_count, 1)
        self.assertEqual(by_name['Shot_02_A'].source_shots, ('2A', '2B'))
        self.assertEqual(by_name['Shot_02_A'].continuous_count, 2)
        self.assertEqual(
            by_name['Shot_02_A'].description,
            '2A: Salt falling on the ground, piling up. The little girl\u2019s foot stomps on the ground.',
        )
        self.assertEqual(by_name['Shot_07_A'].source_shots, ('7A', '7B'))
        self.assertEqual(
            by_name['Shot_07_A'].description,
            '7A: She lets go of the pig at her feet and goes in for the door handle. | 7B: Tries even harder. Nothing',
        )

    def test_import_timing_csv_sets_and_updates_frame_durations(self):
        root = self.create()
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
            path = Path(tmp) / 'sc01_timing.csv'
            path.write_text(SAMPLE_TIMING_CSV, encoding='utf-8')
            added, updated = csv_import.import_csv(root, path)

        project = h.load(root)
        self.assertEqual(len(project.shots), 12)
        self.assertEqual(len(added), 11)
        self.assertEqual(len(updated), 1)
        shot1 = project.shots[0]
        self.assertEqual(shot1.duration, 78)
        self.assertIn('Salt slowly falling', shot1.description)
        self.assertEqual(
            tuple(int(v) for v in h.tagged(root, 'render:' + shot1.id).parmTuple('f').eval()),
            (1001, 1078, 1),
        )
        shot2 = next(s for s in project.shots if s.name == 'Shot_02_A')
        self.assertEqual(shot2.duration, 138)
        self.assertTrue(shot2.description.startswith('2A:'))
        shot7 = next(s for s in project.shots if s.name == 'Shot_07_A')
        self.assertEqual(shot7.duration, 144)
        self.assertIn('7B: Tries even harder', shot7.description)

        # Updating with update_existing_durations=False preserves existing duration
        edited_csv = "Shot #,Frames,Description\n1,90,Updated desc only\n"
        parsed_edited = csv_import.parse_csv_text(edited_csv)
        added2, updated2 = csv_import.apply_import_plan(
            root,
            parsed_edited,
            update_existing_descriptions=True,
            update_existing_durations=False,
        )
        self.assertEqual(added2, [])
        self.assertEqual(updated2, [shot1.id])
        reloaded = h.load(root).shot(shot1.id)
        self.assertEqual(reloaded.duration, 78)
        self.assertEqual(reloaded.description, 'Updated desc only')

    def test_import_csv_populates_scene_with_defaults_and_rolls_back_on_error(self):
        root = self.create()
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
            path = Path(tmp) / 'sc01.csv'
            path.write_text(SAMPLE_SOULSTORY_CSV, encoding='utf-8')
            added, updated = csv_import.import_csv(root, path)

        project = h.load(root)
        self.assertEqual(len(project.shots), 12)
        self.assertEqual(len(added), 11)  # Shot_01_A existed; Shot_02_A..Shot_12_A created
        self.assertEqual(len(updated), 1)
        shot1 = project.shots[0]
        self.assertIn('Salt slowly falling', shot1.description)
        shot7 = next(s for s in project.shots if s.name == 'Shot_07_A')
        self.assertEqual(shot7.duration, 100)
        self.assertEqual(shot7.start, project.start)
        self.assertEqual(shot7.status, 'Pending')
        self.assertEqual(shot7.description,
                         'She lets go of the pig at her feet and goes in for the door handle.\nTries even harder. Nothing')
        self.assertTrue(shot7.render_enabled)
        self.assertFalse(shot7.comp_enabled)
        self.assertTrue(shot7.preview_enabled)

        # Verify atomic rollback if add_shots fails halfway
        before_data = root.userData(h.DATA)
        before_children = set(self.stage.children())
        with patch.object(h, 'build_outputs', side_effect=RuntimeError('boom')):
            with self.assertRaisesRegex(RuntimeError, 'boom'):
                h.add_shots(root, [Shot(name='Shot_13_A'), Shot(name='Shot_14_A')])
        self.assertEqual(root.userData(h.DATA), before_data)
        self.assertEqual(set(self.stage.children()), before_children)


class AuditAndUIQtRegressionTests(FlatGraphTests):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        for widget in self.app.topLevelWidgets():
            widget.close()
            widget.deleteLater()
        self.app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        self.app.processEvents()
        super().tearDown()

    def test_notes_renamed_to_description_and_csv_import_dialog(self):
        root = self.create()
        panel = ui.Panel()
        self.assertEqual(ui.DESCRIPTION_COLUMN, ui.NOTES_COLUMN)
        self.assertEqual(panel.table.headerItem().text(ui.DESCRIPTION_COLUMN), 'Description')
        # Icon check still maps 'Description' to document-lines glyph
        img = QtGui.QImage(16, 16, QtGui.QImage.Format.Format_ARGB32)
        img.fill(QtCore.Qt.GlobalColor.transparent)
        p = QtGui.QPainter(img)
        ui_style.section_glyph(p, QtCore.QRectF(0, 0, 14, 14), 'Description', QtGui.QColor('white'))
        p.end()
        self.assertTrue(any(img.pixelColor(x, y).alpha() > 0 for x in range(16) for y in range(16)))

        parsed = csv_import.parse_csv_text(SAMPLE_SOULSTORY_CSV)
        dlg = ui.CSVImportDialog(panel, root, parsed)
        self.assertEqual(dlg.table.topLevelItemCount(), 12)
        self.assertEqual(dlg.table.topLevelItem(0).text(2), '100 (default)')
        self.assertEqual(dlg.table.topLevelItem(0).text(3), 'Update description')
        self.assertEqual(dlg.table.topLevelItem(1).text(3), 'Create (100f, Pending)')
        self.assertEqual(dlg.import_btn.text(), 'Import & Update')
        dlg.update_descriptions.setChecked(False)
        self.assertEqual(dlg.table.topLevelItem(0).text(3), 'Skip (exists)')
        self.assertEqual(dlg.import_btn.text(), 'Import Shots')
        dlg.update_descriptions.setChecked(True)
        added, updated = dlg.apply()
        self.assertEqual(len(added), 11)
        self.assertEqual(len(updated), 1)
        self.assertEqual(len(h.load(root).shots), 12)

        panel.refresh()
        row1 = panel.table.topLevelItem(1)
        with patch('soulshot.ui.DescriptionDialog.exec', return_value=QtWidgets.QDialog.DialogCode.Accepted), \
             patch('soulshot.ui.DescriptionDialog.text', return_value='Updated line 1\nLine 2'):
            panel.edit_cell(row1, ui.DESCRIPTION_COLUMN)
        self.assertEqual(h.load(root).shots[0].description, 'Updated line 1\nLine 2')

    def test_timing_csv_import_dialog(self):
        root = self.create()
        panel = ui.Panel()
        parsed_timing = csv_import.parse_csv_text(SAMPLE_TIMING_CSV)
        dlg_timing = ui.CSVImportDialog(panel, root, parsed_timing)
        self.assertEqual(dlg_timing.table.topLevelItemCount(), 12)
        self.assertEqual(dlg_timing.table.topLevelItem(0).text(2), '100 \u2192 78')
        self.assertEqual(dlg_timing.table.topLevelItem(0).text(3), 'Update (100f \u2192 78f, desc)')
        self.assertIn('Current:', dlg_timing.table.topLevelItem(0).toolTip(4))
        self.assertIn('New:', dlg_timing.table.topLevelItem(0).toolTip(4))
        self.assertEqual(dlg_timing.table.topLevelItem(1).text(2), '138')
        self.assertEqual(dlg_timing.table.topLevelItem(1).text(3), 'Create (138f, Pending)')
        self.assertEqual(dlg_timing.import_btn.text(), 'Import & Update')

        dlg_timing.update_durations.setChecked(False)
        self.assertEqual(dlg_timing.table.topLevelItem(0).text(2), '78')
        self.assertEqual(dlg_timing.table.topLevelItem(0).text(3), 'Update description')
        dlg_timing.update_durations.setChecked(True)
        dlg_timing.update_descriptions.setChecked(False)
        self.assertEqual(dlg_timing.table.topLevelItem(0).text(3), 'Update duration (100f \u2192 78f)')
        dlg_timing.update_descriptions.setChecked(True)

        added_t, updated_t = dlg_timing.apply()
        self.assertEqual(len(added_t), 11)
        self.assertEqual(len(updated_t), 1)
        self.assertEqual(h.load(root).shots[0].duration, 78)
        self.assertEqual(h.load(root).shots[1].duration, 138)

        # Re-importing update-only CSV shows 'Update Shots' button text
        reimport_parsed = csv_import.parse_csv_text("Shot #,Frames,Description\n1,90,Retimed\n")
        dlg_reimport = ui.CSVImportDialog(panel, root, reimport_parsed)
        self.assertEqual(dlg_reimport.table.topLevelItem(0).text(2), '78 \u2192 90')
        self.assertEqual(dlg_reimport.import_btn.text(), 'Update Shots')

    def test_shot_dialog_paste_and_copy_render_fixes(self):
        root = self.create()
        h.add_shot(root, Shot(name='Shot_02_A', overrides={'karma.samples': 256, 'aovs.hitN': True}))
        project = h.load(root)
        s1, s2 = project.shots[0], project.shots[1]

        dlg2 = ui.ShotDialog(None, root, s2)
        dlg2.copy_settings()
        dlg1 = ui.ShotDialog(None, root, s1)
        dlg1.paste_settings()
        self.assertTrue(dlg1.settings.toggles['karma.samples'].isChecked())
        self.assertEqual(dlg1.settings.controls['karma.samples'].value(), 256)
        self.assertTrue(dlg1.settings.toggles['aovs.hitN'].isChecked())
        self.assertTrue(dlg1.settings.controls['aovs.hitN'].isChecked())

        # copy_render must not mutate live scene on Cancel
        before_data = root.userData(h.DATA)
        dlg_cancel = ui.ShotDialog(None, root, s1)
        with patch.object(QtWidgets.QInputDialog, 'getItem', return_value=(s2.name, True)):
            dlg_cancel.copy_render()
        self.assertEqual(dlg_cancel.settings.controls['karma.samples'].value(), 256)
        dlg_cancel.reject()
        self.assertEqual(root.userData(h.DATA), before_data)

    def test_backend_stability_and_ui_widget_regressions(self):
        # 1. aovs.apply failure does not poison _project_cache
        root = self.create()
        project = h.load(root)
        shot = project.shots[0]
        project.global_aovs = {'albedo': False}
        h.save(root, project)
        with patch.object(aovs, 'sync_shot', side_effect=RuntimeError('sync failed')):
            with self.assertRaisesRegex(RuntimeError, 'sync failed'):
                aovs.apply(root, shot.id, {'albedo': True}, False, False)
        self.assertFalse(h._read(root).global_aovs['albedo'])

        # 2. crypto_picture negative frames & ${F4} + layer_text empty path safety
        self.assertEqual(rp.crypto_picture('shot.-001.exr'), 'shot_crypto.-001.exr')
        self.assertEqual(rp.crypto_picture('shot.${F4}.exr'), 'shot_crypto.${F4}.exr')
        usda = rp.layer_text([('', '', ['foo = 1']), ('/Render/Products/Beauty', 'RenderProduct', ['token x = "1"'])])
        self.assertIn('Beauty', usda)

        # 3. compositor.link relinks from _LEGACY source
        comp_in = h.tagged(root, 'comp_input:' + shot.id)
        native_node = h.tagged(root, 'render_native:' + shot.id)
        old_native = self.stage.createNode('karmarenderproperties', 'OLD_LEGACY')
        old_native.setUserData(h.OWNER, project.id)
        old_native.setUserData('soulshot.legacy_role', 'render_native:' + shot.id)
        comp_in.parm('filename').set(old_native.parm('picture'))
        self.assertTrue(compositor.link(comp_in, native_node.parm('picture'), fresh=False))
        self.assertIs(comp_in.parm('filename').getReferencedParm(), native_node.parm('picture'))

        # 4. settings_houdini.transaction preserves $HIP string parms & adopt clamps legal 0s
        native_node.parm('picture').set('$HIP/renders/custom.$F4.exr')
        with self.assertRaisesRegex(RuntimeError, 'abort'):
            with native.transaction(root, [shot.id]):
                native_node.parm('pathtracedsamples').set(999)
                raise RuntimeError('abort')
        self.assertEqual(native_node.parm('pathtracedsamples').eval(), 64)
        self.assertEqual(native_node.parm('picture').rawValue(), '$HIP/renders/custom.$F4.exr')

        p_zero = h.load(root)
        p_zero.settings_version = 0
        h.save(root, p_zero)
        native_node.parm('oracle_minsamples').set(0)
        native_node.parm('oracle_variance').set(0)
        adopted = native.adopt(root)
        self.assertGreaterEqual(adopted.karma['min_samples'], 1)
        self.assertGreater(adopted.karma['variance_threshold'], 0)

        # 5. NavigationPie 0-slice, 1-slice, and Key_Left from -1
        self.assertEqual(sector_at(100, 0, 0), -1)
        empty = NavigationPie([], None)
        self.assertEqual(empty._paths, [])
        one = NavigationPie(['Add Shot'], None, title='Demo')
        QtTest.QTest.keyClick(one, QtCore.Qt.Key.Key_Left)
        self.assertEqual(one.hovered, 0)
        multi = NavigationPie(['A', 'B', 'C'], None)
        QtTest.QTest.keyClick(multi, QtCore.Qt.Key.Key_Left)
        self.assertEqual(multi.hovered, 2)

        # 6. ViewportHUD theme integration and bold sizing
        parent_w = QtWidgets.QWidget()
        parent_w.resize(800, 600)
        hud_w = hud.ViewportHUD(Mock(), parent_w)
        self.assertIsNotNone(hud_w._data)
        img = QtGui.QImage(hud_w.size(), QtGui.QImage.Format.Format_ARGB32)
        img.fill(QtCore.Qt.GlobalColor.transparent)
        hud_w.render(img)
        hud_w.close()

        # 7. viewers deleted _last_pane recovery
        dead = Mock()
        dead.type.side_effect = RuntimeError('ObjectWasDeleted')
        dead.__eq__ = Mock(side_effect=RuntimeError('ObjectWasDeleted'))
        viewers._last_pane = dead
        with patch.object(h.hou, 'ui', create=True) as mock_ui:
            mock_ui.paneTabs.return_value = []
            mock_ui.paneTabUnderCursor.return_value = None
            self.assertEqual(viewers.working_context(), 'stage')
            self.assertIsNone(viewers._last_pane)

        # 8. preview_files mark does not downgrade 'complete'
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
            m = Path(tmp) / 'manifest.json'
            preview_files.write_json(m, {'status': 'complete', 'output': 'x.mp4'})
            preview_files.mark(m, 'incomplete')
            self.assertEqual(preview_files.load(m)['status'], 'complete')

    def test_camera_anim_organize_includes_camera_and_aligns_vertically(self):
        root = self.create()
        h.add_shot(root, Shot(name='Shot_02_A'))
        h.organize(root)
        box_cam = self.stage.findNetworkBox(root.name() + '__box_camera_anim')
        box_lay = self.stage.findNetworkBox(root.name() + '__box_layout')
        box_top = box_cam.position()[1] + box_cam.size()[1]
        box_bottom = box_cam.position()[1]
        layout_bottom = box_lay.position()[1]
        self.assertLess(box_top, layout_bottom)
        box_items = set(box_cam.items())
        for shot in h.load(root).shots:
            chain_roles = (
                'input:camera_anim:',
                'autofocus_target:',
                'camera_anim:',
                'autofocus:',
                'animation_cache:',
                'terminal:camera_anim:',
            )
            nodes = [h.tagged(root, r + shot.id) for r in chain_roles]
            for node in nodes:
                self.assertIn(node, box_items)
                self.assertGreaterEqual(node.position()[1], box_bottom)
                self.assertLessEqual(node.position()[1] + node.size()[1], box_top)
            xs = {round(node.position()[0], 4) for node in nodes}
            self.assertEqual(len(xs), 1)
            ys = [node.position()[1] for node in nodes]
            self.assertEqual(ys, sorted(ys, reverse=True))

    def test_show_shot_pans_zoomed_network_editor(self):
        from test_flat_graph import Vec
        root = self.create()
        h.add_shot(root, Shot(name='Shot_02_A'))
        s1, s2 = h.load(root).shots[:2]
        n1 = h.tagged(root, 'settings:' + s1.id)
        n2 = h.tagged(root, 'settings:' + s2.id)

        obj_pane = Mock()
        obj_pane.type.return_value = 'net'
        obj_pane.isCurrentTab.return_value = True
        obj_pane.pwd.return_value = Mock()

        stage_pane = Mock()
        stage_pane.type.return_value = 'net'
        stage_pane.isCurrentTab.return_value = True
        stage_pane.pwd.return_value = self.stage
        stage_pane.visibleBounds.return_value.center.return_value = Vec(n1.position())

        fake_ui = Mock()
        fake_ui.paneTabs.return_value = [obj_pane, stage_pane]
        fake_ui.paneTabUnderCursor.return_value = None
        with patch.object(h.hou, 'ui', fake_ui, create=True), \
             patch.object(h.hou, 'paneTabType', type('P', (), {'NetworkEditor': 'net', 'SceneViewer': 'view'})(), create=True):
            viewers.show_shot(root, s2.id, 'stage')

        obj_pane.setCurrentNode.assert_not_called()
        stage_pane.setCurrentNode.assert_called_once_with(n2)
        self.assertEqual(stage_pane.setVisibleBounds.call_args.kwargs['max_scale'], 100.0)
        self.assertFalse(stage_pane.setVisibleBounds.call_args.kwargs['set_center_when_scale_rejected'])
        expected_delta = tuple(Vec(n2.position()) - Vec(n1.position()))
        stage_pane.translate.assert_called_once_with(expected_delta)

    def test_disabled_batch_shot_does_not_bifurcate_or_overlap(self):
        root = self.create()
        h.add_shot(root, Shot(name='Shot_02_A'))
        h.add_shot(root, Shot(name='Shot_03_A'))
        s1, s2, s3 = h.load(root).shots[:3]
        h.set_queue_flags(root, [s2.id], 'render_enabled', False)
        tops = h.tagged(root, 'topnet')
        s1_done = h.tagged(root, 'batch_continue:' + s1.id)
        s2_render = h.tagged(root, 'batch_render:' + s2.id)
        s2_done = h.tagged(root, 'batch_continue:' + s2.id)
        s3_render = h.tagged(root, 'batch_render:' + s3.id)

        downstream_of_s1 = [n for n in tops.children() if s1_done in n.inputs()]
        self.assertEqual(downstream_of_s1, [s3_render])
        self.assertFalse(any(s2_render.inputs()))
        self.assertFalse(any(s2_done.inputs()))
        self.assertEqual(s3_render.position()[0], 4)
        self.assertEqual(s2_render.position()[0], -2)
        self.assertEqual(s2_done.position()[0], -2)

    def test_scene_rename_updates_cop_comp_rop_preview_and_containers(self):
        from soulshot import settings_houdini as sh
        from soulshot.ui import SceneDialog
        root = self.create()
        shot = h.load(root).shots[0]
        old_project = h.load(root)
        # Simulate an unlinked legacy COP File literal and a legacy WRITE_COMP without render_fields
        comp_in = h.tagged(root, 'comp_input:' + shot.id)
        comp_out = h.tagged(root, 'comp_output:' + shot.id)
        comp_in.parm('filename').set(old_project.output(shot))
        comp_out.destroyUserData('soulshot.render_fields')
        comp_out.parm('picture').set(old_project.output(shot, 'comp'))
        preview_rop = h.tagged(root, 'preview:' + shot.id)
        self.assertIn('/' + old_project.key + '/', preview_rop.parm('picture').unexpandedString())

        dlg = SceneDialog(None, editing=True, root=root)
        dlg.name.setText('SC01Renamed')
        updated_proj = dlg.project()
        self.assertEqual(updated_proj.key, 'SC01Renamed')
        sh.save_scene(root, updated_proj)

        loaded = h.load(root)
        self.assertEqual(loaded.name, 'SC01Renamed')
        self.assertEqual(loaded.key, 'SC01Renamed')
        self.assertEqual(root.name(), 'OUT_BASE_SC01Renamed')
        self.assertEqual(h.tagged(root, 'topnet').name(), 'BATCH_SC01Renamed')
        self.assertEqual(h.tagged(root, 'preview_outputs').name(), 'PREVIEW_SC01Renamed')
        native = h.tagged(root, 'render_native:' + shot.id)
        self.assertEqual(native.parm('picture').unexpandedString(), loaded.output(loaded.shots[0]))
        self.assertIs(comp_in.parm('filename').getReferencedParm(), native.parm('picture'))
        self.assertEqual(comp_out.parm('picture').unexpandedString(), loaded.output(loaded.shots[0], 'comp'))
        self.assertEqual(
            preview_rop.parm('picture').unexpandedString(),
            loaded.preview_root + '/manual/' + loaded.shots[0].key + '.$F4.png',
        )
        self.assertIsNotNone(self.stage.findNetworkBox('OUT_BASE_SC01Renamed__box_layout'))
        self.assertIsNone(self.stage.findNetworkBox('OUT_BASE_' + old_project.key + '__box_layout'))
        dlg.close()

    def test_dialog_enter_accept_and_escape_reject_keys(self):
        from soulshot.ui import SceneDialog, DescriptionDialog
        root = self.create()
        shot = h.load(root).shots[0]

        dlg = SceneDialog(None, editing=True, root=root)
        dlg.show()
        QtWidgets.QApplication.processEvents()
        # Escape closes cleanly even from editable combo / spinbox
        dlg.fps.setFocus()
        QtTest.QTest.keyClick(dlg.fps, QtCore.Qt.Key.Key_Escape)
        self.assertEqual(dlg.result(), QtWidgets.QDialog.DialogCode.Rejected)
        dlg.close()

        # Enter accepts and commits spinbox text when pressed inside start frame spinbox
        dlg2 = SceneDialog(None, editing=True, root=root)
        dlg2.show()
        QtWidgets.QApplication.processEvents()
        dlg2.name.setText('KeyAcceptedScene')
        dlg2.start.setFocus()
        dlg2.start.lineEdit().selectAll()
        QtTest.QTest.keyClicks(dlg2.start.lineEdit(), '1050')
        QtTest.QTest.keyClick(dlg2.start, QtCore.Qt.Key.Key_Return)
        self.assertEqual(dlg2.result(), QtWidgets.QDialog.DialogCode.Accepted)
        self.assertEqual(dlg2.project().start, 1050)
        dlg2.close()

        # DescriptionDialog keeps plain Enter as newline, Ctrl+Enter accepts, Esc closes
        desc = DescriptionDialog(None, shot)
        desc.show()
        QtWidgets.QApplication.processEvents()
        desc.edit.setPlainText('Line1')
        cursor = desc.edit.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        desc.edit.setTextCursor(cursor)
        desc.edit.setFocus()
        QtTest.QTest.keyClick(desc.edit, QtCore.Qt.Key.Key_Return)
        self.assertEqual(desc.result(), 0)
        self.assertEqual(desc.text(), 'Line1\n')
        QtTest.QTest.keyClick(desc.edit, QtCore.Qt.Key.Key_Return, QtCore.Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(desc.result(), QtWidgets.QDialog.DialogCode.Accepted)
        desc.close()

    def test_stage_shot_switch_preserves_current_lop_section(self):
        from test_flat_graph import Node, Vec
        root = self.create()
        h.add_shot(root, Shot(name='Shot_02_A'))
        s1, s2 = h.load(root).shots[:2]

        # Test artist node inside s1 camera_anim -> selects & previews s2 terminal:camera_anim
        cam1 = h.tagged(root, 'camera_anim:' + s1.id)
        autofocus1 = h.tagged(root, 'autofocus:' + s1.id)
        artist = self.stage.createNode('null', 'ARTIST_CAM_TWEAK')
        artist.setInput(0, cam1)
        autofocus1.setInput(0, artist)
        # Mock displayNode() to return artist, falling back cleanly for other sections too
        with patch.object(self.stage, 'displayNode', return_value=artist, create=True), \
             patch.object(Node, 'isDisplayFlagSet', return_value=False, create=True), \
             patch.object(Node, 'setDisplayFlag') as disp:
            pane = Mock()
            pane.type.return_value = 'net'
            pane.isCurrentTab.return_value = True
            pane.pwd.return_value = self.stage
            pane.visibleBounds.return_value.center.return_value = Vec(artist.position())
            fake_ui = Mock()
            fake_ui.paneTabs.return_value = [pane]
            fake_ui.paneTabUnderCursor.return_value = None
            with patch.object(h.hou, 'ui', fake_ui, create=True), \
                 patch.object(h.hou, 'paneTabType', type('P', (), {'NetworkEditor': 'net', 'SceneViewer': 'view'})(), create=True):
                viewers.show_shot(root, s2.id, 'stage')
            disp.assert_called_once_with(True)
            pane.setCurrentNode.assert_called_once_with(h.tagged(root, 'terminal:camera_anim:' + s2.id))

        # Test direct node inside shading & layout & un-sourced side branch
        for displayed_role, expected_prefix in (
            ('terminal:layout:' + s1.id, 'terminal:layout:'),
            ('starter:lighting:AREA_LIGHT:' + s1.id, 'terminal:lighting:'),
            ('terminal:shading:' + s1.id, 'terminal:shading:'),
            ('render_native:' + s1.id, 'settings:'),
        ):
            displayed = h.tagged(root, displayed_role)
            with patch.object(self.stage, 'displayNode', return_value=displayed, create=True):
                pane = Mock()
                pane.type.return_value = 'net'
                pane.isCurrentTab.return_value = True
                pane.pwd.return_value = self.stage
                pane.visibleBounds.return_value.center.return_value = Vec(displayed.position())
                fake_ui = Mock()
                fake_ui.paneTabs.return_value = [pane]
                fake_ui.paneTabUnderCursor.return_value = None
                with patch.object(h.hou, 'ui', fake_ui, create=True), \
                     patch.object(h.hou, 'paneTabType', type('P', (), {'NetworkEditor': 'net', 'SceneViewer': 'view'})(), create=True):
                    viewers.show_shot(root, s2.id, 'stage')
                pane.setCurrentNode.assert_called_once_with(h.tagged(root, expected_prefix + s2.id))

        # Un-sourced side branch wired only downstream into s1 lighting terminal
        unsourced = self.stage.createNode('light', 'ARTIST_SIDE_LIGHT')
        term_light1 = h.tagged(root, 'terminal:lighting:' + s1.id)
        term_light1.setInput(1, unsourced)
        with patch.object(self.stage, 'displayNode', return_value=unsourced, create=True):
            pane = Mock()
            pane.type.return_value = 'net'
            pane.isCurrentTab.return_value = True
            pane.pwd.return_value = self.stage
            pane.visibleBounds.return_value.center.return_value = Vec(unsourced.position())
            fake_ui = Mock()
            fake_ui.paneTabs.return_value = [pane]
            fake_ui.paneTabUnderCursor.return_value = None
            with patch.object(h.hou, 'ui', fake_ui, create=True), \
                 patch.object(h.hou, 'paneTabType', type('P', (), {'NetworkEditor': 'net', 'SceneViewer': 'view'})(), create=True):
                viewers.show_shot(root, s2.id, 'stage')
            pane.setCurrentNode.assert_called_once_with(h.tagged(root, 'terminal:lighting:' + s2.id))

    def test_shot_rename_updates_all_output_cop_preview_and_batch_paths(self):
        from soulshot.ui import ShotDialog
        root = self.create()
        old_project = h.load(root)
        shot = old_project.shots[0]
        comp_in = h.tagged(root, 'comp_input:' + shot.id)
        comp_out = h.tagged(root, 'comp_output:' + shot.id)
        preview_rop = h.tagged(root, 'preview:' + shot.id)
        native = h.tagged(root, 'render_native:' + shot.id)
        # Verify both ShotDialog.value() -> update_shot() and legacy unlinked COP path recovery
        comp_in.parm('filename').set(old_project.output(shot))
        comp_out.destroyUserData('soulshot.render_fields')
        comp_out.parm('picture').set(old_project.output(shot, 'comp'))

        dlg = ShotDialog(None, root, shot)
        dlg.name.setText('HeroShot_01')
        edited = dlg.value()
        self.assertEqual(edited.key, 'HeroShot_01')
        h.update_shot(root, edited)
        dlg.close()

        loaded = h.load(root)
        updated = loaded.shot(shot.id)
        self.assertEqual(updated.name, 'HeroShot_01')
        self.assertEqual(updated.key, 'HeroShot_01')
        self.assertEqual(native.parm('picture').unexpandedString(), loaded.output(updated))
        self.assertIs(comp_in.parm('filename').getReferencedParm(), native.parm('picture'))
        self.assertEqual(comp_out.parm('picture').unexpandedString(), loaded.output(updated, 'comp'))
        self.assertEqual(
            preview_rop.parm('picture').unexpandedString(),
            loaded.preview_root + '/manual/HeroShot_01.$F4.png',
        )
        self.assertEqual(
            h.tagged(root, 'batch_render:' + shot.id).parm('roppath').unexpandedString(),
            h.tagged(root, 'render:' + shot.id).path(),
        )

    def test_omitted_status_disables_queues_falls_back_active_and_toggles_visibility(self):
        def do_activate(root_node, shot_id):
            proj = h.load(root_node)
            proj.active = shot_id
            h.save(root_node, proj)

        with patch.object(h, 'activate', side_effect=do_activate):
            root = self.create()
            shot1 = h.load(root).shots[0]
            h.add_shot(root, Shot(name='Shot_02_A', inherit={'lighting': shot1.id}))
            h.add_shot(root, Shot(name='Shot_03_A'))
            h.set_queue_flags(root, [shot1.id], 'comp_enabled', True)
            h.activate(root, shot1.id)

            panel = ui.Panel()
            panel.refresh()
            self.assertTrue(panel.show_omitted.isHidden())

            panel._set_shot_status(shot1.id, 'Omitted')

            loaded = h.load(root)
            omitted_shot = loaded.shot(shot1.id)
            shot2 = next(s for s in loaded.shots if s.name == 'Shot_02_A')
            shot3 = next(s for s in loaded.shots if s.name == 'Shot_03_A')
            self.assertEqual(omitted_shot.status, 'Omitted')
            self.assertFalse(omitted_shot.render_enabled)
            self.assertFalse(omitted_shot.comp_enabled)
            self.assertFalse(omitted_shot.preview_enabled)
            # Active shot falls back to next non-omitted shot
            self.assertEqual(loaded.active, shot2.id)
            # Inheritance and nodes remain intact
            self.assertEqual(shot2.inherit['lighting'], shot1.id)
            self.assertIsNotNone(h.tagged(root, 'lighting:' + shot1.id))

            # Bulk enable does not re-enable omitted shot
            h.set_queue_flags(root, None, 'render_enabled', True)
            self.assertFalse(h.load(root).shot(shot1.id).render_enabled)

            # step_shot skips omitted shots
            self.assertEqual(h.step_shot(root, 1).id, shot3.id)
            self.assertEqual(h.step_shot(root, 1).id, shot2.id)

            # Panel shows Omitted state, dims row, and Show omitted toggles visibility
            panel.refresh()
            self.assertFalse(panel.show_omitted.isHidden())
            self.assertEqual(panel.show_omitted.text(), 'Show omitted (1)')
            item0 = panel.table.topLevelItem(1)
            self.assertEqual(item0.data(0, QtCore.Qt.ItemDataRole.UserRole), shot1.id)
            self.assertTrue(bool(item0.data(0, ui.OMITTED_ROLE)))
            self.assertFalse(item0.isHidden())
            panel.show_omitted.setChecked(False)
            self.assertTrue(item0.isHidden())
            # Visible rows recalculate alternating parity when omitted rows are hidden
            item1 = panel.table.topLevelItem(2)
            item2 = panel.table.topLevelItem(3)
            self.assertFalse(bool(item1.data(0, ui.ALT_ROW_ROLE)))
            self.assertTrue(bool(item2.data(0, ui.ALT_ROW_ROLE)))
            panel.show_omitted.setChecked(True)
            self.assertFalse(item0.isHidden())
            self.assertFalse(bool(item0.data(0, ui.ALT_ROW_ROLE)))
            self.assertTrue(bool(item1.data(0, ui.ALT_ROW_ROLE)))
            self.assertFalse(bool(item2.data(0, ui.ALT_ROW_ROLE)))

            # HUD uses neutral muted color for Omitted
            self.assertEqual(hud._status_color('Omitted'), QtGui.QColor(150, 150, 155))

    def test_hud_mask_box_theme_colors_empty_init_and_removed_refresh_button(self):
        from soulshot import theme

        # Fix #5: Refresh panel button removed from Scene tools
        panel = ui.Panel()
        tool_buttons = [btn.text() for btn in panel.maintenance.findChildren(QtWidgets.QPushButton)]
        self.assertNotIn('Refresh panel', tool_buttons)
        self.assertEqual(panel.import_csv_button.text(), 'Import / Update CSV...')

        # Fix #3: UI Initialize starts with 0 shots (default_shot=False)
        with patch('soulshot.ui.SceneDialog.exec', return_value=QtWidgets.QDialog.DialogCode.Accepted), \
             patch('soulshot.ui.SceneDialog.project', return_value=Project('DemoEmpty', '$HIP/render')):
            panel.initialize_scene()
        roots = h.projects()
        self.assertEqual(len(roots), 1)
        root = roots[0]
        self.assertEqual(h.load(root).shots, [])
        self.assertTrue(panel.bulk_row.isHidden())
        self.assertFalse(panel.active.isEnabled())

        # Fix #4: box() uses harmonized theme.frame_color so Update/Organize keep colors consistent
        h.add_shot(root, Shot(name='Shot_01_A'))
        panel.refresh()
        self.assertFalse(panel.bulk_row.isHidden())
        self.assertTrue(panel.active.isEnabled())
        h.organize(root)
        box_node = self.stage.findNetworkBox(root.name() + '__box_layout')
        self.assertIsNotNone(box_node)
        box_color = box_node.color() if callable(box_node.color) else box_node.color
        box_rgb = tuple(box_color.rgb()) if hasattr(box_color, 'rgb') else tuple(box_color)
        self.assertEqual(box_rgb, theme.frame_color('layout'))

        # Fix #1: ViewportHUD applies rounded pill mask to clip corners
        parent_w = QtWidgets.QWidget()
        parent_w.resize(640, 360)
        viewer = Mock()
        viewer.pwd.return_value = self.stage
        viewer.curViewport.return_value = None
        overlay = hud.ViewportHUD(viewer, parent_w)
        overlay.resize(260, 28)
        mask = overlay.mask()
        self.assertFalse(mask.isEmpty())
        self.assertFalse(mask.contains(QtCore.QPoint(0, 0)))
        self.assertTrue(mask.contains(QtCore.QPoint(130, 14)))
        overlay.close()
        parent_w.close()

        # 1-slice NavigationPie scales from center rather than sliding upward
        pie = NavigationPie(['Add Shot'], None, title='Shot Actions', icons=['add'])
        pie.hovered = 0
        pie._motion = [1.0]
        img = QtGui.QImage(pie.size(), QtGui.QImage.Format.Format_ARGB32)
        img.fill(QtCore.Qt.GlobalColor.transparent)
        pie.render(img)
        cx = round(pie.center.x())
        cy = round(pie.center.y())
        # Check outer edge symmetry along vertical center axis
        non_empty_y = [y for y in range(img.height()) if img.pixelColor(cx, y).alpha() > 0]
        self.assertTrue(non_empty_y)
        top_dist = cy - min(non_empty_y)
        bot_dist = max(non_empty_y) - cy
        self.assertLessEqual(abs(top_dist - bot_dist), 2)
        pie.close()


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for cls in (SoulStoryCSVTests, AuditAndUIQtRegressionTests):
        suite.addTests(cls(name) for name in cls.__dict__ if name.startswith('test_'))
    return suite
