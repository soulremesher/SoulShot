"""Optional native verification: run in a NEW, empty Houdini HIP.

This is not part of the standalone fake-HOM tests and has not been run in
the release-building environment. Creates nodes in /stage; never clears a HIP.
"""
from dataclasses import replace
import hou
from pxr import Usd, UsdLux
from soulshot import houdini as h, pipeline
from soulshot.model import Project


def run():
    stage=hou.node('/stage')
    if stage is None or stage.children() or h.projects():
        raise RuntimeError('Run this check only in a new HIP with an empty /stage.')
    root=h.create_project(Project('NativeCheck','$HIP/renders'))
    shot=h.load(root).shots[0]
    assert h.tagged(root,'base_input:layout:base').inputs()==()
    for suffix in ('SPOT_LIGHT','AREA_LIGHT','POINT_LIGHT'):
        assert h.tagged(root,'starter:lighting:'+suffix+':'+shot.id).isBypassed()
    assert not shot.autofocus
    shot=h.load(root).shots[0]
    focus=h.tagged(root,'autofocus_target:'+shot.id)
    wrangle=h.tagged(root,'autofocus:'+shot.id)
    assert focus.isBypassed() and wrangle.isBypassed()
    assert focus.parm('primpath').evalAsString()=='/Shot_01_A_FocusTarget'
    focus.bypass(False);wrangle.bypass(False)
    for distance in (5.,12.):
        focus.parm('tz').set(-distance)
        usd=wrangle.stage()
        value=usd.GetPrimAtPath(shot.camera).GetAttribute('focusDistance').Get(hou.frame())
        assert abs(value-distance)<1e-4,(distance,value)
    # Keyframed focus target must cook at the corresponding frame.
    for frame,distance in ((1,5.),(2,12.)):
        key=hou.Keyframe();key.setFrame(frame);key.setValue(-distance)
        focus.parm('tz').setKeyframe(key)
    for frame,distance in ((1,5.),(2,12.)):
        hou.setFrame(frame)
        value=wrangle.stage().GetPrimAtPath(shot.camera).GetAttribute('focusDistance').Get(frame)
        assert abs(value-distance)<1e-4,(frame,value)
    prior={n:n.isBypassed() for n in pipeline.groups(root)[shot.id,'camera_anim']}
    pipeline.set_enabled(root,shot.id,'camera_anim',False)
    assert all(n.isBypassed() for n in prior)
    pipeline.set_enabled(root,shot.id,'camera_anim',True)
    assert prior=={n:n.isBypassed() for n in prior}
    for suffix,schema in (('SPOT_LIGHT',UsdLux.SphereLight),('AREA_LIGHT',UsdLux.RectLight),
                           ('POINT_LIGHT',UsdLux.SphereLight)):
        light=h.tagged(root,'starter:lighting:'+suffix+':'+shot.id)
        light.bypass(False)
        prim=light.stage().GetPrimAtPath(light.parm('primpath').evalAsString())
        assert prim and prim.IsA(schema),suffix
        if suffix=='SPOT_LIGHT':
            assert prim.GetAttribute('inputs:shaping:cone:angle').IsValid()
        light.bypass(True)
    print('Native Base, light presets, autofocus animation and section restoration checks passed.')


if __name__=='__main__': run()
