"""Run in Python Source Editor in a new disposable HIP; no save or render."""
from dataclasses import replace
import hou
from soulshot.model import Project, Shot
from soulshot import houdini as h, batch, graph, aovs


def run():
    if h.projects():
        raise ValueError('Run this smoke test in a new, disposable HIP.')
    stage=hou.node('/stage');existing=set(stage.children())
    root=h.create_project(Project('Soul Shot Smoke Test','$HIP/soulshot_test',
                                  fps=hou.fps(),width=64,height=64))
    first=h.load(root).shots[0]
    second=Shot(name='Shot_02_A',start=1101,duration=2)
    h.add_shot(root,second)
    second=h.load(root).shot(second.id)

    def fixture(shot,section,name,code):
        output=h.tagged(root,'terminal:'+section+':'+shot.id)
        node=stage.createNode('pythonscript',name)
        node.setInput(0,output.inputs()[0]);output.setInput(0,node)
        h.python_code(node,'from pxr import UsdGeom, Sdf\ns=hou.pwd().editableStage()\n'+code)
        return node

    # Python nodes are test fixtures only; Soul Shot's inheritance uses native LOPs.
    fixture(first,'layout','SOURCE_LAYOUT_FIXTURE','UsdGeom.Xform.Define(s,"/SourceOnlyLayout")')
    source=fixture(first,'lighting','SOURCE_LIGHT_FIXTURE',
                   'UsdGeom.Xform.Define(s,"/InheritedLighting").GetPrim().CreateAttribute("test:value",Sdf.ValueTypeNames.Int).Set(1)')
    fixture(second,'layout','TARGET_LAYOUT_FIXTURE','UsdGeom.Xform.Define(s,"/TargetOnlyLayout")')
    fixture(second,'lighting','TARGET_LIGHT_FIXTURE',
            's.OverridePrim("/InheritedLighting").CreateAttribute("test:value",Sdf.ValueTypeNames.Int).Set(2)')
    h.update_shot(root,replace(second,inherit={'lighting':first.id}))
    h.activate(root,second.id)
    output=h.tagged(root,'out:lighting')
    usd=output.stage()
    assert usd.GetPrimAtPath('/TargetOnlyLayout')
    assert not usd.GetPrimAtPath('/SourceOnlyLayout'), 'Source preceding section leaked into child'
    assert usd.GetPrimAtPath('/InheritedLighting').GetAttribute('test:value').Get()==2
    assert usd.GetPrimAtPath(second.camera), 'Child camera identity was lost'
    h.python_code(source,'from pxr import UsdGeom\ns=hou.pwd().editableStage()\n'
                         'UsdGeom.Xform.Define(s,"/InheritedLighting")\n'
                         'UsdGeom.Xform.Define(s,"/SourceChanged")')
    assert output.stage().GetPrimAtPath('/SourceChanged'), 'Source edits did not propagate'
    assert output.stage().GetPrimAtPath('/InheritedLighting').GetAttribute('test:value').Get()==2
    aovs.apply(root,second.id,{'albedo':True},True,False)
    assert 'Albedo' in aovs.summary(root,second.id)
    graph.remember(root)
    end=h.tagged(root,'terminal:layout:'+second.id);upstream=end.inputs()[0]
    end.destroy();h.refresh_project_structure(root)
    assert h.tagged(root,'terminal:layout:'+second.id).inputs()[0]==upstream
    positions={n:n.position() for n in stage.children()}
    h.organize(root)
    assert positions=={n:n.position() for n in stage.children()}, 'Organize is not idempotent'
    batch.build(root,[first.id,second.id],'render')
    tops=h.tagged(root,'topnet');count=len(tops.children())
    queue,_=batch.build(root,[first.id,second.id],'render')
    assert len(tops.children())==count, 'Repeated TOP build accumulated tasks'
    assert queue.parent()==tops
    assert existing.issubset(set(stage.children()))
    assert not h.validate(root),h.validate(root)
    if hou.isUIAvailable():
        assert tuple(hou.playbar.playbackRange())==(second.start,second.end)
    print('Native smoke test passed: USD isolation/propagation/local override, camera, repair, AOVs, TOPs.')
    print('Disposable test scene retained. No render or HIP save was performed.')


run()
