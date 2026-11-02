"""Native Karma toggles are authoritative; read parameters, never cook stages."""
import hou
from dataclasses import replace
from . import houdini as h
from .graph import optional

# Verified on H22 Karma Render Settings. Unsupported parameters are omitted.
COMMON=(('albedo','Albedo'),('combineddiffuse','Diffuse'),('directdiffuse','Direct diffuse'),
        ('indirectdiffuse','Indirect diffuse'),('combinedglossyreflection','Reflection'),
        ('combinedemission','Emission'),('combinedvolume','Volume'),
        ('hitN','Normal'),('hitNg','Geometric normal'),('hitP','Position'),
        ('hitPz','Depth'),('motionvectors','Motion vectors'))
_watched={}
_catalog={}
_notify_pending=False


def available(root, shot_id):
    node=optional(root,'render_native:'+shot_id)
    if node is None: return []
    key=node.sessionId()
    if key not in _catalog:
        discover(root,shot_id)
    return available_node(node)


def available_node(node):
    key=node.sessionId()
    if key not in _catalog:discover_node(node)
    return [(name,label,bool(node.parm(name).evalAsInt())) for name,label in _catalog[key] if node.parm(name) is not None]


def discover(root,shot_id):
    node=optional(root,'render_native:'+shot_id)
    if node is None: return
    discover_node(node)


def is_output_option(name,label):
    text=' '.join(label.casefold().replace('_',' ').split())
    return (name=='dooutputcs' or text.startswith(('import render var','import render product',
            'split render product','split per lpe','omit lpe','lower case openexr','output color space')))


def category(parm):
    folders=list(parm.containingFolders())
    markers=[i for i,text in enumerate(folders) if any(word in text.casefold() for word in ('aov','render var','extra image plane'))]
    if markers and markers[-1]+1<len(folders):return ' / '.join(folders[markers[-1]+1:])
    label=parm.parmTemplate().label().casefold();name=parm.name()
    if name in ('hitN','hitNg','hitP','hitPz','motionvectors') or any(word in label for word in ('normal','depth','position','motion vector','uv','prim id')):return 'Utility'
    return 'Common'


def grouped_node(node,entries=None):
    groups={}
    for name,label,on in (available_node(node) if entries is None else entries):
        groups.setdefault(category(node.parm(name)),[]).append((name,label,on))
    return list(groups.items())


def discover_node(node):
    result=[];seen=set()
    # Discover every toggle in the native AOV folders, including newer builds.
    for parm in node.parms() if hasattr(node,'parms') else ():
        # Output colorspace is an image setting, not an AOV-selection switch.
        if is_output_option(parm.name(),parm.parmTemplate().label()):continue
        if parm.parmTemplate().type()!=hou.parmTemplateType.Toggle: continue
        folders=' / '.join(parm.containingFolders()).casefold()
        if any(token in folders for token in ('aov','render var','extra image plane')):
            result.append((parm.name(),parm.parmTemplate().label()))
            seen.add(parm.name())
    for name,label in COMMON:
        parm=node.parm(name)
        if name not in seen and parm is not None and parm.parmTemplate().type()==hou.parmTemplateType.Toggle:
            result.append((name,label))
    _catalog[node.sessionId()]=result


def crypto_state(root, shot_id):
    node=optional(root,'crypto:'+shot_id)
    if node is None or node.isBypassed(): return False,False
    return bool(node.parm('doprimcrypto').evalAsInt()), bool(node.parm('domtlcrypto').evalAsInt())


def summary(root,shot_id):
    node=optional(root,'render_native:'+shot_id)
    fields=_catalog.get(node.sessionId(),COMMON) if node is not None else ()
    names=[label for name,label in fields if node.parm(name) is not None and node.parm(name).evalAsInt()]
    prim,material=crypto_state(root,shot_id)
    if prim: names.append('Crypto primitives')
    if material: names.append('Crypto materials')
    return ', '.join(names) or 'No common AOVs'


_syncing=False


