"""Shot camera mirrors and artist-owned animation workspaces in OBJ."""
import json
import hou
from . import houdini as h
from .model import slug,shot_sort_key
from .pipeline import color


def owned(root):
    obj=hou.node('/obj')
    owner=h._read(root).id
    return [n for n in obj.children() if n.userData(h.OWNER)==owner] if obj else []


def sync_rigs(project,shot,animation,warnings):
    """Seed assigned rigs without rebuilding or wiring the artist's SOP graph."""
    from .dependencies import writable
    roles={}
    for node in animation.children():
        if node.userData(h.OWNER)!=project.id:continue
        role=node.userData(h.ROLE) or ''
        if role.startswith('obj_rig:'):
            if role in roles:
                warnings.append(animation.path()+': duplicate rig identity; rig imports preserved unchanged.')
                return
            roles[role]=node
    for character in project.characters:
        if character.id not in shot.characters or not character.rig_path.strip():continue
        role='obj_rig:'+character.id+':'+shot.id
        node=roles.get(role);created=False
        try:
            if node is None:
                occupied=animation.children()
                node=h.node_of(animation,('file',),'RIG_'+slug(character.name));created=True
                # Configure before tagging it as a complete managed rig import.
                node.parm('file').set(character.rig_path)
                if occupied:
                    x=max(n.position()[0]+max(n.size()[0],len(n.name())*.15) for n in occupied)+2
                    y=max(n.position()[1] for n in occupied)
                    node.setPosition(hou.Vector2((x,y)))
                    # A new input must not steal an established animation output.
                    node.setDisplayFlag(False);node.setRenderFlag(False)
                else:node.setPosition(hou.Vector2((0,0)))
                h.tag(node,project,role)
                node.setUserData('soulshot.rig_path',character.rig_path)
                node.setUserData('soulshot.rig_name','RIG_'+slug(character.name))
                roles[role]=node
            elif node.type().name().split('::')[0]!='file':
                warnings.append(node.path()+': rig node type changed; preserved unchanged.')
                continue
            else:
                parm=node.parm('file');raw=parm.unexpandedString()
                if raw!=character.rig_path:
                    allowed,reason=writable(parm)
                    if raw!=node.userData('soulshot.rig_path') or not allowed:
                        warnings.append(node.path()+': customized rig path preserved'+(' ('+reason+')' if reason else '')+'.')
                    else:
                        parm.set(character.rig_path)
                        node.setUserData('soulshot.rig_path',character.rig_path)
            name='RIG_'+slug(character.name)
            if node.userData('soulshot.rig_name')!=name:
                if node.name()!=name:node.setName(name,unique_name=True)
                node.setUserData('soulshot.rig_name',name)
        except Exception as exc:
            if created and node is not None:node.destroy()
            warnings.append(shot.name+' / '+character.name+': rig import could not be synchronized: '+str(exc))


def camera_for_shot(root,shot_id):
    """Resolve by immutable identity, repairing only managed camera source paths."""
    project=h._read(root);shot=project.shot(shot_id)
    if shot.obj_camera:
        cam=hou.node(shot.obj_camera)
        if cam is not None:return cam
    obj=hou.node('/obj')
    if obj is None:raise ValueError('OBJ context is unavailable for the shot camera.')
    matches=[n for n in owned(root) if n.userData(h.ROLE)=='obj_mirror:'+shot.id]
    if len(matches)>1:raise ValueError(shot.name+': duplicate managed OBJ cameras; camera selection cancelled.')
    if matches and shot.obj_camera:
        return matches[0]
    source=h.tagged(root,'terminal:camera_anim:'+shot.id)
    created=not matches
    if matches:
        node=matches[0]
        if node.type().name().split('::')[0]!='lopimportcam':
            raise ValueError(node.path()+': managed camera type changed; camera selection cancelled.')
    else:
        node=h.tag(h.node_of(obj,('lopimportcam',),slug(shot.name)),project,'obj_mirror:'+shot.id)
    for name,value in (('loppath',source.path()),('primpath',shot.camera)):
        parm=node.parm(name)
        if parm.rawValue()!=value:parm.set(value,follow_parm_reference=False)
    if created:
        organize(root)
        if project.active:show_shot(root,project.active)
    return node


