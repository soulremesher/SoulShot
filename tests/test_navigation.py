"""Exercise navigation without a Qt install; actual pane display requires Houdini."""
import ast
from pathlib import Path
import types
import unittest
from unittest.mock import Mock


class Vec(tuple):
    def __add__(self, other): return Vec(a+b for a,b in zip(self,other))
    def __sub__(self, other): return Vec(a-b for a,b in zip(self,other))


class NavigationTests(unittest.TestCase):
    def setUp(self):
        source=Path(__file__).parents[1]/'python3.13libs/soulshot/ui.py'
        tree=ast.parse(source.read_text(encoding='utf-8'))
        panel=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='Panel')
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='focus_node')
        self.ui=Mock()
        self.timer=Mock()
        fake=types.SimpleNamespace(ui=self.ui, paneTabType=types.SimpleNamespace(NetworkEditor='net'),
            Vector2=Vec, BoundingRect=lambda a,b:(a,b), Error=RuntimeError)
        ns={'hou':fake,'QtCore':types.SimpleNamespace(QTimer=self.timer)}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),str(source),'exec'),ns)
        self.navigate=lambda widget,node: ns['focus_node'](node,widget.message)
        self.widget=types.SimpleNamespace(message=Mock())
        self.node=Mock()
        self.node.position.return_value=Vec((8,-11))
        self.node.path.return_value='/stage/Shot_01'

    def editor(self,visible):
        p=Mock()
        p.type.return_value='net'
        p.isCurrentTab.return_value=visible
        p.pwd.return_value=self.node.parent()
        p.visibleBounds.return_value.center.return_value=Vec((100,100))
        return p

    def test_prefers_visible_editor_and_reframes_after_event(self):
        hidden,visible=self.editor(False),self.editor(True)
        self.ui.paneTabs.return_value=[hidden,visible]
        self.navigate(self.widget,self.node)
        visible.setCurrentNode.assert_called_once_with(self.node)
        visible.setPwd.assert_not_called()
        self.node.setCurrent.assert_not_called()
        hidden.setCurrentNode.assert_not_called()
        visible.setVisibleBounds.assert_called_once()
        self.assertFalse(visible.setVisibleBounds.call_args.kwargs['set_center_when_scale_rejected'])
        self.assertEqual(visible.setVisibleBounds.call_args.kwargs['max_scale'],100.0)
        visible.translate.assert_called_once_with(Vec((-92,-111)))
        delay,callback=self.timer.singleShot.call_args.args
        self.assertEqual(delay,0)
        callback()
        self.assertEqual(visible.setVisibleBounds.call_count,2)

    def test_no_editor_opens_one_instead_of_silent_noop(self):
        self.ui.paneTabs.return_value=[]
        editor=self.editor(True)
        self.ui.curDesktop.return_value.createFloatingPaneTab.return_value=editor
        self.navigate(self.widget,self.node)
        self.ui.curDesktop.return_value.createFloatingPaneTab.assert_called_once_with('net')
        editor.setCurrentNode.assert_called_once_with(self.node)
