"""Run ONLY in an empty disposable HIP. Creates, saves and reloads its fixture."""
import tempfile
from pathlib import Path
import hou
from soulshot import houdini as h
from soulshot.model import Project,Shot
assert not h.projects() and not hou.node('/obj').children(), 'Use an empty disposable HIP'
workspace=Path(tempfile.mkdtemp(prefix='soulshot_camera_checks_'))
root=h.create_project(Project('CameraAudit','$HIP/render',width=32,height=32))
for i in range(2,10):h.add_shot(root,Shot(name=f'Shot_{i:02d}_A'))
from dataclasses import replace
from soulshot import obj_workspace
p=h.load(root)
for i,shot in enumerate(p.shots,1):
    native=h.tagged(root,'camera_anim:'+shot.id)
    for name,values in (('tx',(i*100,i*100+5)),('focalLength',(35+i,55+i))):
        keys=[]
        for frame,value in zip((1,2),values):
            key=hou.Keyframe();key.setFrame(frame);key.setValue(value);keys.append(key)
        native.parm(name).setKeyframes(keys)

def check():
    project=h.load(root)
    for active in (5,2,8,5):
        h.activate(root,p.shots[active].id)
        for frame in (1,2):
            hou.setFrame(frame)
            for i,original in enumerate(p.shots,1):
                shot=project.shot(original.id);cam=obj_workspace.camera_for_shot(root,shot.id)
                assert cam.parm('loppath').evalAsString()==h.tagged(root,'terminal:camera_anim:'+shot.id).path()
                assert cam.parm('primpath').evalAsString()==shot.camera
                assert abs(cam.worldTransform().extractTranslates()[0]-(i*100+(5 if frame==2 else 0)))<.001,(shot.name,cam.path(),'wrong transform')
                assert abs(cam.parm('focal').eval()-(35+i if frame==1 else 55+i))<.001,(shot.name,'wrong focal')
check();print('NINE SHOTS: independent animated transforms and focal lengths across context switches',flush=True)
a=obj_workspace.camera_for_shot(root,p.shots[5].id);b=obj_workspace.camera_for_shot(root,p.shots[2].id)
a.parm('loppath').set(b.parm('loppath').evalAsString());a.parm('primpath').set(b.parm('primpath').evalAsString())
assert obj_workspace.camera_for_shot(root,p.shots[5].id)==a
check();print('STALE PATHS: shot 6 pointing at shot 3 repaired by UUID',flush=True)
# Accidental channel references must not edit the referenced shot when repaired.
a.parm('primpath').setExpression('chs("'+b.path()+'/primpath")',language=hou.exprLanguage.Hscript)
before=b.parm('primpath').rawValue();obj_workspace.camera_for_shot(root,p.shots[5].id)
assert b.parm('primpath').rawValue()==before
check();print('PARAMETER REFERENCES: repair stays local to the intended camera',flush=True)
h.update_shot(root,replace(h.load(root).shot(p.shots[5].id),name='Shot_06_B'))
h.add_shot(root,Shot(name='Shot_01_B'))
h.organize(root);check()
assert obj_workspace.camera_for_shot(root,p.shots[5].id).name()=='Shot_06_B'
print('RENAME / INSERT / ORGANIZE: stable identities and evaluated cameras retained',flush=True)
h.install();path=str(workspace/'camera_mapping_0179.hip');hou.hipFile.save(path)
hou.hipFile.load(path,suppress_save_prompt=True,ignore_load_warnings=True);root=h.scene_root();check()
print('SAVE / REOPEN: camera mapping and animation retained',flush=True)
# Real Qt timers, with recording viewports because headless HOM has no desktop panes.
from PySide6 import QtWidgets,QtCore
from types import SimpleNamespace
from unittest.mock import Mock,patch
app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
viewport=Mock();viewport.path_value=''
viewport.cameraPath.side_effect=lambda:viewport.path_value
viewport.settings.return_value.setCamera.side_effect=lambda camera:setattr(viewport,'path_value',camera.path())
pwd=SimpleNamespace(path=lambda:'/obj/Animation_06_B',childTypeCategory=lambda:SimpleNamespace(name=lambda:'Sop'))
pane=SimpleNamespace(type=lambda:hou.paneTabType.SceneViewer,isCurrentTab=lambda:True,pwd=lambda:pwd,selectedViewport=lambda:viewport)
with patch.object(h.hou,'ui',SimpleNamespace(paneTabs=lambda:[pane],setStatusMessage=Mock()),create=True):
    for i in (5,2,8,5):
        h.activate(root,p.shots[i].id);h.focus_shot_camera(root,h.load(root).shot(p.shots[i].id))
    loop=QtCore.QEventLoop();QtCore.QTimer.singleShot(250,loop.quit);loop.exec()
assert viewport.settings().setCamera.call_count==1
assert not h._camera_requests
assert viewport.settings().setCamera.call_args.args[0]==obj_workspace.camera_for_shot(root,p.shots[5].id)
print('REAL QT TIMERS: rapid 6 / 3 / 9 / 6 selects only the live shot 6 OBJ camera in SOP animation',flush=True)
missing=obj_workspace.camera_for_shot(root,p.shots[5].id);missing.destroy()
repaired=obj_workspace.camera_for_shot(root,p.shots[5].id)
assert obj_workspace.camera_for_shot(root,p.shots[5].id)==repaired
assert repaired in next(b for b in hou.node('/obj').networkBoxes() if b.name()==root.userData('soulshot.obj_box')).items()
check();print('MISSING IMPORT: recreated once, grouped, correct evaluated camera',flush=True)
print('NATIVE CAMERA MAPPING CHECKS PASSED',flush=True)
