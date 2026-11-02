"""Settings/override section and native-widget regression tests."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import test_adapters
from test_flat_graph import FlatGraphTests,Parm
from soulshot import houdini as h,aovs


class CategoriesTests(FlatGraphTests):
    def test_aov_catalog_omits_output_switches_and_keeps_native_categories(self):
        root=self.create();node=h.tagged(root,'render_native:'+h.load(root).shots[0].id)
        labels={'importvars':'Import Render Vars From Second Input','importproducts':'Import Render Products From Second Input',
                'splitproduct':'Split Render Product by Render Var','splitlpe':'Split per LPE Tag','omitlpe':'Omit LPE Tags',
                'lowercase':'Lower Case OpenEXR Channel Names','beauty':'Beauty','hitN':'N (Smooth Normal)'}
        for name in labels:node.parm(name).set(1)
        original=Parm.parmTemplate
        def template(parm):
            base=original(parm)
            return SimpleNamespace(type=base.type,label=lambda:labels.get(parm.name(),parm.name()))
        def folders(parm):
            if parm.name()=='hitN':return ('Image Output','AOV Render Vars','Utility')
            return ('Image Output','AOV Render Vars') if parm.name() in labels else ()
        with patch.object(Parm,'parmTemplate',template),patch.object(Parm,'containingFolders',folders):
            aovs.discover_node(node);groups=dict(aovs.grouped_node(node))
        names={name for options in groups.values() for name,_,_ in options}
        self.assertFalse(names & {'importvars','importproducts','splitproduct','splitlpe','omitlpe','lowercase'})
        self.assertIn('beauty',names);self.assertIn('hitN',[name for name,_,_ in groups['Utility']])


class CategoriesQtTests(FlatGraphTests):
    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets
        cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        from PySide6 import QtCore
        for widget in self.app.topLevelWidgets():widget.close();widget.deleteLater()
        self.app.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete);self.app.processEvents()

    def test_disclosure_is_an_arrow_header_not_a_skinned_toolbutton(self):
        from PySide6 import QtWidgets
        from soulshot.ui import DisclosureSection,DisclosureHeader
        section=DisclosureSection('AOVs & Cryptomatte');section.show()
        self.assertIsInstance(section.header,DisclosureHeader)
        self.assertNotIsInstance(section.header,QtWidgets.QToolButton)
        self.assertEqual(section.header.text(),'AOVs & Cryptomatte')
        section.header.click();self.assertTrue(section.body.isHidden())
        section.header.click();self.assertFalse(section.body.isHidden())

    def test_native_combo_constructor_is_used_when_available(self):
        from PySide6 import QtWidgets
        from soulshot.widgets import combo_box
        class NativeCombo(QtWidgets.QComboBox):pass
        with patch.object(h.hou,'qt',SimpleNamespace(ComboBox=NativeCombo),create=True):menu=combo_box()
        self.assertIsInstance(menu,NativeCombo)
        menu.addItem('CPU','cpu');menu.addItem('XPU','xpu');menu.setCurrentIndex(1)
        self.assertEqual(menu.currentData(),'xpu')

    def test_scene_and_override_categories_keep_values_when_collapsed(self):
        from soulshot.ui import SceneDialog,ShotDialog,DisclosureSection
        root=self.create();shot=h.load(root).shots[0]
        scene=SceneDialog(None,editing=True,root=root)
        sections={widget.header.text():widget for widget in scene.findChildren(DisclosureSection)}
        self.assertTrue({'General','Timing','Karma Render Settings','AOVs & Cryptomatte','Common','Utility','Cryptomatte'}<=sections.keys())
        editor=ShotDialog(None,root,shot)
        editor.settings.toggles['karma.samples'].setChecked(True)
        editor.settings.controls['karma.samples'].setValue(128)
        editor.settings.toggles['aovs.hitN'].setChecked(True)
        editor.settings.controls['aovs.hitN'].setChecked(True)
        before=editor.value().overrides
        for section in editor.findChildren(DisclosureSection):
            section.set_expanded(False);section.set_expanded(True)
        self.assertEqual(editor.value().overrides,before)
        self.assertTrue(editor.settings.controls['karma.samples'].isEnabled())
        editor.settings.toggles['karma.samples'].setChecked(False)
        self.assertEqual(editor.settings.controls['karma.samples'].value(),64)
        self.assertFalse(editor.settings.controls['karma.samples'].isEnabled())


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(cls(name) for cls in (CategoriesTests,CategoriesQtTests) for name in cls.__dict__ if name.startswith('test_'))
