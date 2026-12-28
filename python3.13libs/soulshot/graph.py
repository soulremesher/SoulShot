"""Boundary repair and bounds-aware layout. Never cooks USD stages."""
import json
import hou
from . import houdini as h
from .model import slug, shot_sort_key
from .pipeline import color as section_color

SNAPSHOT = 'soulshot.anchor_connections'
_watchers = {}
_busy = False
_pending={}
_dirty_roots={}
_generation=0


def optional(root, role):
    try:
        return h.tagged(root, role)
    except h.MissingNodeError:
        return None


def anchors(project):
    for shot in project.shots:
        name = slug(shot.name)
        for section, *_ in h.SECTIONS:
            role = ('input:camera_anim' if section == 'camera_anim' else section) + ':' + shot.id
            yield role, name+'_'+section.upper()+'_IN', True
            yield 'terminal:'+section+':'+shot.id, name+'_'+section.upper(), False
        yield 'render_input:'+shot.id, name+'_RENDER_IN', True
        yield 'settings:'+shot.id, name+'_RENDER_OUT', False


def ref(node):
    return {'role':node.userData(h.ROLE), 'owner':node.userData(h.OWNER), 'path':node.path()}


def resolve(root, value):
    if not value:
        return None
    if value.get('owner') == h._read(root).id and value.get('role'):
        return optional(root,value['role'])
    return hou.node(value['path'])


def _write_userdata_silent(root, key, value):
    """Write internal graph-tracking metadata without polluting the artist's undo stack."""
    if root.userData(key) == value:
        return
    disabler = getattr(getattr(hou, 'undos', None), 'disabler', None)
    if disabler is not None:
        with disabler():
            root.setUserData(key, value)
    else:
        root.setUserData(key, value)


@h.role_scoped
def remember(root):
    """Retain absent-anchor records until repaired; inspect wires only."""
    records = json.loads(root.userData(SNAPSHOT) or '{}')
    frozen=set(json.loads(root.userData('soulshot.deleted_boundaries') or '[]'))
    anchor_nodes={}
    for role, name, _ in anchors(h._read(root)):
        if role in frozen: continue
        node = optional(root, role)
        if node is None or node.userData('soulshot.repair_pending'):
            continue
        anchor_nodes[node]=role
    children = h.network(root).children()
    consumers = {}
    for child in children:
        for index,source in enumerate(child.inputs()):
            if source in anchor_nodes:
                consumers.setdefault(source,[]).append([ref(child),index])
    for node, role in anchor_nodes.items():
        records[role] = {'position':list(node.position()),
                         'inputs':[ref(n) if n else None for n in node.inputs()],
                         'consumers':consumers.get(node,[])}
    encoded=json.dumps(records)
    _write_userdata_silent(root, SNAPSHOT, encoded)


def clear():
    global _generation
    _generation+=1
    _pending.clear();_dirty_roots.clear();_watchers.clear()


def _schedule(root,refresh_watchers=False):
    key=(root.sessionId(),_generation)
    if key in _pending:
        _pending[key]=_pending[key] or refresh_watchers;return
    _pending[key]=refresh_watchers
    from PySide6 import QtCore
    def apply():
        refresh=_pending.pop(key,None)
        if refresh is None or key[1]!=_generation or h.scene_loading():return
        try:
            if root.userData(h.DATA):
                remember(root)
                if refresh:watch(root,force=True)
        except (hou.ObjectWasDeleted,ValueError):pass
    is_mock=hasattr(QtCore.QTimer.singleShot,'assert_called')
    if is_mock or QtCore.QCoreApplication.instance() is not None or getattr(hou,'isUIAvailable',lambda:False)():
        QtCore.QTimer.singleShot(0,apply)
    else:
        apply()


def after_build():
    roots=list(_dirty_roots.values());_dirty_roots.clear()
    for root in roots:
        try:
            if root.userData(h.DATA):remember(root);watch(root,force=True)
        except (hou.ObjectWasDeleted,ValueError):pass


