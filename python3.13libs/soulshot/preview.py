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


def _set_parm(parm, value):
    try:parm.set(value, follow_parm_reference=False)
    except TypeError:parm.set(value)


def ensure(root,shot,legacy_project=None):
    """Output-context ROPs live in one managed ROP network, never on LOP wires."""
    from .render_pipeline import raw
    project=h._read(root)
    container=optional(root,'preview_outputs')
    created_container=False;created_node=False;node=None
    if container is None:
        container=h.tag(h.node_of(h.network(root),('ropnet',),'PREVIEW_'+slug(project.name)),project,'preview_outputs')
        container.setComment('Houdini VK previews - independent of Karma')
        created_container=True
    try:
        node=optional(root,'preview:'+shot.id)
        manual_pic=project.preview_root+'/manual/'+shot.key+'.$F4.png'
        if node is None:
            node=h.tag(h.node_of(container,('flipbook',),slug(shot.name)+'_PREVIEW'),project,'preview:'+shot.id)
            created_node=True
            for name,code in (('prerender','begin_render'),('postrender','end_render')):
                h.parameter(node,('l'+name,)).set('python')
                h.parameter(node,(name,)).set('from soulshot.preview import '+code+'\n'+code+'(hou.pwd())')
            h.parameter(node,('picture',)).set(manual_pic)
            node.setUserData('soulshot.preview_manual_picture',manual_pic)
            h.parameter(node,('mkpath',)).set(1)
            # This native ROP is Vulkan-only. No renderer/delegate fallback.
            h.parameter(node,('soho_viewport_menu',)).set(0)
        else:
            pic_parm=h.parameter(node,('picture',))
            current=raw(pic_parm)
            recorded=node.userData('soulshot.preview_manual_picture')
            legacy_pics={p for p in (recorded,) if p}
            if legacy_project is not None:
                legacy_shot=legacy_project.find_shot(shot.id)
                if legacy_shot is not None:
                    legacy_pics.add(legacy_project.preview_root+'/manual/'+legacy_shot.key+'.$F4.png')
            if not node.userData('soulshot.preview_manifest') and (not current or current in legacy_pics) and current!=manual_pic:
                _set_parm(pic_parm,manual_pic)
            if node.userData('soulshot.preview_manual_picture')!=manual_pic:
                node.setUserData('soulshot.preview_manual_picture',manual_pic)
        if node.userData('soulshot.preview_root')!=root.path():
            node.setUserData('soulshot.preview_root',root.path())
        if node.userData('soulshot.preview_shot')!=shot.id:
            node.setUserData('soulshot.preview_shot',shot.id)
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
            if raw(parm)!=value:_set_parm(parm,value)
        frames=node.parmTuple('f');trange=node.parm('trange')
        if frames is None or trange is None or tuple(frames.eval() or ())!=(shot.start,shot.end,1) or trange.evalAsString() not in ('on','normal'):
            h.set_range(node,shot.start,shot.end)
        parm=h.parameter(node,('tres',))
        if parm.eval()!=1:_set_parm(parm,1)
        from .settings import resolve_shot_settings
        effective=resolve_shot_settings(project,shot)["karma"]
        resolution=tuple(effective["resolution"])
        res=node.parmTuple('res')
        if res is None:raise h.CompatibilityError(node.path()+': missing resolution tuple')
        if tuple(res.eval() or ())!=resolution or (hasattr(res,'__iter__') and any(getattr(p,'keyframes',lambda:())() for p in res)):
            res.deleteAllKeyframes()
            res.set(resolution)
        aspect=h.parameter(node,('aspect',))
        if aspect.eval()!=effective["pixel_aspect"]:_set_parm(aspect,effective["pixel_aspect"])
        return node
    except Exception:
        if created_node and node is not None:
            try:node.destroy()
            except Exception:pass
        if created_container and container is not None:
            try:container.destroy()
            except Exception:pass
        if created_node or created_container:
            for scope in h._role_scopes.values():
                roles=scope.get('roles')
                if roles:
                    for key in [k for k,v in roles.items() if v in (node,container) or getattr(v,'destroyed',False)]:
                        roles.pop(key,None)
            h._node_cache.clear()
        raise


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
    from pxr import UsdGeom, Sdf
    project=h.load(root);project.validate()
    if not shots:raise ValueError('No Preview-enabled shots in the current batch selection.')
    previous=hou.contextOption(project.option);frame=hou.frame()
    mode=hou.updateModeSetting() if hasattr(hou,'updateModeSetting') else None
    busy=h._busy;h._busy=True
    try:
        if mode is not None:hou.setUpdateMode(hou.updateMode.AutoUpdate)
        for shot in shots:
            shot.validate();node=optional(root,'preview:'+shot.id)
            if node is None:raise ValueError(shot.name+': missing Flipbook ROP. Run Scene > Update.')
            if node.type().name().split('::')[0]!='flipbook':raise ValueError(node.path()+': expected a native Flipbook ROP.')
            loppath=node.parm('loppath');cameraprim=node.parm('cameraprim')
            frames=node.parmTuple('f');trange=node.parm('trange')
            if loppath is None or cameraprim is None or frames is None or trange is None:
                raise ValueError(shot.name+': incomplete Flipbook ROP parameters. Run Scene > Update.')
            source=hou.node(loppath.evalAsString())
            if source is None or source!=h.tagged(root,'settings:'+shot.id):
                raise ValueError(shot.name+': preview LOP path does not target the shot output. Run Update.')
            if cameraprim.evalAsString()!=shot.camera:
                raise ValueError(shot.name+': preview camera does not match the assigned shot camera. Run Update.')
            if trange.evalAsString() not in ('on','normal') or tuple(frames.eval() or ())!=(shot.start,shot.end,1):
                raise ValueError(shot.name+': preview frame range is outdated. Run Update.')
            if not shot.camera or not Sdf.Path.IsValidPathString(shot.camera):
                raise ValueError(shot.name+': invalid camera prim path '+(shot.camera or '(empty)'))
            hou.setContextOption(project.option,shot.id);hou.setFrame(shot.start)
            source.cook(force=True)
            stage=source.stage(use_last_cook_context_options=False)
            if stage is None or source.errors():raise ValueError(shot.name+': invalid Solaris stage: '+str(source.errors()))
            if not UsdGeom.Camera.Get(stage,shot.camera):
                raise ValueError(shot.name+': missing camera prim '+shot.camera)
    finally:
        if previous is None:
            try:hou.removeContextOption(project.option)
            except Exception:pass
        else:hou.setContextOption(project.option,previous)
        hou.setFrame(frame)
        if mode is not None:hou.setUpdateMode(mode)
        h._busy=busy


