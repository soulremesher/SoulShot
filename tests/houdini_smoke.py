"""Run in a NEW, disposable Houdini scene, via Python Source Editor.
Creates a project and two camera shots. Does not render or save over your HIP.
"""
import hou
from soulshot.model import Project, Shot
from soulshot import houdini as h, batch


def run():
    stage=hou.node('/stage')
    existing=set(stage.children())
    base=stage.createNode('pythonscript','SOULSHOT_TEST_CAMERAS')
    h.python_code(base, 'from pxr import UsdGeom\ns=hou.pwd().editableStage()\n'
                  'UsdGeom.Camera.Define(s,"/cameras/A")\nUsdGeom.Camera.Define(s,"/cameras/B")')
    project=Project('Soul Shot Smoke Test','$HIP/soulshot_test',fps=hou.fps())
    root=h.create_project(project,base,default_shot=False)
    a=Shot(name='shot_010',start=1001,duration=10,camera='/cameras/A',comp_enabled=True)
    b=Shot(name='shot_020',start=1101,duration=7,camera='/cameras/B',comp_enabled=True)
    h.add_shot(root,a)
    h.add_shot(root,b)
    for section, *_ in h.SECTIONS:
        terminal = h.tagged(root, 'terminal:' + section + ':' + a.id)
        assert h.tagged(root, section + ':' + a.id) in h.section_chain(h.tagged(root, section + ':' + a.id),terminal)
        assert h.tagged(root, 'switch:' + section).inputs()[1] == terminal
        assert terminal.parent() == stage
    h.activate(root,a.id)
    for section,*_ in h.SECTIONS:
        assert h.tagged(root,'switch:'+section).evalParm('input') == 1
    if hou.isUIAvailable():
        assert tuple(hou.playbar.playbackRange()) == (1001,1010)
    # Pin render B while active shot A remains selected.
    rop=h.tagged(root,'render:'+b.id)
    assert rop.evalParm('optionstrvalue1') == b.id
    h.activate(root,b.id)
    assert h.tagged(root,'settings:'+b.id).stage().GetPrimAtPath('/Render/SoulShot/settings')
    assert not h.validate(root), h.validate(root)
    tops=h.tagged(root,'topnet')
    before=set(tops.children())
    queue,_=batch.build(root,[a.id,b.id],'both')
    added=set(tops.children())-before
    assert len([n for n in added if n.type().name().startswith('ropfetch')]) == 4
    assert queue.parent() == tops
    assert not any(n.type().name() == 'subnet' for n in added)
    assert existing.issubset(set(stage.children()))
    print('SOUL SHOT SMOKE TEST PASSED — graph, switching, settings and TOP wiring.')
    print('Test scene kept for inspection:',root.path())
    h.destroy_project(root)  # Remove only this script's first test scaffold.
    fresh = h.create_project(Project('Default Shot Test','$HIP/soulshot_test',fps=hou.fps()))
    first = h.load(fresh).shots[0]
    assert first.name == 'Shot_01_A'
    assert first.camera == '/cameras/Shot_01_A'
    branch = h.tagged(fresh, 'camera_anim:' + first.id)
    assert branch.parent() == stage
    assert branch.name().startswith('Shot_01_A')
    assert branch.evalParm('primpath') == first.camera
    assert h.tagged(fresh, 'terminal:camera_anim:' + first.id).inputs()[0] == branch
    assert h.tagged(fresh, 'out:camera_anim').stage().GetPrimAtPath(first.camera)


run()
