"""Native, enabled Cache LOP at the animation output; retains artist nodes."""
import hou
from . import houdini as h
from .graph import optional


def ensure(root,shot):
    if not h.is_flat(root):return None
    end=h.tagged(root,'terminal:camera_anim:'+shot.id)
    previous=end.inputs()[0] if end.inputs() else None
    if any(n.userData(h.OWNER)==h._read(root).id and n.userData(h.ROLE)=='animation_cache:'+shot.id
           for n in h.managed_nodes(root)) and optional(root,'animation_cache:'+shot.id) is None:
        return None
    cache=optional(root,'animation_cache:'+shot.id)
    if cache is None and previous is not None and previous.type().name().split('::')[0]=='cache':return previous
    created=cache is None;wires=[]
    try:
        if created:
            cache=h.make(root,root,('cache',),h.slug(shot.name)+'_ANIMATION_CACHE','animation_cache:'+shot.id)
            cache.setPosition(end.position()+hou.Vector2((0,1.25)))
        if previous==cache:return cache
        upstream=cache.inputs()[0] if cache.inputs() else None
        for node in cache.parent().children():
            if node==cache:continue
            for index,source in enumerate(node.inputs()):
                if source==cache:
                    wires.append((node,index,source));node.setInput(index,upstream)
        previous=end.inputs()[0] if end.inputs() else None
        wires.append((cache,0,upstream));cache.setInput(0,previous)
        wires.append((end,0,previous));end.setInput(0,cache)
        return cache
    except Exception:
        for node,index,source in reversed(wires):node.setInput(index,source)
        if created and cache is not None:
            try:cache.destroy()
            except hou.ObjectWasDeleted:pass
            h._node_cache.clear()
        raise
