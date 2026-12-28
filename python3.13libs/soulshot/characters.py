"""Central USD registry; independent shot references and retained animation layers."""
from contextlib import contextmanager
import hou
from .theme import frame_color as section_color
from . import houdini as h, pipeline
from .graph import optional

def source_role(cid):return 'character_source:'+cid+':registry'
def reference_role(cid,sid):return 'char_reference:'+cid+':'+sid
def animation_role(cid,sid):return 'char_animation:'+cid+':'+sid

def file_parm(node):
    return h.parameter(node,('filepath1','filepattern1','filepath','filepattern'),('File','File Pattern'))

def reference_prim(node):
    return h.parameter(node,('primpath1','primpath'),('Primitive Path',))

def prepare_file(node,kind):
    count=h.parameter(node,('num_files',),required=False)
    if count is not None:count.set(1)
    from .render_pipeline import choose
    if kind=='reference':
        # H22 Reference 2.0 stores each file entry in its own multiparm.
        # The top-level reftype controls wired inputs, not file entries.
        parm=h.parameter(node,('reftype1','reftype'))
        choose(parm,('file',),('Reference File','Reference Files','Reference Inputs'))
    else:
        choose(h.parameter(node,('sublayertype',)),('filesandinputs',),('Sublayer Files and Inputs',))
    return file_parm(node)

@contextmanager
def mutation(root,title):
    data=root.userData(h.DATA);nodes=set(h.network(root).children());parms=[]
    before={n:(n.inputs(),n.name(),n.position(),n.isBypassed() if hasattr(n,'isBypassed') else None,
               n.userData(pipeline.SNAPSHOT),n.userData('soulshot.character_detached')) for n in nodes}
    with hou.undos.group(title):
        try:yield parms
        except Exception:
            root.setUserData(h.DATA,data)
            for parm,value in reversed(parms):parm.set(value)
            for node,(wires,name,pos,bypass,snapshot,detached) in before.items():
                for index in range(max(len(node.inputs()),len(wires))):node.setInput(index,wires[index] if index<len(wires) else None)
            for node in reversed(h.network(root).children()):
                if node not in nodes:
                    try:node.destroy()
                    except hou.ObjectWasDeleted:pass
            for node,(wires,name,pos,bypass,snapshot,detached) in before.items():
                node.setName(name,unique_name=True);node.setPosition(pos)
                if bypass is not None:node.bypass(bypass)
                for key,value in ((pipeline.SNAPSHOT,snapshot),('soulshot.character_detached',detached)):
                    if value is None:
                        if node.userData(key) is not None:node.destroyUserData(key)
                    else:node.setUserData(key,value)
            h._node_cache.clear()
            try:
                from . import obj_workspace
                obj_workspace.sync(root, do_organize=False)
            except Exception:
                pass
            raise

def ensure_source(root,character):
    node=optional(root,source_role(character.id))
    if node is None:
        node=h.make(root,root,('reference::2.0','reference'),'CHAR_'+h.slug(character.name),source_role(character.id))
        prepare_file(node,'reference').set(character.path)
        reference_prim(node).set('/Characters/'+character.key)
    return node

def detach(node,disabled):
    if node is None:return
    key='soulshot.character_detached';saved=node.userData(key)
    if disabled:
        if saved is None:node.setUserData(key,'1' if pipeline.prior_bypass(node) else '0')
        pipeline.set_bypass(node,True)
    elif saved is not None:
        pipeline.set_bypass(node,saved=='1');node.destroyUserData(key)

def sync_shot(root,shot):
    for character in h._read(root).characters:
        ref=optional(root,reference_role(character.id,shot.id));anim=optional(root,animation_role(character.id,shot.id))
        if character.id not in shot.characters:
            detach(ref,True);detach(anim,True);continue
        source=ensure_source(root,character);merge=optional(root,'char_merge:'+shot.id)
        if merge is None:
            end=optional(root,'inherit:layout:local:'+shot.id) or h.tagged(root,'terminal:layout:'+shot.id)
            merge=h.make(root,root,('merge',),h.slug(shot.name)+'_CHARACTERS','char_merge:'+shot.id,end.inputs()[0] if end.inputs() else None)
            merge.setPosition(end.position()+hou.Vector2((0,1.25)));end.setInput(0,merge)
        if ref is None:
            ref=h.make(root,root,('reference::2.0','reference'),h.slug(shot.name)+'_'+h.slug(character.name)+'_REFERENCE',reference_role(character.id,shot.id))
            prepare_file(ref,'reference').set(file_parm(source))
            reference_prim(ref).set('/Characters/'+character.key)
            ref.setPosition(merge.position()+hou.Vector2((3*len(merge.inputs()),2.5)))
            merge.setInput(len(merge.inputs()),ref)
        if anim is None:
            from .animation import ensure
            end=ensure(root,shot) or h.tagged(root,'terminal:camera_anim:'+shot.id)
            anim=h.make(root,root,('sublayer',),h.slug(shot.name)+'_'+h.slug(character.name)+'_ANIMATION',animation_role(character.id,shot.id),end.inputs()[0] if end.inputs() else None)
            prepare_file(anim,'sublayer').set('');anim.bypass(True)
            anim.setPosition(end.position()+hou.Vector2((0,1.25)));end.setInput(0,anim)
        detach(ref,False);detach(anim,False)