def sync(root):
    obj=hou.node('/obj')
    if obj is None:return  # Standalone graph tests have no Object context.
    project=h._read(root);nodes=owned(root)
    roles={}
    for node in nodes:
        role=node.userData(h.ROLE)
        if role in roles:raise ValueError('Duplicate SoulShot OBJ identity: '+str(role))
        roles[role]=node
    ids={s.id for s in project.shots}
    for node in nodes:
        role=node.userData(h.ROLE) or ''
        if role.startswith('obj_mirror:') and role.split(':')[-1] not in ids:node.destroy()
        elif role.startswith(('obj_animation:','obj_scene:')) and role.split(':')[-1] not in ids:
            node.setComment('SoulShot: shot removed. Animation preserved for manual recovery.')
    warnings=[]
    for shot in sorted(project.shots,key=shot_sort_key):
        role='obj_mirror:'+shot.id;node=roles.get(role)
        if shot.obj_camera:
            obj_cam=hou.node(shot.obj_camera)
            if obj_cam is not None:
                if node is not None and node!=obj_cam:
                    node.destroy();node=None
                expected=slug(shot.name)
                if obj_cam.name()!=expected:
                    obj_cam.setName(expected,unique_name=True)
                    shot.obj_camera=obj_cam.path()
                h.tag(obj_cam,project,role)
                roles[role]=obj_cam
            else:warnings.append(shot.name+': assigned OBJ camera missing; camera import cancelled.')
        else:
            if node is not None and node.type().name().split('::')[0]!='lopimportcam':
                node.destroyUserData(h.ROLE);node.destroyUserData(h.OWNER);node=None
            try:source=h.tagged(root,'terminal:camera_anim:'+shot.id)
            except ValueError:
                warnings.append(shot.name+': camera section output missing; use Update to repair its boundary.')
                continue
            if node is None:
                node=h.tag(h.node_of(obj,('lopimportcam',),slug(shot.name)),project,role)
                roles[role]=node
            elif node.type().name().split('::')[0]!='lopimportcam':
                warnings.append(node.path()+': managed camera type was changed; preserved unchanged.')
                continue
            if node.name()!=slug(shot.name):node.setName(slug(shot.name),unique_name=True)
            # Local section OUT includes the camera, imported OBJ source and focus
            # opinions, regardless of the active shot switch farther downstream.
            for name,value in (('loppath',source.path()),('primpath',shot.camera)):
                parm=node.parm(name)
                if parm.rawValue()!=value:parm.set(value,follow_parm_reference=False)
        role='obj_animation:'+shot.id;animation=roles.get(role)
        if animation is None and shot.characters:
            animation=h.tag(obj.createNode('geo',node_name='Animation_'+slug(shot.name).removeprefix('Shot_'),
                                             run_init_scripts=False),project,role)
        if animation is not None:
            name='Animation_'+slug(shot.name).removeprefix('Shot_')
            if animation.name()!=name:animation.setName(name,unique_name=True)
            if animation.type().name().split('::')[0]=='geo':
                sync_rigs(project,shot,animation,warnings)
            else:warnings.append(animation.path()+': animation container type changed; rig imports preserved.')
        role='obj_scene:'+shot.id;scene=roles.get(role)
        if scene is None and animation is not None:
            scene=obj.createNode('geo',node_name='Scene_'+slug(shot.name).removeprefix('Shot_'),run_init_scripts=False)
            try:
                importer=h.node_of(scene,('lopimport',),'IMPORT_SCENE')
                h.set_menu(h.parameter(importer,('timesample',)),('Static',))
                output=h.node_of(scene,('null',),'OUT')
                output.setInput(0,importer)
                importer.setPosition(hou.Vector2((0,0)))
                output.setPosition(hou.Vector2((0,-2)))
                output.setDisplayFlag(True);output.setRenderFlag(True)
                h.tag(scene,project,role)
            except Exception:
                # This is still a new, unconfigured scaffold; no artist work exists.
                scene.destroy();raise
        if scene is not None:
            name='Scene_'+slug(shot.name).removeprefix('Shot_')
            if scene.name()!=name:scene.setName(name,unique_name=True)
    organize(root)
    if project.active:show_shot(root,project.active)
    root.setUserData('soulshot.obj_warnings','\n'.join(warnings))


