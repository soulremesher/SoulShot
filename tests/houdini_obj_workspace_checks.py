"""Optional fixture: run ONLY in an empty disposable HIP. Writes/reloads test files."""
import hou
from pathlib import Path
import tempfile
from dataclasses import replace
from pxr import Usd,UsdGeom
from soulshot import houdini as h
from soulshot.model import Project
assert not h.projects() and not hou.node('/obj').children(), 'Use an empty temporary test HIP'
from soulshot import obj_workspace,characters,migrations
from soulshot.model import Character
root=h.create_project(Project('OBJTest','$HIP/render',width=32,height=32))
shot=h.load(root).shots[0];obj=hou.node('/obj')
def find(role):return next(n for n in obj.children() if n.userData(h.ROLE)==role+shot.id)
cam=find('obj_mirror:');print('CAM',cam.type().name(),cam.parm('loppath').eval(),cam.parm('primpath').eval(),flush=True)
assert cam.type().name()=='lopimportcam'
assert cam.parm('loppath').eval()==h.tagged(root,'terminal:camera_anim:'+shot.id).path()
print('FOCAL',cam.parm('focal'),flush=True)
original=h.tagged(root,'camera_anim:'+shot.id)
print('NATIVE FOCAL PARMS',[(p.name(),p.eval()) for p in original.parms() if 'focal' in p.name().lower()],flush=True)
original.parm('focalLength').set(71)
assert abs(cam.parm('focal').eval()-71)<.001
_tmp = Path(tempfile.mkdtemp(prefix='soulshot_obj_check_'))
asset=_tmp/'obj_char_0163.usda'
usd=Usd.Stage.CreateNew(str(asset));prim=UsdGeom.Xform.Define(usd,'/Character');usd.SetDefaultPrim(prim.GetPrim());usd.GetRootLayer().Save()
character=Character('Test',str(asset));characters.upsert(root,character);characters.assign(root,shot.id,character.id,True)
geo=find('obj_animation:');assert not geo.children()
rig_file=_tmp/'character_rig_0174.bgeo.sc'
rig_geo=hou.Geometry();rig_geo.createPoint();rig_geo.saveToFile(str(rig_file))
character=replace(character,rig_path=str(rig_file));characters.upsert(root,character)
rig=next(n for n in geo.children() if n.userData(h.ROLE)=='obj_rig:'+character.id+':'+shot.id)
assert rig.type().name()=='file' and rig.name()=='RIG_Test'
assert rig.parm('file').unexpandedString()==h.load(root).characters[0].rig_path
assert len(rig.geometry().points())==1
before=set(geo.children());obj_workspace.sync(root);obj_workspace.sync(root)
assert set(geo.children())==before

scene=find('obj_scene:');assert scene.name()=='Scene_01_A'
imp=scene.node('IMPORT_SCENE');out=scene.node('OUT')
assert imp.type().name().split('::')[0]=='lopimport' and out.inputs()==(imp,)
assert imp.parm('loppath').unexpandedString()==''
print('SCENE IMPORT DEFAULTS',[(p.name(),p.unexpandedString()) for p in imp.parms() if p.name() in ('loppath','primpath','prims')],flush=True)
imp.parm('loppath').set('$CUSTOM_STAGE_PATH')
marker=scene.createNode('null','ARTIST_NODE')
artist=geo.createNode('null','MY_ANIMATION');artist.parm('copyinput').set(0) if artist.parm('copyinput') else None
anim=h.tagged(root,characters.animation_role(character.id,shot.id))
assert anim.parm('sublayertype').evalAsString()=='filesandinputs'
anim.parm('sublayertype').set('files');path=characters.file_parm(anim).unexpandedString();wires=anim.inputs()
migrations.update(root)
assert anim.parm('sublayertype').evalAsString()=='filesandinputs'
assert anim.inputs()==wires and characters.file_parm(anim).unexpandedString()==path
shot=h.load(root).shots[0];h.update_shot(root,replace(shot,name='Shot_03_B'))
shot=h.load(root).shots[0]
assert cam.name()=='Shot_03_B' and geo.name()=='Animation_03_B' and scene.name()=='Scene_03_B'
assert scene.node('ARTIST_NODE')==marker and imp.parm('loppath').unexpandedString()=='$CUSTOM_STAGE_PATH'
assert geo.node('MY_ANIMATION')==artist
characters.assign(root,shot.id,character.id,False)
assert geo.node('MY_ANIMATION')==artist
before={n:tuple(n.position()) for n in obj.children()}
obj_workspace.sync(root);obj_workspace.sync(root)
assert before=={n:tuple(n.position()) for n in obj.children()}
cam.destroy();obj_workspace.sync(root);cam=find('obj_mirror:')
assert len([n for n in obj.children() if n.userData(h.ROLE)=='obj_mirror:'+shot.id])==1

key1=hou.Keyframe();key1.setFrame(1);key1.setValue(40)
key2=hou.Keyframe();key2.setFrame(2);key2.setValue(80)
original.parm('focalLength').setKeyframes((key1,key2))
for frame,value in ((1,40),(2,80)):
 hou.setFrame(frame);assert abs(cam.parm('focal').eval()-value)<.001
foreign=obj.createNode('geo','UNRELATED_OBJ',run_init_scripts=False)
foreign.createNode('null','KEEP_ME')
cam.destroy()
savepath=_tmp/'obj_reload_0163.hip'
hou.hipFile.save(str(savepath));hou.hipFile.load(str(savepath),suppress_save_prompt=True)
root=h.scene_root();project=h.load(root);shot=project.shots[0];obj=hou.node('/obj')
cam=find('obj_mirror:');geo=find('obj_animation:');artist=geo.node('MY_ANIMATION')
assert cam.parm('primpath').eval()==shot.camera
assert artist is not None and obj.node('UNRELATED_OBJ/KEEP_ME') is not None
assert find('obj_scene:').node('ARTIST_NODE') is not None
print('NATIVE SCENE IMPORT SCAFFOLD AND PRESERVATION PASSED',flush=True)
print('NATIVE ANIMATED FOCAL AND MISSING CAMERA REPAIR ON HIP LOAD PASSED',flush=True)
# Model removal exercises reconciliation without destructive SOP deletion.
project=h.load(root);project.shots=[];project.active='';h.save(root,project);obj_workspace.sync(root)
assert geo.node('MY_ANIMATION')==artist
assert not any((n.userData(h.ROLE) or '').startswith('obj_mirror:') for n in obj.children())
print('NATIVE OBJ MIRROR, FOCAL SYNC, ANIMATION RETENTION, RENAME, REPAIR, REMOVAL AND SUBLAYER UPDATE PASSED',flush=True)
