"""Optional visibility test. Run ONLY in an empty, disposable saved test HIP."""
import hou
from pathlib import Path
import tempfile
from pxr import Usd,UsdGeom
from soulshot import houdini as h
from soulshot.model import Project,Shot
assert not h.projects() and not hou.node('/obj').children(), 'Use an empty disposable HIP'
from soulshot import obj_workspace,characters
from soulshot.model import Character
root=h.create_project(Project('Visibility','$HIP/render',width=32,height=32))
first=h.load(root).shots[0]
second=Shot(name='Shot_02_A');h.add_shot(root,second)
asset=Path(tempfile.mkdtemp(prefix='soulshot_vis_check_'))/'visibility_char_0165.usda'
usd=Usd.Stage.CreateNew(str(asset));prim=UsdGeom.Xform.Define(usd,'/Character');usd.SetDefaultPrim(prim.GetPrim());usd.GetRootLayer().Save()
char=Character('Test',str(asset));characters.upsert(root,char)
for shot in (first,second):characters.assign(root,shot.id,char.id,True)
foreign=hou.node('/obj').createNode('geo','UNRELATED',run_init_scripts=False);foreign.setDisplayFlag(True)
nodes=obj_workspace.owned(root)
render={n:n.isGenericFlagSet(hou.nodeFlag.Render) for n in nodes}
for shot in (first,second,first):
 h.activate(root,shot.id)
 h.show_camera_output(root,shot.id)
 output=h.tagged(root,"terminal:camera_anim:"+shot.id)
 assert output.isDisplayFlagSet() and output.isCurrent() and output.isSelected()
 for node in nodes:
  assert node.isDisplayFlagSet()==node.userData(h.ROLE).endswith(':'+shot.id),(node.path(),node.isDisplayFlagSet())
 assert foreign.isDisplayFlagSet()
 assert all(n.isGenericFlagSet(hou.nodeFlag.Render)==render[n] for n in nodes)
obj_workspace.sync(root)
assert all(n.isDisplayFlagSet()==n.userData(h.ROLE).endswith(':'+first.id) for n in nodes)
print('NATIVE SHOT VISIBILITY PASSED: camera/scene/animation, both directions, unrelated nodes and render flags preserved',flush=True)