def show_shot(root,shot_id):
    """Viewport display flags only; never change SOP flags, bypass or render flags."""
    for node in owned(root):
        role=node.userData(h.ROLE) or ''
        if role.startswith(('obj_mirror:','obj_scene:','obj_animation:')):
            visible=role.rsplit(':',1)[-1]==shot_id
            current=node.isDisplayFlagSet() if hasattr(node,'isDisplayFlagSet') else False
            if current!=visible and hasattr(node,'setDisplayFlag'):node.setDisplayFlag(visible)


def organize(root):
    obj=hou.node('/obj');project=h._read(root)
    nodes=owned(root)
    if not nodes:return
    name=root.userData('soulshot.obj_box')
    frame=obj.findNetworkBox(name) if name else None
    if frame is None:
        frame=obj.createNetworkBox('SoulShot_Cameras_Animation_'+project.id)
        root.setUserData('soulshot.obj_box',frame.name())
    frame.setComment('SoulShot Cameras & Animation')
    source=h.network(root).findNetworkBox(root.name()+'__box_camera_anim')
    src_col = source.color() if (source is not None and callable(source.color)) else (source.color if source is not None else None)
    frame.setColor(src_col if src_col is not None else hou.Color(color('camera_anim')))
    origin=root.userData('soulshot.obj_origin')
    if origin is None:
        x=max((n.position()[0]+n.size()[0] for n in obj.children() if n not in nodes),default=-4)+4
        origin=json.dumps([x,0]);root.setUserData('soulshot.obj_origin',origin)
    x,y=json.loads(origin)
    frame.setAutoFit(False)
    for n in tuple(frame.items()):frame.removeItem(n)
    roles={n.userData(h.ROLE):n for n in nodes}
    active=[]
    for i,shot in enumerate(sorted(project.shots,key=shot_sort_key)):
        for row,key in enumerate(('obj_mirror:','obj_animation:','obj_scene:')):
            node=roles.get(key+shot.id)
            if node is not None:
                node.setPosition(hou.Vector2((x+i*5,y-row*3)));active.append(node)
    # Retired animation workspaces stay visible; never clear or remove them.
    retired=[n for n in nodes if n not in active and (n.userData(h.ROLE) or '').startswith(('obj_animation:','obj_scene:'))]
    for i,node in enumerate(retired):node.setPosition(hou.Vector2((x+i*5,y-10)));active.append(node)
    if active:
        lo=hou.Vector2((min(n.position()[0] for n in active)-2,min(n.position()[1] for n in active)-1))
        hi=hou.Vector2((max(n.position()[0]+max(n.size()[0],len(n.name())*.15) for n in active)+2,max(n.position()[1]+n.size()[1] for n in active)+2))
        frame.setBounds(hou.BoundingRect(lo,hi))
        for node in active:frame.addItem(node)


def retire(root):
    """Remove managed view mirrors; retain all artist animation workspaces."""
    for node in owned(root):
        role=node.userData(h.ROLE) or ''
        if role.startswith('obj_mirror:'):
            if node.type().name().split('::')[0]=='lopimportcam':
                node.destroy()
            else:
                node.destroyUserData(h.ROLE)
                node.destroyUserData(h.OWNER)
        elif role.startswith(('obj_animation:','obj_scene:')):
            node.setComment('SoulShot project removed. Animation preserved for manual recovery.')