def seed(root):
    """Adopt the active shot once when upgrading an old project."""
    project = h._read(root)
    if project.settings_version != 0 and project.global_aovs is not None:
        return project
    project = h.load(root)
    if project.settings_version == 0:
        from .settings_houdini import adopt
        project = adopt(root)
    if project.global_aovs is not None:
        return project
    shots = sorted(project.shots, key=lambda s: s.id != project.active)
    source = next((shot for shot in shots if optional(root, 'render_native:' + shot.id) is not None), None)
    if source is None:
        return project
    project.global_aovs = {name: on for name, _, on in available(root, source.id)}
    project.crypto_primitives, project.crypto_materials = crypto_state(root, source.id)
    for shot in project.shots:
        shot.cryptomatte = project.crypto_primitives or project.crypto_materials
    h.save(root, project)
    return project


def sync_shot(root, shot, synchronize_comp=True):
    global _syncing
    project = seed(root)
    if project.global_aovs is None:
        return
    previous = _syncing
    _syncing = True
    try:
        node = h.tagged(root, 'render_native:' + shot.id)
        from .settings import resolve_shot_settings
        effective = resolve_shot_settings(project, shot)
        for name, value in effective["aovs"].items():
            # Old scenes may have captured this toggle in their AOV catalog.
            # Preserve existing image choices and creation-time ACEScg defaults.
            if name == 'dooutputcs':
                continue
            parm = node.parm(name)
            if parm is not None and parm.evalAsInt() != int(value):
                parm.set(int(value))
        prim, mat = effective["crypto"]["primitives"], effective["crypto"]["materials"]
        enabled = prim or mat
        shot.cryptomatte = enabled
        if project.shot(shot.id).cryptomatte != enabled:
            writable = h.load(root)
            writable.shot(shot.id).cryptomatte = enabled
            h.save(root, writable)
        h.ensure_cryptomatte(root, shot)
        crypto=optional(root,'crypto:'+shot.id)
        if crypto is not None:
            for name,value in (('doprimcrypto',prim),('domtlcrypto',mat)):
                parm=crypto.parm(name)
                if parm.evalAsInt()!=int(value):parm.set(int(value))
        if synchronize_comp:
            from .render_pipeline import link_comp
            link_comp(root,shot)
    finally:_syncing=previous


@h.construction
def apply(root,shot_id,values,primitives,materials):
    """Global selection; shot_id identifies only the native parameter catalog."""
    global _syncing
    from . import batch
    batch.assert_idle(h.tagged(root,'topnet'))
    supported={name for name,_,_ in available(root,shot_id)}
    if set(values)-supported:raise ValueError('An AOV parameter is unavailable in this Karma node.')
    if any(type(v) is not bool for v in values.values()):raise ValueError('AOV switches must be boolean.')
    from .migrations import transaction
    with hou.undos.group('Edit SoulShot project AOVs'),transaction(root):
        records=[]
        for shot in h.load(root).shots:
            native=optional(root,'render_native:'+shot.id)
            if native is not None:
                for name in values:
                    parm=native.parm(name)
                    if parm is not None:records.append((parm,parm.keyframes() if hasattr(parm,'keyframes') else (),parm.evalAsInt()))
            crypto=optional(root,'crypto:'+shot.id)
            if crypto is not None:
                for name in ('doprimcrypto','domtlcrypto'):
                    parm=crypto.parm(name);records.append((parm,parm.keyframes() if hasattr(parm,'keyframes') else (),parm.evalAsInt()))
        try:
            project=seed(root);project.global_aovs.update(values)
            project.crypto_primitives=bool(primitives);project.crypto_materials=bool(materials)
            from .settings import resolve_shot_settings
            for shot in project.shots:shot.cryptomatte=any(resolve_shot_settings(project,shot)['crypto'].values())
            h.save(root,project)
            for shot in project.shots:sync_shot(root,shot)
        except Exception:
            for parm,keys,value in records:
                parm.deleteAllKeyframes()
                if keys:parm.setKeyframes(keys)
                else:parm.set(value)
            raise

    h.notify()


_pending={}
_states={}
_generation=0


def clear():
    global _generation
    _generation+=1
    _pending.clear();_watched.clear();_states.clear();_catalog.clear()


def _native_values(node):
    role=node.userData(h.ROLE) or ''
    if role.startswith('crypto:'):
        from .pipeline import prior_bypass
        return dict(primitives=bool(node.parm('doprimcrypto').evalAsInt()),
                    materials=bool(node.parm('domtlcrypto').evalAsInt()),bypass=prior_bypass(node))
    return {name:on for name,_,on in available_node(node)}


