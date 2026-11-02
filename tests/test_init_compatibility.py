"""Regression coverage for the reported initialization/UI failures."""
import unittest
from dataclasses import replace
from unittest.mock import patch
import test_adapters
from test_flat_graph import FlatGraphTests,Parm
from soulshot import houdini as h,compositor,settings_houdini as native


class InitCompatibilityTests(FlatGraphTests):
    def test_init_survives_missing_documentation_labels(self):
        original=compositor.optional_control
        def missing(node,names=(),labels=(),inventory=None):
            if any('Range' in text or 'Still' in text or 'Shift' in text for text in labels):return None
            return original(node,names,labels,inventory)
        with patch.object(compositor,'optional_control',side_effect=missing):root=self.create()
        shot=h.load(root).shots[0]
        reader=h.tagged(root,'comp_input:'+shot.id)
        self.assertIn('Override Frame Range',reader.userData('soulshot.comp_timing_warning'))
        self.assertIs(compositor.file_parm(reader).getReferencedParm(),h.tagged(root,'render_native:'+shot.id).parm('picture'))

    def test_optional_sequence_uses_native_names_without_expected_labels(self):
        root=self.create();shot=h.load(root).shots[0];reader=h.tagged(root,'comp_input:'+shot.id)
        reader.params={}
        for name in ('overriderange','filestart','length','start','still'):reader.parm(name).set(0)
        self.assertTrue(compositor.sequence(reader,replace(shot,render_start=1011,render_end=1020)))
        self.assertEqual([reader.parm(name).eval() for name in ('overriderange','filestart','length','start','still')],[1,1011,10,1011,0])

    def test_ambiguous_optional_labels_do_not_raise(self):
        root=self.create();reader=h.tagged(root,'comp_input:'+h.load(root).shots[0].id)
        with patch.object(Parm,'parmTemplate',lambda p:type('T',(),{'label':lambda _: 'Override Frame Range'})()):
            self.assertIsNone(compositor.optional_control(reader,labels=('Override Frame Range',)))

    def test_temporary_catalog_cleanup_on_error(self):
        before=set(self.stage.children())
        with patch.object(native,'denoisers',side_effect=RuntimeError('catalog failed')):
            with self.assertRaisesRegex(RuntimeError,'catalog failed'):native.interface_catalog()
        self.assertEqual(set(self.stage.children()),before)


class InitQtTests(FlatGraphTests):
    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets
        cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        from PySide6 import QtCore
        for widget in self.app.topLevelWidgets():
            widget.close();widget.deleteLater()
        self.app.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def test_aovs_can_be_selected_before_initialization(self):
        from soulshot.ui import SceneDialog,DisclosureSection
        before=set(self.stage.children())
        dialog=SceneDialog(None)
        self.assertEqual(set(self.stage.children()),before)
        checkbox=dialog.settings.controls['aovs.hitN']
        self.assertTrue(checkbox.isEnabled());checkbox.setChecked(True)
        value=dialog.project()
        self.assertTrue(value.global_aovs['hitN'])
        headings=[widget.header.text() for widget in dialog.findChildren(DisclosureSection)]
        self.assertIn('AOVs & Cryptomatte',headings);self.assertFalse(any('&&' in text for text in headings))
        root=h.create_project(value)
        self.assertEqual(h.tagged(root,'render_native:'+h.load(root).shots[0].id).parm('hitN').evalAsInt(),1)
        dialog.close()

    def test_resolution_uses_installed_houdini_entries_and_custom_survives(self):
        from soulshot.settings_ui import Resolution
        entries=[('My studio HD',1920,1080,1.0),None,('Square',1500,1500,1.0)]
        with patch('soulshot.resolutions.installed',return_value=entries):
            picker=Resolution([1920,1080])
        self.assertEqual(picker.preset.currentText(),'My studio HD')
        self.assertEqual(picker.preset.itemText(2),'Square')
        picker.set_value([1234,5678])
        self.assertEqual(picker.preset.currentText(),'Custom');self.assertEqual(picker.value(),[1234,5678])

    def test_engine_menu_uses_native_items_labels_and_order(self):
        from soulshot.ui import SceneDialog
        original_items,original_labels=Parm.menuItems,Parm.menuLabels
        def items(parm):return ('cpu','xpu') if parm.name()=='engine' else original_items(parm)
        def labels(parm):return ('Native CPU','Native XPU') if parm.name()=='engine' else original_labels(parm)
        with patch.object(Parm,'menuItems',items),patch.object(Parm,'menuLabels',labels):dialog=SceneDialog(None)
        menu=dialog.settings.controls['karma.engine']
        self.assertEqual([menu.itemText(i) for i in range(menu.count())],['Native CPU','Native XPU'])
        self.assertEqual(menu.currentData(),'xpu');dialog.close()


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(cls(name) for cls in (InitCompatibilityTests,InitQtTests) for name in cls.__dict__ if name.startswith('test_'))
