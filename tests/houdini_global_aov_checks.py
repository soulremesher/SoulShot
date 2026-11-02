"""Optional global AOV/migration fixture: ONLY run in an empty disposable saved HIP.
Writes test outputs under $HIP/global_aov_test. Does not perform a Karma image render.
"""
import hou
from dataclasses import replace
from pxr import UsdGeom,UsdRender
from soulshot import houdini as h
from soulshot.model import Project,Shot
assert not h.projects() and not hou.node('/stage').children(), 'Use an empty disposable HIP'
stage=hou.node('/stage')
hou.putenv('SOULSHOT_OUTPUT',hou.expandString('$HIP/global_aov_test'))
from soulshot import aovs,render_pipeline as rp,migrations
root=h.create_project(Project('Global','$SOULSHOT_OUTPUT',width=32,height=32))
first=h.load(root).shots[0]
h.add_shot(root,Shot(name='Shot_01_B'));project=h.load(root)
aovs.apply(root,first.id,{'albedo':True,'hitN':True},True,False)
for shot in h.load(root).shots:
 n=h.tagged(root,'render_native:'+shot.id)
 assert n.parm('albedo').eval()==1 and n.parm('hitN').eval()==1
 assert aovs.crypto_state(root,shot.id)==(True,False)
 assert n.parm('primpath').eval()=='/Render/SoulShot/settings'
 assert h.tagged(root,'crypto:'+shot.id).parm('renderproductpath').eval()=='/Render/Products/Crypto'
 hou.setContextOption(h.load(root).option,shot.id)
 usd=h.tagged(root,'settings:'+shot.id).stage(use_last_cook_context_options=False)
 settings=UsdRender.Settings.Get(usd,rp.settings_path(shot));assert settings
 assert list(map(str,settings.GetCameraRel().GetTargets()))==[shot.camera]
 assert UsdGeom.Camera.Get(usd,shot.camera)
 assert {str(p.GetPath()) for p in usd.Traverse() if p.GetTypeName()=='RenderSettings'}=={'/Render/SoulShot/settings'}
 assert set(map(str,settings.GetProductsRel().GetTargets()))=={'/Render/Products/Beauty','/Render/Products/Crypto'}
 assert UsdRender.Product.Get(usd,rp.beauty_path(shot)).GetProductNameAttr().Get()==hou.expandString(h.load(root).output(shot))
 assert all('Shot_' not in str(p.GetPath()) for p in usd.Traverse() if p.GetTypeName()=='RenderVar')
 preview=h.tagged(root,'preview:'+shot.id);assert preview.parm('domelightexposure').eval()==2
print('NATIVE GLOBAL AOVS, SHARED USD PATHS, PER-SHOT FILES AND EXPOSURE PASSED',flush=True)
h.add_shot(root,Shot(name='Shot_02_A'))
project=h.load(root);new=project.shots[-1]
assert h.tagged(root,'render_native:'+new.id).parm('albedo').eval()==1
assert aovs.crypto_state(root,new.id)==(True,False)
# Simulate prior per-shot identities and different quality/output values.
for i,shot in enumerate(project.shots):
 n=h.tagged(root,'render_native:'+shot.id);n.parm('primpath').set('/Render/'+shot.name)
 c=h.tagged(root,'crypto:'+shot.id);c.parm('renderproductpath').set('/Render/Products/'+shot.name+'_Crypto')
 n.parm('pathtracedsamples').set(120+i)
 n.parm('picture').set('$SOULSHOT_OUTPUT/custom_'+str(i)+'.$F4.exr')
project.global_aovs=None;project.pipeline_version=3;h.save(root,project)
print(migrations.update(root),flush=True)
for i,shot in enumerate(h.load(root).shots):
 n=h.tagged(root,'render_native:'+shot.id)
 assert n.parm('primpath').eval()=='/Render/SoulShot/settings'
 assert n.parm('pathtracedsamples').eval()==120+i
 assert n.parm('picture').unexpandedString()=='$SOULSHOT_OUTPUT/custom_'+str(i)+'.$F4.exr'
 migrations.validate_stage(root,shot)
before=set(stage.children());migrations.update(root);assert before==set(stage.children())
assert any('LEGACY' in n.name() and n.isBypassed() for n in stage.children())
print('NATIVE GLOBAL MIGRATION, CUSTOM OUTPUT/QUALITY PRESERVATION AND IDEMPOTENCE PASSED',flush=True)
