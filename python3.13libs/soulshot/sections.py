"""Native section defaults and a non-destructive Shading migration."""
import json
import hou
from . import houdini as h
from .model import slug
from .graph import optional


def configure_starter(node, kind, preset=None):
    """Configure only freshly created convenience nodes."""
    if kind=='prune':
        h.parameter(node,('num_rules',)).set(0)
        h.parameter(node,('pruneunselected',)).set(0)
    elif kind=='materiallibrary':
        h.parameter(node,('materials',)).set(0)
    elif kind=='materiallinker':
        h.parameter(node,('num_links',)).set(0)
        h.parameter(node,('num_files',)).set(0)
    elif kind=='light':
        labels=('Rectangle','Rectangle Light') if preset=='AREA_LIGHT' else ('Point','Point Light')
        h.set_menu(h.parameter(node,('lighttype',),('Type',)),labels)
        spotlight=h.parameter(node,('spotlightenable','coneenable','shapingenable'),('Spotlight',),required=preset=='SPOT_LIGHT')
        if spotlight is not None: spotlight.set(1 if preset=='SPOT_LIGHT' else 0)
        h.parameter(node,('primpath',),('Primitive Path',)).set('/lights/$OS')
        node.bypass(True)
    elif kind in ('karmaphysicalsky','domelight','reference'):
        node.bypass(True)


def defaults(root, shot, section):
    """Explicitly restore only missing starters, before the local OUT."""
    specs={'layout':(('prune','PRUNE'),),
           'shading':(('materiallibrary','MATERIALS'),('materiallinker','ASSIGN_MATERIALS')),
           'lighting':(('light','SPOT_LIGHT'),('light','AREA_LIGHT'),('light','POINT_LIGHT'))}
    output=optional(root,'inherit:'+section+':local:'+shot.id) or h.tagged(root,'terminal:'+section+':'+shot.id)
    owner=h._read(root).id
    created=[]
    previous=output.inputs()[0] if output.inputs() else None
    original=previous
    if previous is None:
        previous=optional(root,'inherit:'+section+':break:'+shot.id) or h.tagged(root,section+':'+shot.id)
    try:
        for index,(kind,label) in enumerate(specs.get(section,())):
            role='starter:'+section+':'+label+':'+shot.id
            if any(n.userData(h.OWNER)==owner and n.userData(h.ROLE)==role for n in h.managed_nodes(root)): continue
            node=h.make(root,root,(kind,),slug(shot.name)+'_'+label,role,previous)
            created.append(node)
            configure_starter(node,kind,label)
            if previous is not None:
                node.setPosition(previous.position()+hou.Vector2((0,-2)))
            previous=node
        if created:
            output.setInput(0,previous)
            output.setPosition(previous.position()+hou.Vector2((0,-2)))
    except Exception:
        output.setInput(0,original)
        for node in reversed(created):
            try: node.destroy()
            except hou.ObjectWasDeleted: pass
        h._node_cache.clear()
        raise
    return created


def reorder(root):
    """Migrate section boundaries once; preserve the artist chains inside them."""
    if root.userData('soulshot.flow_order')=='2' or not h.is_flat(root): return
    from . import graph
    project=h.load(root)
    switches={name:h.tagged(root,'switch:'+name) for name,*_ in h.SECTIONS}
    plan={}
    for section,old,new in (('camera_anim','shading','layout'),
                            ('shading','layout','lighting'),('render','lighting','shading')):
        entries=[h.tagged(root,('input:camera_anim:' if section=='camera_anim' else
                               'render_input:' if section=='render' else section+':')+s.id)
                 for s in project.shots]
        if section!='render': entries.append(switches[section])
        for entry in entries:
            node=entry;seen=set()
            while node is not None and node not in seen:
                seen.add(node)
                source=node.inputs()[0] if node.inputs() else None
                if source==switches[new]: break
                if source==switches[old]:
                    key=(node,0)
                    if key in plan and plan[key][1]!=switches[new]:
                        raise ValueError('Shared section boundary needs manual ordering: '+node.path())
                    plan[key]=(source,switches[new]);break
                if source is None or source in switches.values():
                    raise ValueError('Cannot safely reorder section boundary: '+entry.path())
                node=source
            else:
                raise ValueError('Cyclic section boundary: '+entry.path())
    previous=graph._busy;graph._busy=True
    prev_order=root.userData('soulshot.flow_order')
    try:
        for node,index in plan: node.setInput(index,None)
        for (node,index),(_,source) in plan.items(): node.setInput(index,source)
        graph.remember(root)
        root.setUserData('soulshot.flow_order','2')
    except Exception:
        if prev_order is None:
            if root.userData('soulshot.flow_order') is not None: root.destroyUserData('soulshot.flow_order')
        else:
            root.setUserData('soulshot.flow_order',prev_order)
        for node,index in plan: node.setInput(index,None)
        for (node,index),(source,_) in plan.items(): node.setInput(index,source)
        raise
    finally:
        graph._busy=previous


def upgrade(root):
    if not h.is_flat(root) or optional(root,'switch:shading') is not None: return
    # A deleted switch in an already upgraded graph is not a legacy migration.
    if root.userData('soulshot.shading_version') or any(
            (n.userData(h.ROLE) or '').startswith(('shading:','terminal:shading:'))
            for n in h.network(root).children()):
        return
    project=h.load(root)
    layout=h.tagged(root,'switch:lighting')
    consumers=[(n,i) for n in h.network(root).children() for i,v in enumerate(n.inputs()) if v==layout]
    before=set(h.network(root).children())
    try:
        switch=h.make(root,root,('switch',),'SWITCH_SHADING','switch:shading',layout)
        template=hou.StringParmTemplate('ss_shot_ids','Soul Shot IDs',1,default_value=('[]',))
        template.hide(True)
        group=switch.parmTemplateGroup();group.append(template);switch.setParmTemplateGroup(group)
        switch.parm('ss_shot_ids').set('[]')
        h.parameter(switch,('input',)).setExpression(
            '(__import__("json").loads(hou.evalParm("ss_shot_ids")).index('
            f'hou.contextOption({project.option!r})) + 1) if hou.contextOption({project.option!r}) '
            'in __import__("json").loads(hou.evalParm("ss_shot_ids")) else 0',hou.exprLanguage.Python)
        for index,shot in enumerate(project.shots,1):
            h.add_flat_section(root,shot,'shading','SHADING',-7,(.29,.24,.34),index,layout,False,None)
        for node,index in consumers: node.setInput(index,switch)
        root.setUserData('soulshot.shading_version','1')
    except Exception:
        for node,index in consumers: node.setInput(index,layout)
        for node in set(h.network(root).children())-before:
            try: node.destroy()
            except hou.ObjectWasDeleted: pass
        h._node_cache.clear()
        raise
