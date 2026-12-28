"""Optional native Vulkan render test. Run only in a fresh, saved test HIP.
Creates a test scene and writes versioned outputs under $HIP/preview_test.
"""
import tempfile
import hou
from dataclasses import replace
from soulshot import houdini as h
from soulshot.model import Project,Shot
from soulshot import preview,batch
assert not h.projects(), 'Use an empty test HIP'
_tmp = tempfile.mkdtemp(prefix='soulshot_preview_check_')
root=h.create_project(Project('Preview_Test',_tmp,width=64,height=64))
shot=h.load(root).shots[0]
h.update_shot(root,replace(shot,start=1001,duration=2))
shot=h.load(root).shots[0]
other=Shot(name='Shot_01_B',start=1002,duration=3);h.add_shot(root,other)
other=h.load(root).shot(other.id)
preview.validate(root,[shot,other])
final=batch.rebuild(root,None,'preview',snapshot=hou.hipFile.path())
print('PREVIEW FINAL',final.path(),final.parm('script').evalAsString(),flush=True)
for item in h.tagged(root,'topnet').children():
 print(item.name(),[n.name() if n else None for n in item.inputs()],flush=True)
rop=h.tagged(root,'preview:'+shot.id)
print('RENDER VK',rop.path(),rop.parm('picture').unexpandedString(),flush=True)
rop.render()
print('NATIVE VK FIRST SHOT PASSED',flush=True)
h.tagged(root,'preview:'+other.id).render()
print('NATIVE VK SECOND SHOT PASSED',flush=True)
from soulshot import preview_files
movie=preview_files.assemble(final.userData('soulshot.preview_manifest'))
print('NATIVE PREVIEW MOVIE',movie,flush=True)
