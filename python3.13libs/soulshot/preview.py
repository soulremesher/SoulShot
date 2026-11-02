"""Native Vulkan Flipbook outputs and helpers for the existing PDG queue."""
import json
import re
from pathlib import Path
import hou
from . import houdini as h
from .model import shot_sort_key,slug
from . import preview_files as files

_saved_context={}


def optional(root,role):
    try:return h.tagged(root,role)
    except ValueError:return None


def ensure(root,shot):
    """Output-context ROPs live in one managed ROP network, never on LOP wires."""
    project=h._read(root)
    container=optional(root,'preview_outputs')
    if container is None:
        container=h.tag(h.node_of(h.network(root),('ropnet',),'PREVIEW_'+slug(project.name)),project,'preview_outputs')
        container.setComment('Houdini VK previews - independent of Karma')
    node=optional(root,'preview:'+shot.id)
    if node is None:
        node=h.tag(h.node_of(container,('flipbook',),slug(shot.name)+'_PREVIEW'),project,'preview:'+shot.id)
        node.setUserData('soulshot.preview_root',root.path())
        node.setUserData('soulshot.preview_shot',shot.id)
        for name,code in (('prerender','begin_render'),('postrender','end_render')):
            h.parameter(node,('l'+name,)).set('python')
            h.parameter(node,(name,)).set('from soulshot.preview import '+code+'\n'+code+'(hou.pwd())')
        h.parameter(node,('picture',)).set(project.preview_root+'/manual/'+shot.key+'.$F4.png')
        h.parameter(node,('mkpath',)).set(1)
        # This native ROP is Vulkan-only. No renderer/delegate fallback.
        h.parameter(node,('soho_viewport_menu',)).set(0)
    if node.userData('soulshot.preview_lighting_version')!='1':
        h.set_menu(h.parameter(node,('lighting',)),('Work Lights',))
        h.set_menu(h.parameter(node,('worklighttype',)),('Dome Light',))
        for name,value in (('domelightexposure',2),('worklightshadows',1),('ambocclusion',1),('useraytrace',0),('denoise',0)):
            h.parameter(node,(name,)).set(value)
        node.setUserData('soulshot.preview_lighting_version','1')
    if node.userData('soulshot.preview_exposure_version')!='1':
        h.parameter(node,('domelightexposure',)).set(2)
        node.setUserData('soulshot.preview_exposure_version','1')
    source=h.parameter(node,('opsource',))
    if source.evalAsString()!='lop':h.set_menu(source,('LOPs',))
    for name,value in (('loppath',h.tagged(root,'settings:'+shot.id).path()),('cameraprim',shot.camera)):
        parm=h.parameter(node,(name,))
        if parm.unexpandedString()!=value:parm.set(value)
    if (tuple(node.parmTuple('f').eval() or ())!=(shot.start,shot.end,1) or
            node.parm('trange').evalAsString() not in ('on','normal')):h.set_range(node,shot.start,shot.end)
    parm=h.parameter(node,('tres',))
    if parm.eval()!=1:parm.set(1)
    from .settings import resolve_shot_settings
    effective=resolve_shot_settings(project,shot)["karma"]
    resolution=tuple(effective["resolution"])
    if tuple(node.parmTuple('res').eval() or ())!=resolution:node.parmTuple('res').set(resolution)
    aspect=h.parameter(node,('aspect',))
    if aspect.eval()!=effective["pixel_aspect"]:aspect.set(effective["pixel_aspect"])
    return node


def organize(root):
    project=h._read(root)
    if not project.shots:return
    container=optional(root,'preview_outputs')
    if container is None:return
    for i,shot in enumerate(sorted(project.shots,key=shot_sort_key)):
        node=optional(root,'preview:'+shot.id)
        if node is not None:node.setPosition(hou.Vector2((i*4,0)))
    frame=h.network(root).findNetworkBox(root.name()+'__box_batch')
    if frame is not None:
        container.setPosition(frame.position()+hou.Vector2((frame.size()[0]+11,1)))
        from .theme import frame_color
        h.box(root,'box_preview','PREVIEWS',frame_color('preview'),[container])


def selected(project,ids=None):
    return sorted((s for s in project.shots if s.preview_enabled and (ids is None or s.id in ids)),key=shot_sort_key)


