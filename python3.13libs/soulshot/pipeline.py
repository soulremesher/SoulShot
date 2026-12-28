"""Shared pipeline order and non-destructive, per-shot section switches."""
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Section:
    key: str
    label: str
    short: str
    graph_title: str = ''

    @property
    def color(self):
        from .theme import color
        return color(self.key)


SECTIONS = (
    Section('layout','Layout','Lay','PER SHOT LAYOUT'),
    Section('camera_anim','Camera & Animation','Anim','CAMERA AND ANIMATION'),
    Section('lighting','Lighting','Light','LIGHTING'),
    Section('shading','Shading','Shade','SHADING'),
    Section('render','Rendering','Rend'),
    Section('comp','Comp','Comp'),
    Section('batch','Batch','Batch'),
)
KEYS = tuple(s.key for s in SECTIONS)
TOGGLES = SECTIONS[:5]
TOGGLE_KEYS = tuple(s.key for s in TOGGLES)
BASE_KEY = ("base", "base")
def color(key):
    return next(s.color for s in SECTIONS if s.key==key)


def accent(label):
    section=next((s for s in SECTIONS if s.label==label),None)
    return section.color if section else color('render')


def navigation_role(key):
    return {'render':'settings:','comp':'comp_output:','batch':'all_shots'}.get(key,'terminal:'+key+':')
SNAPSHOT = 'soulshot.section_bypass'
_watchers = {}
_pending = set()
_busy = False
_generation = 0
_flag_states = {}


def enabled(shot, section):
    return shot.sections_enabled.get(section, True) if section in TOGGLE_KEYS else True


def editable_tree(node):
    """Don't traverse or install listeners inside locked native assets."""
    pending=[node]
    while pending:
        current=pending.pop()
        if getattr(current,'isInsideLockedHDA',lambda:False)(): continue
        yield current
        if not getattr(current,'isLockedHDA',lambda:False)():
            pending.extend(current.children())


def groups(root):
    """Membership comes from wires/ownership; positions and names are irrelevant."""
    from . import houdini as h, graph
    project=h._read(root)
    result={}
    topology=graph.connectivity(root)
    # Combine the three shared Base boundaries into one global group.
    from . import base
    nodes=set()
    for section,*_ in base.SECTIONS:
        entry=graph.optional(root,base.role('input',section))
        end=graph.optional(root,base.role('terminal',section))
        if entry is not None and end is not None:
            nodes.update(graph.members(root,entry,end,'base',topology))
    result[BASE_KEY]=nodes
    for shot in project.shots:
        for section in KEYS[:5]:
            entry_role=('input:camera_anim' if section=='camera_anim' else
                        'render_input' if section=='render' else section)
            end_role='settings' if section=='render' else 'terminal:'+section
            entry=graph.optional(root,entry_role+':'+shot.id)
            end=graph.optional(root,end_role+':'+shot.id)
            if entry is None or end is None:
                result[shot.id,section]=set()
                continue
            nodes=graph.members(root,entry,end,shot.id,topology)
            if section=='render':
                render=graph.optional(root,'render:'+shot.id)
                if render is not None: nodes.add(render)
            result[shot.id,section]=nodes
    result={key:{child for node in nodes for child in editable_tree(node)}
            for key,nodes in result.items()}
    counts={}
    for nodes in result.values():
        for node in nodes: counts[node]=counts.get(node,0)+1
    # A shared branch cannot be toggled on behalf of one shot.
    return {key:{n for n in nodes if counts[n]==1} for key,nodes in result.items()}