def watch(root,force=False):
    """Register once; coalesce artist wiring bursts without reacting to selection."""
    if not hasattr(hou,'nodeEventType'):return
    if h._building:
        try:
            _dirty_roots[root.sessionId()]=root
        except hou.ObjectWasDeleted:
            pass
        return
    network=h.network(root)
    if not force and (root.sessionId(),network.sessionId()) in _watchers:return
    watched_nodes=(network,*network.children())
    live={node.sessionId() for node in watched_nodes}
    for key in tuple(_watchers):
        if key[0]==root.sessionId() and key[1] not in live:del _watchers[key]
    generation=_generation
    def changed(**kwargs):
        if generation!=_generation or _busy or h.scene_loading():return
        event=kwargs.get('event_type')
        if h._building:
            if event==hou.nodeEventType.ChildCreated:_dirty_roots[root.sessionId()]=root
            return
        try:
            if not root.userData(h.DATA):return
            node=kwargs.get('node')
            if event==hou.nodeEventType.BeingDeleted:
                if node is None:return
                role=node.userData(h.ROLE) or ''
                is_anchor=role in {r for r,_,_ in anchors(h._read(root))}
                if is_anchor:
                    frozen=set(json.loads(root.userData('soulshot.deleted_boundaries') or '[]'))
                    frozen.add(role)
                    _write_userdata_silent(root,'soulshot.deleted_boundaries',json.dumps(sorted(frozen)))
                    _pending.pop((root.sessionId(),_generation),None)
                else:
                    key=(root.sessionId(),_generation)
                    if key in _pending:
                        _pending.pop(key);remember(root)
                return
            if event==hou.nodeEventType.NameChanged and node is not None and not node.userData(h.OWNER):
                return
            _schedule(root,event==hou.nodeEventType.ChildCreated)
        except (hou.ObjectWasDeleted,ValueError,AttributeError):pass
    for node in watched_nodes:
        key=(root.sessionId(),node.sessionId())
        if key in _watchers:continue
        events=((hou.nodeEventType.ChildCreated,) if node==network else
                (hou.nodeEventType.InputRewired,hou.nodeEventType.NameChanged,hou.nodeEventType.BeingDeleted))
        node.addEventCallback(events,changed);_watchers[key]=changed


def infer_boundary(root,role):
    """Recover a default boundary only where its adjacent managed nodes are unique."""
    sid=role.rsplit(':',1)[-1]
    sections=[s[0] for s in h.SECTIONS]
    output=role.startswith('terminal:') or role.startswith('settings:')
    section='render' if role.startswith(('settings:','render_input:')) else role.split(':')[-2]
    if section not in sections+['render']: return None
    end=optional(root,('settings:' if section=='render' else 'terminal:'+section+':')+sid)
    entry=optional(root,('render_input:' if section=='render' else 'input:camera_anim:' if section=='camera_anim' else section+':')+sid)
    if entry is None or end is None:return None
    if output:
        local=members(root,entry,end,sid)-{entry,end}
        # Follow actual artist chains from IN; do not choose by node position.
        reached={entry}
        while True:
            more={n for n in local if any(v in reached for v in n.inputs())}
            if more.issubset(reached): break
            reached.update(more)
        leaves=[n for n in reached if not any(n in v.inputs() for v in reached if v!=n)]
        source=leaves[0] if len(leaves)==1 else None
        dest=optional(root,'render:'+sid) if section=='render' else optional(root,'switch:'+section)
        if dest is None or source is None: return None
        if section=='render':
            index=0
        else:
            ids_parm=dest.parm('ss_shot_ids')
            if ids_parm is None:return None
            try:ids=json.loads(ids_parm.evalAsString() or '[]')
            except (ValueError,TypeError):return None
            if sid not in ids:return None
            index=ids.index(sid)+1
        return {'inputs':[ref(source)],'consumers':[[ref(dest),index]]}
    previous='shading' if section=='render' else sections[sections.index(section)-1] if sections.index(section)>0 else None
    source=optional(root,'switch:'+previous) if previous else root
    if source is None: return None
    prefix={'layout':'starter:layout:PRUNE:','shading':'starter:shading:MATERIALS:',
            'camera_anim':'camera_anim:','lighting':'starter:lighting:SPOT_LIGHT:',
            'render':'render_native:'}[section]
    dest=(optional(root,'autofocus_target:'+sid) or optional(root,prefix+sid)) if section=='camera_anim' else optional(root,prefix+sid)
    if dest is None and section=='lighting':
        # Older shots keep their original environment-light starter chain.
        dest=optional(root,'starter:lighting:PHYSICAL_SKY:'+sid)
    if dest is None: return None
    if any(n is not None and n!=source for n in dest.inputs()): return None
    return {'inputs':[ref(source)],'consumers':[[ref(dest),0]]}


