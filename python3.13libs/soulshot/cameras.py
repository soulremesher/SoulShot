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


def apply(root,shot):
    """Insert once after the original camera; keep its animation and artist wires."""
    from .graph import optional
    from .pipeline import set_bypass
    native=h.tagged(root,'camera_anim:'+shot.id)
    importer=optional(root,'obj_camera:'+shot.id)
    if not shot.obj_camera:
        if importer is not None:
            set_bypass(importer,True)
            for name in ('objects','forceobjects'):
                parm=importer.parm(name)
                if parm.unexpandedString()!='':parm.set('')
            shot.camera=native.parm('primpath').evalAsString()
        obj=hou.node('/obj')
        if obj is not None:
            owner=h._read(root).id
            for n in obj.children():
                if n.userData(h.OWNER)==owner and n.userData(h.ROLE)=='obj_mirror:'+shot.id:
                    if n.type().name().split('::')[0]!='lopimportcam':
                        n.destroyUserData(h.ROLE);n.destroyUserData(h.OWNER)
        return
    source=validate_source(shot.obj_camera)
    expected_name=h.slug(shot.name)
    if source.name()!=expected_name:
        source.setName(expected_name,unique_name=True)
        shot.obj_camera=source.path()
        proj=h.load(root)
        proj.shot(shot.id).obj_camera=source.path()
        h.save(root,proj)
    h.tag(source,h.load(root),'obj_mirror:'+shot.id)
    if native.parm('primpath') is None:
        raise ValueError('The shot needs its original LOP Camera node before linking an OBJ camera.')
    created=importer is None
    if created:
        importer=h.tag(h.node_of(native.parent(),('sceneimport::2.0',),h.slug(shot.name)+'_OBJ_CAMERA'),
                       h.load(root),'obj_camera:'+shot.id)
    try:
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
        if created:
            for node in native.parent().children():
                for index,upstream in enumerate(node.inputs()):
                    if upstream==importer: node.setInput(index,native)
            importer.destroy()
        raise
