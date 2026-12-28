"""Section-only inheritance through native layer breaks and stripped merges.

The export contains authored opinions, not the source's fully composed stage.
The recipient's local edits are stronger. No USD is flattened in Python.
"""
import hou
from . import houdini as h
from .graph import optional
from .model import slug

SUPPORTED=('layout','shading','lighting')


def validate(project):
    from .model import validate_inheritance_cycles
    by_id={s.id:s for s in project.shots}
    for sid in by_id:
        for section in by_id[sid].inherit:
            if section not in SUPPORTED:
                raise ValueError('Unsupported inherited section: '+section)
    validate_inheritance_cycles(by_id)


def merge(node):
    h.set_menu(h.parameter(node,('mergestyle',)),('Separate Layers',))
    h.parameter(node,('striplayerbreaks',)).set(1)


def ensure(root,shot,section):
    if not h.is_flat(root):
        raise ValueError('Section inheritance requires a flat SoulShot graph.')
    role=lambda key:'inherit:'+section+':'+key+':'+shot.id
    export=optional(root,role('export'))
    if export:
        for key in ('base','break','local','composed'):
            if optional(root,role(key)) is None:
                raise ValueError('Missing inheritance helper in '+shot.name+' '+section+'. Restore it with Undo or from a saved HIP.')
        return export
    if any(optional(root,role(k)) for k in ('base','break','local','composed')):
        raise ValueError('Incomplete inheritance helpers in '+shot.name+' '+section+'. Restore the deleted helper before editing inheritance.')
    entry=h.tagged(root,section+':'+shot.id)
    output=h.tagged(root,'terminal:'+section+':'+shot.id)
    old=output.inputs()[0] if output.inputs() else None
    if old is None: raise ValueError('Reconnect '+output.name()+' before enabling inheritance.')
    # Save every direct local consumer, including side branches.
    consumers=[(n,i) for n in h.network(root).children() for i,v in enumerate(n.inputs()) if v==entry]
    made=[]
    def create(kind,key,source,dx,dy):
        n=h.make(root,root,(kind,),slug(shot.name)+'_'+section.upper()+'_'+key.upper(),role(key),source)
        n.setPosition(entry.position()+hou.Vector2((dx,dy)));made.append(n);return n
    try:
        base=create('merge','base',entry,-3,-2);merge(base)
        boundary=create('layerbreak','break',base,0,-2)
        local=create('null','local',old,0,-6)
        export=create('merge','export',local,-3,-8);merge(export)
        composed=create('merge','composed',entry,0,-10);merge(composed)
        composed.setInput(1,export)
        for n,i in consumers: n.setInput(i,boundary)
        if old==entry: local.setInput(0,boundary)
        output.setInput(0,composed)
        return export
    except Exception:
        for n,i in consumers: n.setInput(i,entry)
        output.setInput(0,old)
        for n in reversed(made):
            try:n.destroy()
            except Exception:pass
        h._node_cache.clear()
        raise


def sync(root):
    """Roll back graph changes if a native parameter/type is unavailable."""
    before=set(h.network(root).children())
    wires={n:n.inputs() for n in before}
    saved=[]
    for node in before:
        if (node.userData(h.ROLE) or '').startswith('inherit:'):
            for name in ('loppath','layerbreak','createoptionsblock','optioncount','optionname1','optiontype1','optionstrvalue1'):
                parm=node.parm(name)
                if parm is None or getattr(parm,'isLocked',lambda:False)():continue
                keys=parm.keyframes() if hasattr(parm,'keyframes') else ()
                is_str=parm.parmTemplate().type()==hou.parmTemplateType.String and not keys
                val=parm.unexpandedString() if is_str else parm.eval()
                saved.append((parm,keys,val,is_str))
    try:
        _sync(root)
    except Exception:
        for node,inputs in wires.items():
            for index,src in enumerate(inputs):
                if (node.inputs()[index] if index<len(node.inputs()) else None)!=src:
                    node.setInput(index,src)
            for index in range(len(node.inputs())-1,len(inputs)-1,-1):
                node.setInput(index,None)
        for parm,keys,value,is_str in saved:
            if getattr(parm,'isLocked',lambda:False)():continue
            if keys:
                if parm.keyframes()!=keys:
                    parm.deleteAllKeyframes();parm.setKeyframes(keys)
            elif value is not None:
                if hasattr(parm,'keyframes') and parm.keyframes():parm.deleteAllKeyframes()
                try:parm.set(value,follow_parm_reference=False)
                except TypeError:parm.set(value)
        for node in reversed(tuple(n for n in h.network(root).children() if n not in before)):
            try:node.destroy()
            except Exception:pass
        h._node_cache.clear()
        raise


def _set_if_changed(parm, value):
    try:
        current = parm.unexpandedString() if isinstance(value, str) else parm.eval()
    except Exception:
        current = None
    if current != value:
        try:
            parm.set(value, follow_parm_reference=False)
        except TypeError:
            parm.set(value)


@h.role_scoped
def _sync(root):
    project=h.load(root);validate(project)
    visiting=set()
    def apply(shot,section):
        key=(shot.id,section)
        if key in visiting: return
        visiting.add(key)
        source_id=shot.inherit.get(section)
        role=lambda part:'inherit:'+section+':'+part+':'+shot.id
        export=optional(root,role('export'))
        if not source_id and not export: return
        export=ensure(root,shot,section)
        base=h.tagged(root,role('base'));local=h.tagged(root,role('local'))
        if source_id:
            source=project.shot(source_id)
            apply(source,section)
            source_export=ensure(root,source,section)
            fetch=optional(root,role('fetch'))
            if fetch is None:
                fetch=h.make(root,root,('fetch',),slug(shot.name)+'_'+section.upper()+'_SOURCE',role('fetch'))
                fetch.setPosition(base.position()+hou.Vector2((-3,2)))
            _set_if_changed(h.parameter(fetch,('loppath',)),source_export.path())
            _set_if_changed(h.parameter(fetch,('layerbreak',)),0)
            context=optional(root,role('context'))
            if context is None:
                context=h.make(root,root,('editcontextoptions',),slug(shot.name)+'_'+section.upper()+'_SOURCE_CONTEXT',role('context'),fetch)
                context.setPosition(fetch.position()+hou.Vector2((0,-2)))
            _set_if_changed(h.parameter(context,('createoptionsblock',)),0)
            _set_if_changed(h.parameter(context,('optioncount',)),1)
            _set_if_changed(h.parameter(context,('optionname1',)),project.option)
            _set_if_changed(h.parameter(context,('optiontype1',)),'string')
            _set_if_changed(h.parameter(context,('optionstrvalue1',)),source.id)
            base.setInput(1,context)
            export.setInput(0,context);export.setInput(1,local)
        else:
            base.setInput(1,None)
            export.setInput(0,local);export.setInput(1,None)
    for shot in project.shots:
        for section in SUPPORTED: apply(shot,section)


def copy_render_settings(root,source_id,target_id):
    """Explicit one-time native parameter copy, retaining destination identity."""
    from . import render_settings
    return render_settings.copy_render_settings(root,source_id,target_id)
