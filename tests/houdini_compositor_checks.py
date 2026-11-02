"""Optional native COP2 parameter checks; not run in the build environment.

Run in Houdini 22 in a new HIP with empty /stage. No render or image cook.
"""
import hou
from dataclasses import replace
from soulshot import houdini as h,aovs,compositor
from soulshot.model import Project


def run():
    stage=hou.node('/stage')
    if stage is None or stage.children():raise RuntimeError('Use a new HIP with empty /stage.')
    root=h.create_project(Project('CompCheck','$HIP/renders',fps=hou.fps()))
    shot=h.load(root).shots[0]
    output=h.tagged(root,'comp_output:'+shot.id)
    compression=h.parameter(output,('vm_image_exr_compression','image_exr_compression'),('EXR Compression',))
    assert compression.evalAsString().casefold()=='dwab'
    aovs.apply(root,shot.id,{},True,True)
    beauty=h.tagged(root,'comp_input:'+shot.id)
    reader=h.tagged(root,'comp_crypto_input:'+shot.id)
    selector=h.tagged(root,'comp_crypto:'+shot.id)
    crypto=h.tagged(root,'crypto:'+shot.id)
    assert compositor.file_parm(reader).getReferencedParm()==crypto.parm('cryptopicture')
    assert selector.inputs()[0]==reader
    assert compositor.file_parm(beauty).getReferencedParm()==h.tagged(root,'render_native:'+shot.id).parm('picture')
    shot=replace(h.load(root).shot(shot.id),render_start=1011,render_end=1020)
    h.update_shot(root,shot)
    for node in (beauty,reader):
        for label,value in (('File Range Start',1011),('File Range Length',10),('Shift to Start at Frame',1011)):
            assert h.parameter(node,labels=(label,)).eval()==value
    before=set(h.tagged(root,'comp:'+shot.id).children())
    aovs.apply(root,shot.id,{},False,False)
    assert reader.isBypassed() and selector.isBypassed()
    aovs.apply(root,shot.id,{},True,False)
    assert set(h.tagged(root,'comp:'+shot.id).children())==before
    assert not reader.isBypassed() and not selector.isBypassed()
    print('Native compositor parameter checks passed. EXR loading, manifests and image cooks still require testing.')
    return root


if __name__=='__main__':run()