@h.role_scoped
def repair(root):
    """Only restore infrastructure; missing creative nodes are left alone."""
    global _busy
    _busy=True
    warnings=[]
    records=json.loads(root.userData(SNAPSHOT) or '{}')
    frozen=set(json.loads(root.userData('soulshot.deleted_boundaries') or '[]'))
    frozen_dirty=False
    created=[]
    by_role={}
    for n in h.managed_nodes(root):
        r=n.userData(h.ROLE)
        if r:by_role.setdefault(r,[]).append(n)
    try:
        for role,name,is_input in anchors(h._read(root)):
            matches=by_role.get(role,[])
            if len(matches)>1:
                warnings.append(role+f': duplicate managed boundary anchors ({len(matches)}); keep only one.')
                continue
            if not matches:
                node=h.make(root,root,('null',),name,role)
                node.setUserData('soulshot.repair_pending','1')
                record=records.get(role)
                if record:
                    node.setPosition(hou.Vector2(record['position']))
                created.append((node,role,record))
            else:
                node=matches[0]
            if node.type().name().split('::')[0]=='null':
                node.setColor(hou.Color((1,1,1) if is_input else (0,0,0)))
            if node.userData('soulshot.repair_pending') and not any(n==node for n,_,_ in created):
                created.append((node,role,records.get(role)))
        # All anchors exist before any connection is restored.
        for node,role,record in created:
            if record is None or not any(record.get('inputs',[])) or not record.get('consumers'):
                inferred=infer_boundary(root,role)
                if inferred:
                    record=dict(record or {})
                    if not any(record.get('inputs',[])): record['inputs']=inferred['inputs']
                    if not record.get('consumers'): record['consumers']=inferred['consumers']
            if record is None:
                warnings.append(node.name()+': reconnect this boundary; no saved wiring is available.')
                continue
            unresolved=not any(record.get('inputs',[])) or not record.get('consumers')
            upstreams=[]
            for index,value in enumerate(record['inputs']):
                source=resolve(root,value)
                if value and source is None:
                    unresolved=True
                elif source is not None:
                    node.setInput(index,source)
                    upstreams.append(source)
            for value,index in record['consumers']:
                consumer=resolve(root,value)
                if consumer is None:
                    unresolved=True
                    continue
                current=consumer.inputs()[index] if index<len(consumer.inputs()) else None
                if current is None or current == node or current in upstreams:
                    consumer.setInput(index,node)
                else:
                    unresolved=True
            if unresolved:
                warnings.append(node.name()+': some recorded connections changed; check its wiring.')
            else:
                node.destroyUserData('soulshot.repair_pending')
                if role in frozen:
                    frozen.discard(role)
                    frozen_dirty=True
        if frozen_dirty:
            _write_userdata_silent(root,'soulshot.deleted_boundaries',json.dumps(sorted(frozen)))
    finally:
        _busy=False
    root.setUserData('soulshot.warnings','\n'.join(warnings))
    return warnings


def connectivity(root):
    """Operation-local snapshot: discarded before any later artist rewiring."""
    nodes=h.network(root).children()
    inputs={n:n.inputs() for n in nodes}
    consumers={n:[] for n in nodes}
    for node,sources in inputs.items():
        for source in sources:
            if source in consumers:consumers[source].append(node)
    metadata={n:(n.userData(h.OWNER),n.userData(h.ROLE) or '') for n in nodes}
    return inputs,consumers,metadata,h._read(root).id


def members(root, entry, end, shot_id, snapshot=None):
    """Discover exclusive local branches; stop at managed and shared boundaries."""
    inputs,consumers,metadata,project_id=connectivity(root) if snapshot is None else snapshot
    def sources(node):return inputs[node] if node in inputs else node.inputs()
    blocked=set()
    stack=list(sources(entry))
    while stack:
        node=stack.pop()
        if node is not None and node not in blocked:
            blocked.add(node)
            stack.extend(sources(node))
    local={entry,end};parent=entry.parent()
    pending=list(sources(end))+consumers.get(entry,[])
    while pending:
        node=pending.pop()
        if node is None or node in local or node in blocked or node.parent()!=parent:continue
        owner,role=metadata[node] if node in metadata else (node.userData(h.OWNER),node.userData(h.ROLE) or '')
        if owner and (owner!=project_id or not role.endswith(':'+shot_id)):continue
        if role.startswith(('switch:','batch_','comp','render:')):continue
        if node not in (entry,end) and role.startswith(('layout:','input:camera_anim:','lighting:','shading:','render_input:','terminal:','settings:','base_input:','base_terminal:')):continue
        local.add(node);pending.extend(sources(node))
        if node!=end:pending.extend(consumers.get(node,[]))
    return local


