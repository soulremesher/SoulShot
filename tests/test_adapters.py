"""Unit tests for compatibility handling; these do not simulate a live Houdini cook."""
import sys
import types
import unittest
from unittest.mock import Mock

fake = types.ModuleType('hou')
fake.parmTemplateType = types.SimpleNamespace(String='string',Toggle='toggle')
sys.modules.setdefault('hou',fake)
from soulshot import houdini as h

class Template:
    def __init__(self,kind='int',tokens=False):
        self.kind,self.tokens=kind,tokens
    def type(self): return self.kind
    def menuUseToken(self): return self.tokens

class Parm:
    def __init__(self,items,labels,kind='int',tokens=False):
        self.items,self.labels,self.template=items,labels,Template(kind,tokens)
        self.value=None
    def menuItems(self): return self.items
    def menuLabels(self): return self.labels
    def parmTemplate(self): return self.template
    def path(self): return '/test/parameter'
    def eval(self):return self.value
    def set(self,value): self.value=value

class AdapterTests(unittest.TestCase):
    def test_ordinal_menu(self):
        p=Parm(('off','on'),('Off','On'))
        h.set_menu(p,('On',))
        self.assertEqual(p.value,1)
    def test_sparse_token_menu(self):
        p=Parm(('1','4'),('One','Four'),tokens=True)
        h.set_menu(p,('Four',))
        self.assertEqual(p.value,4)
    def test_string_menu(self):
        p=Parm(('cpu','xpu'),('CPU','XPU'),kind='string')
        h.set_menu(p,('XPU',))
        self.assertEqual(p.value,'xpu')
    def test_menu_mismatch_is_explicit(self):
        p=Parm(('a',),('A',))
        with self.assertRaises(h.CompatibilityError): h.set_menu(p,('B',))
    def test_menu_fallback_label(self):
        p=Parm(('off','normal','on'),('Render Current Frame','Render Frame Range','Render Frame Range Only (Strict)'))
        h.set_menu(p,('Render Frame Range Only (Strict)','Render Frame Range'))
        self.assertEqual(p.value,2)

    def test_reported_h22_frame_range_menu(self):
        labels = ('Render Current Frame', 'Render Specific Frame Range',
                  'Render Specific Frame Range Only (Strict)', 'Render Frame Range From Stage')
        for kind, expected in (('int', 2), ('string', 'on')):
            with self.subTest(kind=kind):
                p = Parm(('off','normal','on','stage'), labels, kind=kind)
                node = Mock()
                node.parm.return_value = p
                frames = node.parmTuple.return_value
                frames.eval.return_value=()
                h.set_range(node, 1001, 1024)
                self.assertEqual(p.value, expected)
                frames.deleteAllKeyframes.assert_called_once_with()
                frames.set.assert_called_once_with((1001,1024,1))

    def test_legacy_frame_range_and_handles(self):
        p = Parm(('off','normal','on'), ('Render Current Frame','Render Frame Range',
                                       'Render Frame Range Only (Strict)'))
        node = Mock()
        node.parm.return_value = p
        node.parmTuple.return_value.eval.return_value=()
        h.set_range(node, 993, 1032)
        self.assertEqual(p.value,2)
        node.parmTuple.return_value.set.assert_called_once_with((993,1032,1))

    def test_non_strict_range_fallback(self):
        p = Parm(('off','normal'), ('Render Current Frame','Render Specific Frame Range'))
        node = Mock()
        node.parm.return_value = p
        node.parmTuple.return_value.eval.return_value=()
        h.set_range(node,1,2)
        self.assertEqual(p.value,1)

if __name__=='__main__': unittest.main()