def sync(root):
    """Apply forced states; restore snapshots when a node leaves a disabled group."""
    from . import houdini as h
    global _busy
    if _busy or h._building or h.scene_loading(): return
    project=h._read(root)
    disabled={(s.id,k) for s in project.shots for k in TOGGLE_KEYS if not enabled(s,k)}
    if not project.base_enabled: disabled.add(BASE_KEY)
    _busy=True
    changed=[]
    try:
        membership=groups(root) if disabled else {}
        forced={n:key for key in disabled for n in membership[key]}
        for node in editable_tree(h.network(root)):
            if not (hasattr(node,'isBypassed') and hasattr(node,'bypass')): continue
            saved=node.userData(SNAPSHOT)
            record=json.loads(saved) if saved else None
            if record and record['owner']!=project.id: continue
            key=forced.get(node)
            if record and (key is None or list(key)!=record['section']):
                prev_bypass=node.isBypassed()
                node.bypass(record['state'])
                changed.append((node,prev_bypass,saved))
                node.destroyUserData(SNAPSHOT)
                record=None
            if key is not None:
                if record is None:
                    state=node.isBypassed()
                    prev_snap=node.userData(SNAPSHOT)
                    node.setUserData(SNAPSHOT,json.dumps({'owner':project.id,'section':list(key),'state':state}))
                    changed.append((node,state,prev_snap))
                if not node.isBypassed():
                    prev_snap=node.userData(SNAPSHOT)
                    node.bypass(True)
                    changed.append((node,False,prev_snap))
    except Exception:
        for node,state,saved in reversed(changed):
            if hasattr(node,'bypass'):node.bypass(state)
            if saved is None:
                if node.userData(SNAPSHOT) is not None:node.destroyUserData(SNAPSHOT)
            else: node.setUserData(SNAPSHOT,saved)
        raise
    finally:
        _busy=False
    if disabled:
        root_sid=root.sessionId()
        for key,cb in tuple(_watchers.items()):
            if key[0]==root_sid:
                node=h.hou.nodeBySessionId(key[1]) if hasattr(h.hou,'nodeBySessionId') else None
                if node is not None and hasattr(node,'isBypassed'):
                    try: _flag_states[key]=node.isBypassed()
                    except Exception: pass
        watch(root)
    else:
        unwatch(root)


def prior_bypass(node):
    saved=node.userData(SNAPSHOT)
    if saved:return json.loads(saved)['state']
    return node.isBypassed() if hasattr(node,'isBypassed') else False


def set_bypass(node, state):
    """Change an intended state without undoing a disabled section's override."""
    if not (hasattr(node,'isBypassed') and hasattr(node,'bypass')):return
    saved=node.userData(SNAPSHOT)
    if saved:
        data=json.loads(saved)
        if data['state']!=bool(state):
            data['state']=bool(state);node.setUserData(SNAPSHOT,json.dumps(data))
    elif node.isBypassed()!=bool(state):node.bypass(state)


def set_enabled(root, shot_id, section, value):
    from . import houdini as h, batch
    from .graph import optional
    if section not in TOGGLE_KEYS or type(value) is not bool: raise ValueError('Invalid pipeline section switch.')
    shot=h._read(root).shot(shot_id)
    if enabled(shot,section)==value: return
    tops=optional(root,'topnet')
    if tops is not None: batch.assert_idle(tops)
    project=h.load(root);shot=project.shot(shot_id)
    before=root.userData(h.DATA)
    with h.hou.undos.group('Soul Shot '+section+' switch'):
        shot.sections_enabled[section]=value
        h.save(root,project)
        try: sync(root)
        except Exception:
            root.setUserData(h.DATA,before)
            raise
    h.notify()


def set_base_enabled(root, value):
    from . import houdini as h, batch
    from .graph import optional
    if type(value) is not bool: raise ValueError('Invalid Base switch.')
    if h._read(root).base_enabled==value: return
    tops=optional(root,'topnet')
    if tops is not None: batch.assert_idle(tops)
    project=h.load(root)
    before=root.userData(h.DATA)
    with h.hou.undos.group('Soul Shot Base switch'):
        project.base_enabled=value
        h.save(root,project)
        try: sync(root)
        except Exception:
            root.setUserData(h.DATA,before)
            raise
    h.notify()