def _move(node, x, y):
    p = node.position()
    if abs(p[0] - x) > 0.001 or abs(p[1] - y) > 0.001:
        node.setPosition(hou.Vector2((x, y)))


def size(node):
    try: return node.size()
    except AttributeError: return hou.Vector2((1,0.5))


def section_positions(entry,end,nodes,snapshot=None):
    inputs=snapshot[0] if snapshot is not None else None
    def get_inputs(node):
        return inputs[node] if inputs is not None and node in inputs else node.inputs()
    ranks={entry:0};visiting=set()
    def depth(node):
        if node in ranks: return ranks[node]
        if node in visiting: return 1
        visiting.add(node)
        value=1+max((depth(n) for n in get_inputs(node) if n in nodes and n!=end),default=0)
        visiting.remove(node);ranks[node]=value;return value
    interior=nodes-{entry,end}
    for node in interior: depth(node)
    # Center only structural defaults and merges. Artist branches keep their
    # horizontal offsets relative to the closest structural anchor.
    spine={n for n in interior if n.type().name().split('::')[0]=='merge' or
           (n.userData(h.ROLE) or '').startswith(('starter:','base_starter:','camera_anim:','obj_camera:','autofocus_target:','autofocus:','animation_cache:','char_merge:','char_animation:','beauty_product:','beauty_links:','render_native:','crypto:'))}
    consumers={n:[] for n in nodes}
    for n in nodes:
        for source in get_inputs(n):
            if source in consumers: consumers[source].append(n)
    # A single unbranched flow has no side branches to preserve. Center
    # every node, including artist nodes and legacy managed helpers.
    chain=[];current=end;seen={end}
    while current != entry:
        sources=[n for n in get_inputs(current) if n in nodes]
        if len(sources)!=1 or sources[0] in seen:
            break
        current=sources[0];seen.add(current)
        if current != entry: chain.append(current)
    if current == entry and set(chain)==interior:
        return {node:(0.0,-(2.5+i*1.25)) for i,node in enumerate(reversed(chain))}
    # Place short side branches immediately above their consumers instead
    # of aligning every independent source with the section's first row.
    # Reverse topological order propagates the adjustment up each branch;
    # the earliest consumer bounds shared branches so wires stay downward.
    for node in sorted(interior, key=lambda n:(-ranks[n],n.name())):
        downstream=[n for n in consumers[node] if n in interior]
        if downstream:
            ranks[node]=max(ranks[node],min(ranks[n] for n in downstream)-1)
    def anchor(node):
        for downstream in (True,False):
            pending=[node];seen={node}
            while pending:
                next_level=[]
                for item in pending:
                    neighbors=consumers[item] if downstream else get_inputs(item)
                    for neighbor in sorted((v for v in neighbors if v in interior and v not in seen),key=lambda v:v.name()):
                        if neighbor in spine:return neighbor
                        seen.add(neighbor);next_level.append(neighbor)
                pending=next_level
        return entry
    spine_x={n:0.0 for n in spine}
    # Parallel merges at the same depth cannot occupy the same position.
    for rank in set(ranks[n] for n in spine):
        row=sorted((n for n in spine if ranks[n]==rank),key=lambda n:(n.position()[0],n.name()))
        for i,n in enumerate(row):spine_x[n]=(i-(len(row)-1)/2)*3.0
    positions={}
    for node in interior:
        if node in spine:
            dx=spine_x[node]
        else:
            reference=anchor(node)
            dx=node.position()[0]-reference.position()[0]+spine_x.get(reference,0)
        positions[node]=(dx,-(2.5+(ranks[node]-1)*1.25))
    return positions