def _adopt_changes(root,sid,dirty):
    """Native edits only update their metadata/crypto links, never activate a shot."""
    from .settings import resolve_shot_settings
    project=h.load(root);shot=project.shot(sid)
    before=shot.overrides.copy();baseline=resolve_shot_settings(project)
    native=h.tagged(root,'render_native:'+sid)
    values={key:bool(native.parm(key[5:]).evalAsInt()) for key in dirty if key.startswith('aovs.')}
    if any(key.startswith('crypto.') for key in dirty):
        crypto=optional(root,'crypto:'+sid)
        if crypto is not None:
            from .pipeline import prior_bypass
            off=prior_bypass(crypto)
            values.update({'crypto.primitives':not off and bool(crypto.parm('doprimcrypto').evalAsInt()),
                           'crypto.materials':not off and bool(crypto.parm('domtlcrypto').evalAsInt())})
    for key,on in values.items():
        group,name=key.split('.',1)
        if on==baseline[group].get(name):shot.overrides.pop(key,None)
        else:shot.overrides[key]=on
    if shot.overrides==before:return
    effective=resolve_shot_settings(project,shot)
    shot.cryptomatte=any(effective['crypto'].values())
    h.save(root,project)
    if any(key.startswith('crypto.') for key in dirty):_sync_native_crypto(root,shot)
    else:h.notify()


@h.construction
def _sync_native_crypto(root,shot):
    sync_shot(root,shot)


def _queue_changes(root,sid,dirty):
    key=(root.sessionId(),sid,_generation)
    if key in _pending:
        _pending[key].update(dirty);return
    _pending[key]=set(dirty)
    from PySide6 import QtCore
    def apply():
        changes=_pending.pop(key,None)
        if changes is None or key[2]!=_generation or h.scene_loading():return
        try:
            if root.userData(h.DATA):_adopt_changes(root,sid,changes)
        except hou.ObjectWasDeleted:return
        except Exception as exc:
            import traceback
            traceback.print_exc()
            root.setUserData('soulshot.aov_warning','Native AOV synchronization failed: '+str(exc))
            h.notify()
    QtCore.QTimer.singleShot(100,apply)


def watch(root):
    if not hasattr(hou,'nodeEventType'):return
    for shot in h._read(root).shots:
        for prefix in ('render_native:','crypto:'):
            node=optional(root,prefix+shot.id)
            if node is None or node.sessionId() in _watched:continue
            sid=node.sessionId();generation=_generation
            _states[sid]=_native_values(node)
            def changed(_node=node,_sid=sid,_watch_generation=generation,_shot_id=shot.id,_flag_event=hou.nodeEventType.FlagChanged,_parm_event=hou.nodeEventType.ParmTupleChanged,**kwargs):
                if _watch_generation!=_generation or h.scene_loading() or not root.userData(h.DATA):return
                if _node.userData(h.ROLE) not in ('render_native:'+_shot_id,'crypto:'+_shot_id):return
                event=kwargs.get('event_type')
                crypto=(_node.userData(h.ROLE) or '').startswith('crypto:')
                if event==_flag_event and not crypto:return
                parm=kwargs.get('parm_tuple')
                if event in (None,_parm_event) and parm is not None:
                    allowed={'doprimcrypto','domtlcrypto'} if crypto else set(_states.get(_sid,{}))
                    if parm.name() not in allowed:return
                old=_states.get(_sid,{})
                if not crypto and parm is not None and parm.name() in old:
                    values=dict(old);values[parm.name()]=bool(_node.parm(parm.name()).evalAsInt())
                else:values=_native_values(_node)
                _states[_sid]=values
                dirty={name for name,value in values.items() if old.get(name)!=value}
                if not dirty or _syncing or h._building:return
                from . import pipeline
                if pipeline._busy:return
                keys=({'crypto.'+name for name in dirty} if crypto else {'aovs.'+name for name in dirty})
                _queue_changes(root,_shot_id,keys)
            events=(hou.nodeEventType.ParmTupleChanged,)
            if prefix=='crypto:':events+=(hou.nodeEventType.FlagChanged,)
            node.addEventCallback(events,changed)
            _watched[sid]=changed