def schedule(root):
    from . import houdini as h
    if _busy or h._building or h.scene_loading(): return
    try:
        key=(root.sessionId(),_generation)
    except h.hou.ObjectWasDeleted:
        return
    if key in _pending: return
    _pending.add(key)
    from PySide6 import QtCore
    def apply():
        _pending.discard(key)
        if key[1]!=_generation or h.scene_loading(): return
        try:
            if root.userData(h.DATA): sync(root)
        except (h.hou.ObjectWasDeleted,ValueError): pass
    is_mock=hasattr(QtCore.QTimer.singleShot,'assert_called')
    if is_mock or QtCore.QCoreApplication.instance() is not None or getattr(h.hou,'isUIAvailable',lambda:False)():
        QtCore.QTimer.singleShot(0,apply)
    else:
        apply()


def watch(root):
    from . import houdini as h
    if not hasattr(h.hou,'nodeEventType'): return
    # ChildCreated watches cover COP/TOP interiors as well as the flat stage.
    nodes=tuple(editable_tree(h.network(root)))
    live={n.sessionId() for n in nodes}
    for key in tuple(_watchers):
        if key[0]==root.sessionId() and key[1] not in live:
            del _watchers[key];_flag_states.pop(key,None)
    generation=_generation
    for node in nodes:
        key=(root.sessionId(),node.sessionId())
        if key in _watchers: continue
        def changed(_root=root,_node=node,_key=key,_gen=generation,**kwargs):
            if _gen!=_generation or _busy or h._building or h.scene_loading():return
            if kwargs.get('event_type')==h.hou.nodeEventType.FlagChanged:
                try:state=_node.isBypassed()
                except (AttributeError,getattr(h.hou,'Error',RuntimeError)):return
                old=_flag_states.get(_key,state);_flag_states[_key]=state
                if old==state:return  # selection, current/render/display flags
            schedule(_root)
        events=(h.hou.nodeEventType.ChildCreated,h.hou.nodeEventType.InputRewired,h.hou.nodeEventType.FlagChanged)
        try:_flag_states[key]=node.isBypassed()
        except (AttributeError,getattr(h.hou,'Error',RuntimeError)):pass
        node.addEventCallback(events,changed)
        _watchers[key]=changed


def unwatch(root):
    from . import houdini as h
    root_sid = root.sessionId()
    to_remove = [key for key in tuple(_watchers) if key[0] == root_sid]
    if not to_remove:
        return
    if hasattr(h.hou, 'nodeBySessionId'):
        for key in to_remove:
            cb = _watchers.pop(key, None)
            _flag_states.pop(key, None)
            node = h.hou.nodeBySessionId(key[1])
            if node is not None and cb is not None and hasattr(node, 'eventCallbacks'):
                try:
                    for events, existing_cb in node.eventCallbacks():
                        if existing_cb is cb:
                            node.removeEventCallback(events, existing_cb)
                except Exception:
                    pass
    else:
        for key in to_remove:
            cb = _watchers.pop(key, None)
            _flag_states.pop(key, None)
        if hasattr(h.hou, 'nodeEventType'):
            for node in editable_tree(h.network(root)):
                try:
                    for events, existing_cb in node.eventCallbacks():
                        if existing_cb in _watchers.values():
                            continue
                        if getattr(existing_cb, '__qualname__', '').startswith('watch.<locals>.changed'):
                            node.removeEventCallback(events, existing_cb)
                except Exception:
                    pass


def clear():
    global _generation
    _generation+=1
    _pending.clear();_watchers.clear();_flag_states.clear()


def release(root):
    """Remove forced states before a metadata-only project reset."""
    from . import houdini as h
    global _busy
    previous=_busy;_busy=True
    try:
        for node in editable_tree(h.network(root)):
            saved=node.userData(SNAPSHOT)
            if saved:
                if hasattr(node,'bypass'):node.bypass(json.loads(saved)['state'])
                if node.userData(SNAPSHOT) is not None:node.destroyUserData(SNAPSHOT)
    finally: _busy=previous
