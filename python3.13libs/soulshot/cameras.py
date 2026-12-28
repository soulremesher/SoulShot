"""Optional native Scene Import for animated OBJ cameras; no USD cook in UI."""
import hou
from . import houdini as h


def validate_source(path):
    if not path:
        return None
    node=hou.node(path)
    if (node is None or not path.startswith('/obj/') or
            node.type().category()!=hou.objNodeTypeCategory() or
            node.parm('focal') is None or node.parm('aperture') is None):
        raise ValueError('Select an existing OBJ camera under /obj.')
    if 'lopimport' in node.type().name().lower():
        raise ValueError('Choose the original OBJ camera, not a camera imported back from Solaris.')
    return node


def _clear_mirrors(owner, shot_id, keep=None):
    obj = hou.node('/obj')
    if obj is None:
        return
    try:
        candidates = obj.allSubChildren(recurse_in_locked_nodes=False)
    except TypeError:
        candidates = obj.allSubChildren()
    target_role = 'obj_mirror:' + shot_id
    for n in candidates:
        if n == keep:
            continue
        if n.userData(h.OWNER) == owner and n.userData(h.ROLE) == target_role:
            tname = n.type().name().split('::')[0] if hasattr(n, 'type') else ''
            if tname == 'lopimportcam':
                try:
                    n.destroy()
                except hou.ObjectWasDeleted:
                    pass
            else:
                if n.userData(h.ROLE) is not None:
                    n.destroyUserData(h.ROLE)
                if n.userData(h.OWNER) is not None:
                    n.destroyUserData(h.OWNER)


def apply(root,shot):
    """Insert once after the original camera; keep its animation and artist wires."""
    from .graph import optional
    from .pipeline import set_bypass
    native=h.tagged(root,'camera_anim:'+shot.id)
    importer=optional(root,'obj_camera:'+shot.id)
    owner=h._read(root).id
    if not shot.obj_camera:
        if importer is not None:
            set_bypass(importer,True)
            for name in ('objects','forceobjects'):
                parm=importer.parm(name)
                if parm is not None and parm.unexpandedString()!='':parm.set('')
            prim=native.parm('primpath')
            if prim is not None:shot.camera=prim.evalAsString()
        _clear_mirrors(owner,shot.id)
        return
    source=validate_source(shot.obj_camera)
    if native.parm('primpath') is None:
        raise ValueError('The shot needs its original LOP Camera node before linking an OBJ camera.')
    existing_role=source.userData(h.ROLE) if hasattr(source,'userData') else None
    existing_owner=source.userData(h.OWNER) if hasattr(source,'userData') else None
    if (isinstance(existing_role,str) and existing_role.startswith('obj_mirror:')
            and existing_owner==owner and existing_role!='obj_mirror:'+shot.id):
        raise ValueError('Choose an OBJ camera not already assigned to another shot.')
    old_name=source.name()
    old_data=root.userData(h.DATA)
    old_role=existing_role if isinstance(existing_role,str) else None
    old_owner=existing_owner if isinstance(existing_owner,str) else None
    expected_name=h.slug(shot.name).replace('-','_')
    parent=source.parent() if hasattr(source,'parent') else None
    is_top_level=parent is None or (hasattr(parent,'path') and parent.path()=='/obj')
    created=importer is None
    try:
        _clear_mirrors(owner,shot.id,keep=source)
        if is_top_level and source.name()!=expected_name:
            source.setName(expected_name,unique_name=True)
            shot.obj_camera=source.path()
            proj=h.load(root)
            proj.shot(shot.id).obj_camera=source.path()
            h.save(root,proj)
        h.tag(source,h._read(root),'obj_mirror:'+shot.id)
        if created:
            importer=h.tag(h.node_of(native.parent(),('sceneimport::2.0',),h.slug(shot.name)+'_OBJ_CAMERA'),
                           h._read(root),'obj_camera:'+shot.id)
        destination='/cameras/'+h.slug(shot.name).replace('-','_')+'_OBJ'
        if destination.split('/')[-1][0].isdigit():
            destination='/cameras/_'+destination.split('/')[-1]
        values={'objects':source.path(),'forceobjects':source.path(),'rootobject':'/obj',
                'objdestpath':destination,'flatten':1,'importobjects':1,
                'importgeo':0,'importmats':0,'importbundles':0,'clearincomingxforms':1}
        for name,value in values.items():
            parm=h.parameter(importer,(name,))
            current=parm.unexpandedString() if isinstance(value,str) else parm.eval()
            if current!=value:parm.set(value)
        if created:
            consumers=[(node,index) for node in native.parent().children() if node!=importer
                       for index,upstream in enumerate(node.inputs()) if upstream==native]
            importer.setInput(0,native)
            for node,index in consumers: node.setInput(index,importer)
            importer.setPosition(native.position()+hou.Vector2((0,-1.25)))
        set_bypass(importer,False)
        shot.camera=destination+'/'+source.name()
    except Exception:
        if created and importer is not None:
            try:
                for node in native.parent().children():
                    for index,upstream in enumerate(node.inputs()):
                        if upstream==importer: node.setInput(index,native)
                importer.destroy()
            except getattr(hou,'ObjectWasDeleted',RuntimeError):
                pass
            h._node_cache.clear()
        root.setUserData(h.DATA,old_data)
        if source.name()!=old_name and hasattr(source,'setName'):
            try:source.setName(old_name,unique_name=True)
            except Exception:pass
        if isinstance(old_role,str):source.setUserData(h.ROLE,old_role)
        elif isinstance(source.userData(h.ROLE),str):source.destroyUserData(h.ROLE)
        if isinstance(old_owner,str):source.setUserData(h.OWNER,old_owner)
        elif isinstance(source.userData(h.OWNER),str):source.destroyUserData(h.OWNER)
        raise
