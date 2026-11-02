"""Native H22 settings checks. NOT executed in the release-building environment.

Run with hython, or exec this file in Houdini's Python Source Editor, in a NEW
empty /stage. Never clears a HIP and never submits renders. Leaves the small
three-shot fixture available for manual render/save/reload verification.
"""
from dataclasses import replace
import hou
from soulshot import houdini as h, settings_houdini as native, aovs
from soulshot.model import Project, Shot
from soulshot.settings import resolve_shot_settings


def run():
    stage=hou.node('/stage')
    if stage is None or stage.children() or h.projects():
        raise RuntimeError('Run only in a new HIP with an empty /stage.')
    root=h.create_project(Project('SettingsCheck','$HIP/renders',fps=hou.fps()))
    h.add_shot(root,Shot(name='Shot_02_A',duration=1,overrides={'karma.samples':128,'karma.resolution':[3840,2160]}))
    h.add_shot(root,Shot(name='Shot_03_A',duration=1))
    project=h.load(root);project.karma['samples']=96
    before=set(stage.allSubChildren())
    native.save_scene(root,project)
    project=h.load(root)
    assert [native.snapshot(h.tagged(root,'render_native:'+s.id))['samples'] for s in project.shots]==[96,128,96]
    second=project.shots[1]
    h.update_shot(root,replace(second,overrides={'karma.resolution':[3840,2160]}))
    assert native.snapshot(h.tagged(root,'render_native:'+second.id))['samples']==96
    assert set(stage.allSubChildren())==before
    for shot in h.load(root).shots:
        node=h.tagged(root,'render_native:'+shot.id)
        effective=resolve_shot_settings(h.load(root),shot)['karma']
        assert tuple(node.parmTuple('resolution').eval())==tuple(effective['resolution'])
        assert node.parm('dooutputcs').evalAsInt()==1
        assert 'acescg' in node.parm('outputcs').evalAsString().lower()
        assert h.tagged(root,'render:'+shot.id).parmTuple('f').eval()[:2]==shot.render_range
        # Runtime discovery is deliberately required for CPU primary samples.
        h.update_shot(root,replace(h.load(root).shot(shot.id),overrides={**shot.overrides,'karma.engine':'cpu'}))
        assert native.snapshot(node)['samples']==96
    shot=h.load(root).shots[0]
    options=aovs.available(root,shot.id)
    if options:
        name=options[0][0];aovs.apply(root,shot.id,{name:True},True,False)
        shot=h.load(root).shot(shot.id)
        h.update_shot(root,replace(shot,overrides={**shot.overrides,'aovs.'+name:False,'crypto.primitives':False}))
        assert not h.tagged(root,'render_native:'+shot.id).parm(name).evalAsInt()
        assert aovs.crypto_state(root,shot.id)==(False,False)
    node=h.tagged(root,'render_native:'+shot.id)
    methods=native.denoisers(node)
    if methods:
        project=h.load(root);project.karma.update(denoise=True,denoiser=methods[0][0]);native.save_scene(root,project)
        shot=h.load(root).shot(shot.id)
        h.update_shot(root,replace(shot,overrides={**shot.overrides,'karma.denoise':False}))
        assert not native.snapshot(node)['denoise']
    print('Native parameter checks passed. Actual Final/Preview renders, EXR dimensions/AOVs, save/reload and driver compatibility still require testing.')
    return root


if __name__=='__main__':run()