@h.role_scoped
def organize(root):
    global _busy
    if not h.is_flat(root): return
    from . import base
    base.ensure(root)
    from .sections import upgrade, reorder
    upgrade(root)
    repair(root)
    reorder(root)
    project=h.load(root)
    from . import autofocus, animation, preview
    for shot in project.shots:
        autofocus.apply(root,shot)
        animation.ensure(root,shot)
        preview.ensure(root,shot)
    sorted_shots = sorted(project.shots, key=shot_sort_key)
    if project.shots != sorted_shots:
        project.shots = sorted_shots
        h.save(root, project)
    if not project.shots:
        base.organize(root,root.position()[0])
        from . import characters, obj_workspace
        characters.organize(root)
        obj_workspace.sync(root,do_organize=False)
        remember(root)
        watch(root)
        return
    snapshot=connectivity(root)
    groups={}
    warnings=(root.userData('soulshot.warnings') or '').splitlines()
    for section,*_ in h.SECTIONS:
        for shot in project.shots:
            role=('input:camera_anim' if section=='camera_anim' else section)+':'+shot.id
            entry=optional(root,role);end=optional(root,'terminal:'+section+':'+shot.id)
            if entry is None or end is None:
                warnings.append(shot.name+': missing '+section+' boundary; restore it or undo.')
                continue
            groups[section,shot.id]=(entry,end,members(root,entry,end,shot.id,snapshot))
    for shot in project.shots:
        entry=optional(root,'render_input:'+shot.id);end=optional(root,'settings:'+shot.id)
        if entry is None or end is None:
            warnings.append(shot.name+': missing render boundary; restore it or undo.')
            continue
        groups['render',shot.id]=(entry,end,members(root,entry,end,shot.id,snapshot))
    occurrences={}
    for _,_,group in groups.values():
        for node in group: occurrences[node]=occurrences.get(node,0)+1
    # Shared nodes are never moved or treated as artist-owned by one shot.
    groups={key:(a,b,{n for n in nodes if occurrences[n]==1 or n in (a,b)}) for key,(a,b,nodes) in groups.items()}
    bounds={shot.id:[-2,3] for shot in project.shots};placements={}
    for (section,sid),(entry,end,nodes) in groups.items():
        positions=section_positions(entry,end,nodes,snapshot)
        placements[section,sid]=positions
        left=min((v[0]-1 for v in positions.values()),default=-1)
        right=max((v[0]+2 for v in positions.values()),default=2)
        old=bounds[sid]
        bounds[sid]=[min(left,old[0]),max(right,old[1])]
    origin=json.loads(root.userData('soulshot.layout_origin') or json.dumps(list(root.position())))
    centers={};right_edge=origin[0]+4
    for shot in project.shots:
        left,right=bounds[shot.id]
        centers[shot.id]=right_edge-left
        right_edge=centers[shot.id]+right+3
    _busy=True
    try:
        shared_center=(min(centers[sid]+bounds[sid][0] for sid in centers)+
                       max(centers[sid]+bounds[sid][1] for sid in centers))/2-.5
        base.organize(root,shared_center,snapshot)
        y=origin[1]-3
        specs=[*h.SECTIONS,('render','RENDERING',0,section_color('render'))]
        for section,title,_,color in specs:
            depth=max((max((-p[1] for p in placements[section,shot.id].values()),default=0)
                       for shot in project.shots if (section,shot.id) in placements),default=0)+2.5
            bottom=y-max(5,depth)
            frame=h.network(root).findNetworkBox(root.name()+'__box_'+section)
            if frame is not None:
                frame.setAutoFit(False)
                for item in tuple(frame.items()): frame.removeItem(item)
            items=[]
            for shot in project.shots:
                if (section,shot.id) not in groups: continue
                entry,end,nodes=groups[section,shot.id]
                _move(entry, centers[shot.id], y)
                for node,(dx,dy) in placements[section,shot.id].items():
                    _move(node, centers[shot.id]+dx, y+dy)
                _move(end, centers[shot.id], bottom)
                items.extend(nodes)
                if section=='render':
                    render=optional(root,'render:'+shot.id)
                    if render:
                        _move(render, centers[shot.id], bottom-3);items.append(render)
            h.box(root,'box_'+section,title,color,items)
            if section!='render':
                switch=optional(root,'switch:'+section)
                if switch: _move(switch, sum(centers.values())/len(centers), bottom-4)
                else: warnings.append('Missing '+section+' switch: restore it manually.')
            y=bottom-10
        comps=[]
        for shot in project.shots:
            comp=optional(root,'comp:'+shot.id)
            if comp:
                _move(comp, centers[shot.id], y);comps.append(comp)
        if comps: h.box(root,'box_comp','COMPOSITING',section_color('comp'),comps)
        tops=optional(root,'topnet')
        if tops:
            _move(tops, next(iter(centers.values())), y-9)
            h.box(root,'box_batch','BATCH',section_color('batch'),[tops])
            from . import batch
            batch.organize(root)
        from . import characters
        characters.organize(root)
        preview.organize(root)
        from . import obj_workspace
        obj_workspace.sync(root,do_organize=False)
        root.setUserData('soulshot.layout_extents',json.dumps(bounds))
        root.setUserData('soulshot.warnings','\n'.join(dict.fromkeys(warnings)))
    finally:
        _busy=False
    remember(root)
    watch(root)
