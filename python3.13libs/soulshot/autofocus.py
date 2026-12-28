"""Native focus helpers, created bypassed and controlled directly in the graph."""
import json
import hou
from . import houdini as h
from .graph import optional

VEX_BODY = """matrix cam = usd_worldtransform(0, @primpath);
matrix focus = usd_worldtransform(0, target);
vector pos = {0, 0, 0};
pos *= focus * invert(cam);
f@focusDistance = max(-pos.z, 0.001);
"""
# Retained only to recognize an unmodified setup from older releases.
VEX = 'string target = chs("Focus");\n' + VEX_BODY


def target_name(shot):
    name=h.slug(shot.name).replace('-', '_')
    return ('_' if name[0].isdigit() else '')+name+'_FocusTarget'


def code(path):
    return 'string target = '+json.dumps(path)+';\n'+VEX_BODY


def apply(root, shot, previous=None):
    """Create missing helpers; retain animation, artist code and manual bypass flags."""
    from .pipeline import set_bypass
    focus=optional(root,'autofocus_target:'+shot.id)
    wrangle=optional(root,'autofocus:'+shot.id)
    native=h.tagged(root,'camera_anim:'+shot.id)
    camera=optional(root,'obj_camera:'+shot.id) if shot.obj_camera else native
    if camera is None: camera=native
    created=[];wires=[];parameters=[];metadata=[];names=[]
    def set_parm(parm,value):
        old=parm.unexpandedString() if hasattr(parm,'unexpandedString') else parm.evalAsString()
        if old!=value:
            parm.set(value);parameters.append((parm,old))
    def set_data(node,key,value):
        prev=node.userData(key)
        if prev!=value:
            node.setUserData(key,value);metadata.append((node,key,prev))
    try:
        new_target='/'+target_name(shot)
        if focus is None:
            focus=h.tag(h.node_of(native.parent(),('createxform',),target_name(shot)),
                        h.load(root),'autofocus_target:'+shot.id)
            created.append(focus)
            h.parameter(focus,('primpath',),('Primitive Path',)).set(new_target)
            if focus.parm('tz') is not None: focus.parm('tz').set(-5)
            source=native.inputs()[0] if native.inputs() else None
            focus.setInput(0,source)
            wires.append((native,0,source));native.setInput(0,focus)
            focus.setPosition(native.position()+hou.Vector2((0,1.25)))
            set_bypass(focus,True)
        prim_parm=h.parameter(focus,('primpath',),('Primitive Path',),required=False)
        if prim_parm is None: return bool(created)
        raw_path=prim_parm.unexpandedString() if hasattr(prim_parm,'unexpandedString') else prim_parm.evalAsString()
        path=prim_parm.evalAsString()
        old_path=path
        has_prim_keys=bool(prim_parm.keyframes()) if hasattr(prim_parm,'keyframes') else False
        snippet=h.parameter(wrangle,('snippet','vexsnippet'),('VEXpression',)) if wrangle else None
        old_code=(snippet.unexpandedString() if hasattr(snippet,'unexpandedString') else snippet.evalAsString()) if snippet else ''
        legacy='/SoulShotFocus/focus_'+shot.id
        managed=focus.userData('soulshot.focus_path')
        # Artist-authored target paths/code are not rewritten on upgrade or rename.
        if (not has_prim_keys and raw_path in (legacy,managed) and path!=new_target and (not snippet or
                old_code in (VEX,code(path)))):
            set_parm(prim_parm,new_target);path=new_target
        if focus.name()!=target_name(shot):
            names.append((focus,focus.name()))
            focus.setName(target_name(shot),unique_name=True)
        if path==new_target: set_data(focus,'soulshot.focus_path',path)
        if wrangle is None:
            wrangle=h.tag(h.node_of(native.parent(),('attribwrangle',),h.slug(shot.name)+'_AUTOFOCUS'),
                          h.load(root),'autofocus:'+shot.id)
            created.append(wrangle)
            h.parameter(wrangle,('snippet','vexsnippet'),('VEXpression',)).set(code(path))
            consumers=[(n,i) for n in native.parent().children() if n not in created
                       for i,source in enumerate(n.inputs()) if source==camera]
            wrangle.setInput(0,camera)
            for node,index in consumers:
                wires.append((node,index,camera));node.setInput(index,wrangle)
            wrangle.setPosition(camera.position()+hou.Vector2((0,-1.25)))
            set_bypass(wrangle,True)
        elif old_code==VEX:
            # Preserve an explicitly chosen legacy Focus target in the new literal.
            legacy_parm=wrangle.parm('Focus')
            chosen=legacy_parm.evalAsString() if legacy_parm is not None else old_path
            set_parm(snippet,code(path if chosen==old_path else chosen))
        elif old_path!=path and old_code==code(old_path):
            set_parm(snippet,code(path))
        pattern=h.parameter(wrangle,('primpattern',),('Primitives',))
        raw_pattern=pattern.unexpandedString() if hasattr(pattern,'unexpandedString') else pattern.evalAsString()
        if wrangle in created or (previous is not None and shot.camera!=previous.camera and
                                  raw_pattern==previous.camera):
            set_parm(pattern,shot.camera)
        # No repeated bypass writes: artists enable/disable these nodes themselves.
        return bool(created)
    except Exception:
        for node,index,source in reversed(wires): node.setInput(index,source)
        for parm,value in reversed(parameters): parm.set(value)
        for node,key,value in reversed(metadata):
            if value is None:
                if node.userData(key) is not None: node.destroyUserData(key)
            else: node.setUserData(key,value)
        for node,name in reversed(names): node.setName(name,unique_name=True)
        for node in reversed(created):
            try: node.destroy()
            except hou.ObjectWasDeleted: pass
        if created: h._node_cache.clear()
        raise
