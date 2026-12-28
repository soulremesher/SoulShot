"""Shared upstream Base scaffold. No shot controls, scene cooks or automatic imports."""
import json
import hou
from . import houdini as h
from . import graph
from .sections import configure_starter
from .theme import frame_color as section_color

SECTIONS = (
    ('layout','BASE LAYOUT',section_color('layout'),(('reference','REFERENCE'),)),
    ('shading','BASE SHADING',section_color('shading'),
        (('materiallibrary','MATERIALS'),('materiallinker','ASSIGN_MATERIALS'))),
    ('lighting','BASE LIGHTING',section_color('lighting'),
        (('karmaphysicalsky','PHYSICAL_SKY'),('domelight','DOME_LIGHT'))),
)


def role(kind,section): return 'base_'+kind+':'+section+':base'


def ensure(root):
    """Insert once ahead of BASE; preserve its existing upstream scene on upgrade."""
    if not h.is_flat(root) or root.userData('soulshot.base_version'): return False
    owner=h._read(root).id
    if any(n.userData(h.OWNER)==owner and (n.userData(h.ROLE) or '').startswith('base_')
           for n in h.network(root).children()):
        # A partial scaffold is never duplicated or rebuilt over artist work.
        root.setUserData('soulshot.base_version','1')
        return False
    upstream=root.inputs()[0] if root.inputs() else None
    before=root.userData('soulshot.layout_origin')
    created=[]
    previous_busy=graph._busy;graph._busy=True
    try:
        root.setUserData('soulshot.layout_origin',json.dumps(list(root.position())))
        previous=upstream
        for section,title,color,specs in SECTIONS:
            entry=h.make(root,root,('null',),'BASE_IN_'+section.upper(),role('input',section),previous)
            created.append(entry);entry.setColor(hou.Color((1,1,1)))
            previous=entry
            for kind,label in specs:
                node=h.make(root,root,(kind,),'BASE_'+label,'base_starter:'+section+':'+label+':base',previous)
                created.append(node);configure_starter(node,kind,label);previous=node
            end=h.make(root,root,('null',),'BASE_OUT_'+section.upper(),role('terminal',section),previous)
            created.append(end);end.setColor(hou.Color((0,0,0)));previous=end
        root.setInput(0,previous)
        root.setColor(hou.Color((0,0,0)))
        root.setUserData('soulshot.base_version','1')
        return True
    except Exception:
        root.setInput(0,upstream)
        for node in reversed(created):
            try:
                node.destroy()
            except hou.ObjectWasDeleted:
                pass
        h._node_cache.clear()
        if before is None:
            if root.userData('soulshot.layout_origin') is not None:
                root.destroyUserData('soulshot.layout_origin')
        else:
            root.setUserData('soulshot.layout_origin',before)
        raise
    finally: graph._busy=previous_busy


def organize(root,center,snapshot=None):
    """Use the same branch placement, boundary spacing and frame styling as shots."""
    if not root.userData('soulshot.base_version'): return
    origin=json.loads(root.userData('soulshot.layout_origin') or json.dumps(list(root.position())))
    root.setPosition(hou.Vector2((center,origin[1])))
    all_groups={}
    for section,*_ in SECTIONS:
        entry=graph.optional(root,role('input',section));end=graph.optional(root,role('terminal',section))
        if entry is None or end is None:
            continue  # Do not guess the wiring of artist-edited/deleted Base boundaries.
        all_groups[section]=(entry,end,graph.members(root,entry,end,'base',snapshot))
    count={}
    for _,_,nodes in all_groups.values():
        for node in nodes: count[node]=count.get(node,0)+1
    bottom=origin[1]+4
    frames=[]
    for section,title,color,_ in reversed(SECTIONS):
        if section not in all_groups: continue
        entry,end,nodes=all_groups[section]
        nodes={n for n in nodes if count[n]==1 or n in (entry,end)}
        positions=graph.section_positions(entry,end,nodes,snapshot)
        rows={}
        for node,(dx,dy) in sorted(positions.items(),key=lambda item:(item[1][1],item[1][0],item[0].name())):
            occupied=rows.setdefault(dy,[])
            while any(abs(dx-other)<2 for other in occupied):dx+=3
            occupied.append(dx);positions[node]=(dx,dy)
        height=max(5,max((-v[1] for v in positions.values()),default=0)+2.5)
        top=bottom+height
        frame=h.network(root).findNetworkBox(root.name()+'__box_base_'+section)
        if frame is not None:
            frame.setAutoFit(False)
            for item in tuple(frame.items()): frame.removeItem(item)
        graph._move(entry, center, top);entry.setColor(hou.Color((1,1,1)))
        for node,(dx,dy) in positions.items(): graph._move(node, center+dx, top+dy)
        graph._move(end, center, bottom);end.setColor(hou.Color((0,0,0)))
        h.box(root,'box_base_'+section,title,color,list(nodes))
        frame=h.network(root).findNetworkBox(root.name()+'__box_base_'+section)
        if frame is not None: frames.append(frame)
        bottom=top+4
    # Uniform widths centered on the Base, while keeping branch offsets intact.
    if frames:
        axis=center+.5
        width=max(10,2*max(max(axis-frame.position()[0],frame.position()[0]+frame.size()[0]-axis) for frame in frames))
        for frame in frames:
            if abs(frame.size()[0]-width)<0.01 and abs(frame.position()[0]-(center+.5-width/2))<0.01:
                continue
            items=[(n,hou.Vector2(tuple(n.position()))) for n in frame.items()]
            frame.setAutoFit(False)
            for node,_ in items: frame.removeItem(node)
            low=hou.Vector2((center+.5-width/2,frame.position()[1]))
            frame.setBounds(hou.BoundingRect(low,low+hou.Vector2((width,frame.size()[1]))))
            for node,position in items:
                node.setPosition(position)
                frame.addItem(node)
            label=h.network(root).findStickyNote(frame.name()+'__label')
            if label:
                label.setPosition(hou.Vector2((low[0]-8,low[1]+frame.size()[1]-label.size()[1])))