def validate(root,shots):
    from pxr import UsdGeom
    project=h.load(root);project.validate()
    if not shots:raise ValueError('No Preview-enabled shots in the current batch selection.')
    previous=hou.contextOption(project.option);frame=hou.frame();mode=hou.updateModeSetting()
    busy=h._busy;h._busy=True
    try:
        hou.setUpdateMode(hou.updateMode.AutoUpdate)
        for shot in shots:
            shot.validate();node=optional(root,'preview:'+shot.id)
            if node is None:raise ValueError(shot.name+': missing Flipbook ROP. Run Scene > Update.')
            if node.type().name().split('::')[0]!='flipbook':raise ValueError(node.path()+': expected a native Flipbook ROP.')
            source=hou.node(node.parm('loppath').evalAsString())
            if source is None or source!=h.tagged(root,'settings:'+shot.id):
                raise ValueError(shot.name+': preview LOP path does not target the shot output. Run Update.')
            if node.parm('cameraprim').evalAsString()!=shot.camera:
                raise ValueError(shot.name+': preview camera does not match the assigned shot camera. Run Update.')
            if tuple(node.parmTuple('f').eval() or ())!=(shot.start,shot.end,1):
                raise ValueError(shot.name+': preview frame range is outdated. Run Update.')
            hou.setContextOption(project.option,shot.id);hou.setFrame(shot.start)
            source.cook(force=True)
            stage=source.stage(use_last_cook_context_options=False)
            if stage is None or source.errors():raise ValueError(shot.name+': invalid Solaris stage: '+str(source.errors()))
            if not shot.camera or not UsdGeom.Camera.Get(stage,shot.camera):
                raise ValueError(shot.name+': missing camera prim '+shot.camera)
    finally:
        if previous is None:hou.removeContextOption(project.option)
        else:hou.setContextOption(project.option,previous)
        hou.setFrame(frame);hou.setUpdateMode(mode)
        h._busy=busy


def begin_render(node):
    root=hou.node(node.userData('soulshot.preview_root') or '')
    if root is None:raise hou.NodeError('SoulShot preview project is missing.')
    project=h.load(root);sid=node.userData('soulshot.preview_shot')
    manifest=node.userData('soulshot.preview_manifest')
    if manifest:
        path=node.userData('soulshot.preview_manifest_resolved') or hou.expandString(manifest)
        data=files.load(path)
        for name,value in data.get('path_variables',{}).items():hou.putenv(name,value)
        if data['status']=='complete' or Path(data['output']).exists():
            raise hou.NodeError('Completed preview version is protected. Submit a new Preview run.')
        files.mark(path,'rendering',current_shot=project.shot(sid).name)
    _saved_context[node.path()]=(project.option,hou.contextOption(project.option))
    busy=h._busy;h._busy=True
    try:hou.setContextOption(project.option,sid)
    finally:h._busy=busy


def end_render(node):
    saved=_saved_context.pop(node.path(),None)
    if saved:
        option,value=saved
        busy=h._busy;h._busy=True
        try:
            if value is None:hou.removeContextOption(option)
            else:hou.setContextOption(option,value)
        finally:h._busy=busy


def prepare(root,ids):
    project=h.load(root);shots=selected(project,ids)
    validate(root,shots)
    ffmpeg=files.find_ffmpeg(hou.getenv('HFS') or '')
    files.encoder(ffmpeg)
    manifest=files.reserve(hou.expandString(project.preview_root),project,shots,ffmpeg)
    raw=project.preview_root+'/'+manifest.parent.name+'/manifest.json'
    variables={}
    for match in re.finditer(r'\$([A-Za-z_][A-Za-z0-9_]*)|\$\{([A-Za-z_][A-Za-z0-9_]*)\}',project.preview_root):
        name=match[1] or match[2]
        if name!='HIP' and hou.getenv(name) is not None:variables[name]=hou.getenv(name)
    data=files.load(manifest);data['path_variables']=variables;files.write_json(manifest,data)
    for shot in shots:
        node=h.tagged(root,'preview:'+shot.id)
        node.parm('picture').set(project.preview_root+'/'+manifest.parent.name+'/frames/'+shot.key+'/$F4.png')
        node.setUserData('soulshot.preview_manifest',raw)
        node.setUserData('soulshot.preview_manifest_resolved',str(manifest))
    return shots,manifest


def assembly_script(manifest):
    if manifest is None:return "raise RuntimeError('Submit the preview through SoulShot Batch > Submit to reserve its output version.')\n"
    return ('from soulshot.preview_files import assemble\n'
            'output=assemble('+repr(str(manifest))+')\n'
            'work_item.addOutputFile(output,"file/video",0)\n')