def begin_render(node):
    root=hou.node(node.userData('soulshot.preview_root') or '')
    if root is None:
        try:root=h.project_root(node)
        except Exception:root=None
    if root is None:raise hou.NodeError('SoulShot preview project is missing.')
    project=h.load(root);sid=node.userData('soulshot.preview_shot')
    shot=project.find_shot(sid)
    if shot is None:raise hou.NodeError('SoulShot preview shot is missing.')
    manifest=node.userData('soulshot.preview_manifest')
    if manifest:
        expanded=hou.expandString(manifest)
        resolved=node.userData('soulshot.preview_manifest_resolved')
        path=expanded if (expanded and '$' not in expanded and Path(expanded).is_file()) else (resolved or expanded)
        data=files.load(path)
        for name,value in data.get('path_variables',{}).items():hou.putenv(name,value)
        if data['status']=='complete' or Path(data['output']).exists():
            raise hou.NodeError('Completed preview version is protected. Submit a new Preview run.')
        files.mark(path,'rendering',current_shot=shot.name)
    _saved_context[node.path()]=(project.option,hou.contextOption(project.option))
    busy=h._busy;h._busy=True
    try:hou.setContextOption(project.option,sid)
    except Exception:
        _saved_context.pop(node.path(),None)
        raise
    finally:h._busy=busy


def end_render(node):
    saved=_saved_context.pop(node.path(),None)
    if saved:
        option,value=saved
        busy=h._busy;h._busy=True
        try:
            if value is None:
                try:hou.removeContextOption(option)
                except Exception:pass
            else:hou.setContextOption(option,value)
        finally:h._busy=busy


def prepare(root,ids):
    from . import render_versions
    project=h.load(root);shots=selected(project,ids)
    validate(root,shots)
    ffmpeg=files.find_ffmpeg(hou.getenv('HFS') or '')
    files.encoder(ffmpeg)
    def frame_stem(frame):
        try:return Path(render_versions.expand('$F4.png',frame)).stem
        except Exception:return f'{frame:04d}'
    manifest=files.reserve(hou.expandString(project.preview_root),project,shots,ffmpeg,frame_stem=frame_stem)
    raw_manifest=project.preview_root+'/'+manifest.parent.name+'/manifest.json'
    variables={}
    for match in re.finditer(r'\$([A-Za-z_][A-Za-z0-9_]*)|\$\{([A-Za-z_][A-Za-z0-9_]*)\}',project.preview_root):
        name=match[1] or match[2]
        if name!='HIP' and hou.getenv(name) is not None:variables[name]=hou.getenv(name)
    data=files.load(manifest);data['path_variables']=variables;files.write_json(manifest,data)
    saved_rops=[]
    try:
        for shot in shots:
            node=h.tagged(root,'preview:'+shot.id)
            pic=h.parameter(node,('picture',))
            saved_rops.append((node,pic,pic.unexpandedString(),node.userData('soulshot.preview_manifest'),node.userData('soulshot.preview_manifest_resolved')))
            pic.set(project.preview_root+'/'+manifest.parent.name+'/frames/'+shot.key+'/$F4.png',follow_parm_reference=False)
            node.setUserData('soulshot.preview_manifest',raw_manifest)
            node.setUserData('soulshot.preview_manifest_resolved',str(manifest))
    except Exception as exc:
        for node,pic,old_pic,old_manifest,old_resolved in reversed(saved_rops):
            try:pic.set(old_pic,follow_parm_reference=False)
            except Exception:pass
            for key,val in (('soulshot.preview_manifest',old_manifest),('soulshot.preview_manifest_resolved',old_resolved)):
                try:
                    if val is None:node.destroyUserData(key)
                    else:node.setUserData(key,val)
                except Exception:pass
        try:files.mark(manifest,'failed',error=str(exc))
        except Exception:pass
        raise
    return shots,manifest


def assembly_script(manifest):
    if manifest is None:return "raise RuntimeError('Submit the preview through SoulShot Batch > Submit to reserve its output version.')\n"
    return ('from soulshot.preview_files import assemble\n'
            'output=assemble('+repr(str(manifest))+')\n'
            'work_item.addOutputFile(output,"file/video",0)\n')