@h.construction
def upsert(root,character):
    from dataclasses import replace
    from . import batch
    from .paths import automatic_alias,variable_roots
    batch.assert_idle(optional(root,'topnet'))
    roots=variable_roots()
    character=replace(character,path=automatic_alias(character.path,roots),rig_path=automatic_alias(character.rig_path,roots))
    project=h.load(root);existing=next((c for c in project.characters if c.id==character.id),None)
    if existing is None:project.characters.append(character)
    else:project.characters[project.characters.index(existing)]=character
    project.validate()
    with mutation(root,'Soul Shot character') as parms:
        h.save(root,project);node=ensure_source(root,character)
        if existing is not None and existing.path!=character.path:
            parm=file_parm(node);parms.append((parm,parm.unexpandedString()));parm.set(character.path)
        node.setName('CHAR_'+h.slug(character.name),unique_name=True)
        if existing is not None and existing.name!=character.name:
            for shot in project.shots:
                for role,suffix in ((reference_role(character.id,shot.id),'REFERENCE'),(animation_role(character.id,shot.id),'ANIMATION')):
                    child=optional(root,role)
                    if child is not None:child.setName(h.slug(shot.name)+'_'+h.slug(character.name)+'_'+suffix,unique_name=True)
        organize(root)
        from . import obj_workspace
        obj_workspace.sync(root)
    return character.id

@h.construction
def assign(root,shot_id,character_id,value,sync_workspace=True):
    if type(value) is not bool:raise ValueError('Invalid character selection.')
    project=h.load(root);shot=project.shot(shot_id)
    if character_id not in {c.id for c in project.characters}:raise ValueError('Unknown character.')
    if (character_id in shot.characters)==value:return
    from . import batch
    batch.assert_idle(h.tagged(root,'topnet'))
    with mutation(root,'Soul Shot character assignment'):
        if value:shot.characters.append(character_id)
        else:shot.characters.remove(character_id)
        h.save(root,project);sync_shot(root,shot)
        if sync_workspace:
            from . import obj_workspace
            obj_workspace.sync(root,do_organize=False)
            h.organize(root)

@h.construction
def remove(root,character_id):
    project=h.load(root);character=next((c for c in project.characters if c.id==character_id),None)
    if character is None:raise ValueError('Unknown character.')
    from . import batch
    batch.assert_idle(h.tagged(root,'topnet'))
    with mutation(root,'Remove Soul Shot character'):
        for shot in project.shots:
            shot.characters=[v for v in shot.characters if v!=character_id]
            detach(optional(root,reference_role(character_id,shot.id)),True)
            detach(optional(root,animation_role(character_id,shot.id)),True)
        source=optional(root,source_role(character_id))
        if source is not None:pipeline.set_bypass(source,True)
        project.characters.remove(character);h.save(root,project);organize(root)
        from . import obj_workspace
        obj_workspace.sync(root)

def organize(root):
    owner=h._read(root).id
    nodes=[n for n in h.network(root).children() if n.userData(h.OWNER)==owner and (n.userData(h.ROLE) or '').startswith('character_source:')]
    if not nodes:return
    frames=[f for f in h.network(root).networkBoxes() if f.name().startswith(root.name()+'__box_base_')]
    axis=root.position()[0]+.5
    top=max((f.position()[1]+f.size()[1] for f in frames),default=root.position()[1]+15)
    columns=min(3,len(nodes))
    cell=max(4,max(n.size()[0] for n in nodes)+2)
    row=max(3,max(n.size()[1] for n in nodes)+2)
    ordered=sorted(nodes,key=lambda n:n.name())
    total_w=(columns-1)*cell+max(n.size()[0] for n in nodes)
    rows_count=(len(ordered)+columns-1)//columns
    origin_x=axis-total_w/2
    origin_y=top+4+row*(rows_count-1)+1.0
    for index,node in enumerate(ordered):
        node.setPosition(hou.Vector2((origin_x+cell*(index%columns),origin_y-row*(index//columns))))
    h.box(root,'box_characters','CHARACTERS',section_color('camera_anim'),nodes)
    box_name=(root.name()+'__box_characters') if h.is_flat(root) else 'box_characters'
    frame=h.network(root).findNetworkBox(box_name)
    if frame is None:return
    dx=axis-(frame.position()[0]+frame.size()[0]/2)
    dy=(top+4)-frame.position()[1]
    if abs(dx)>0.001 or abs(dy)>0.001:
        delta=hou.Vector2((dx,dy))
        for node in nodes:node.setPosition(node.position()+delta)
        h.box(root,'box_characters','CHARACTERS',section_color('camera_anim'),nodes)


def path_edited(root,node,new_path):
    role=node.userData(h.ROLE) or ''
    if not role.startswith('character_source:'):return
    project=h.load(root);cid=role.split(':')[1]
    for c in project.characters:
        if c.id==cid:c.path=new_path;h.save(root,project);return
