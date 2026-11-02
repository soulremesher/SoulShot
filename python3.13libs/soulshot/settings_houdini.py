"""Native parameter discovery, conservative adoption and incremental settings sync.

No USD stage is cooked. Menu tokens are obtained from the installed node, not
from a duplicate list of denoiser names. Color/compression are creation defaults.
"""
import copy
import json
from contextlib import contextmanager
import hou
from . import houdini as h
from .settings import resolve_shot_settings, KARMA_DEFAULTS
from .graph import optional

APPLIED = 'soulshot.applied_settings'
_cpu_samples={}


def sampling_parm(node, engine):
    if engine == 'xpu': return h.parameter(node, ('pathtracedsamples',))
    # CPU Primary Samples is distinct from XPU path-traced samples.
    cached=_cpu_samples.get(node.sessionId())
    if cached is not None:
        parm=node.parm(cached)
        if parm is not None:return parm
    candidates=[parm for parm in node.parms()
                if parm.parmTemplate().label() in ('Primary Samples','Pixel Samples')
                and 'outline' not in (parm.name()+' / '+' / '.join(parm.containingFolders())).casefold()]
    if len(candidates)==1:
        if len(_cpu_samples)>256:_cpu_samples.clear()
        _cpu_samples[node.sessionId()]=candidates[0].name()
        return candidates[0]
    raise h.CompatibilityError(node.path()+': cannot uniquely discover CPU Primary Samples outside the outline controls.')


def denoisers(node):
    if node is None: return []
    parm = h.parameter(node, ('denoiser',))
    return [(token, label) for token, label in zip(parm.menuItems(), parm.menuLabels())
            if not is_off(token, label)]


def is_off(token, label=''):
    return token.casefold() in ('off', 'none', 'disabled', '') or label.casefold() in ('no denoiser', 'none', 'disabled', 'off')


def menu_token(parm):
    items = parm.menuItems()
    value = parm.eval()
    if isinstance(value, int):
        template = parm.parmTemplate()
        if hasattr(template, 'menuUseToken') and template.menuUseToken():
            return str(value)
        if 0 <= value < len(items): return items[value]
    return str(value)


def snapshot(node):
    engine = node.parm('engine').evalAsString()
    values = dict(engine=engine,
                  resolution=list(node.parmTuple('resolution').eval()),
                  pixel_aspect=node.parm('pixelAspectRatio').eval(),
                  samples=sampling_parm(node, engine).evalAsInt(),
                  min_samples=node.parm('oracle_minsamples').evalAsInt(),
                  variance_threshold=node.parm('oracle_variance').eval())
    parm = node.parm('denoiser');token = menu_token(parm)
    labels = dict(zip(parm.menuItems(), parm.menuLabels()))
    values.update(denoise=not is_off(token, labels.get(token, '')), denoiser=token if not is_off(token, labels.get(token,'')) else '')
    return values


def adopt(root,shot_ids=None):
    """Adopt legacy differences and later manual native edits without changing nodes.

    First adoption chooses the active shot deterministically as the quality
    baseline. Existing metadata wins for scene engine/resolution/AOV defaults.
    Later adoption compares native values with the last applied state, so a
    pending scene-default change cannot be mistaken for an artist override.
    """
    from . import aovs
    project = h.load(root)
    old = project.dumps()
    if project.settings_version not in (0,1):
        raise h.CompatibilityError('This project uses a newer scene-settings format. Update SoulShot first.')
    legacy = project.settings_version == 0
    shots = sorted((shot for shot in project.shots if legacy or shot_ids is None or shot.id in shot_ids),key=lambda s:(s.id!=project.active,s.id))
    records = [(shot, optional(root, 'render_native:' + shot.id)) for shot in shots]
    records = [(shot, node) for shot, node in records if node is not None]
    if legacy and records:
        first = snapshot(records[0][1])
        project.karma = {k: first[k] for k in KARMA_DEFAULTS}
        if project.global_aovs is None:
            source = records[0][0]
            project.global_aovs = {n: v for n, _, v in aovs.available(root, source.id)}
            project.crypto_primitives, project.crypto_materials = aovs.crypto_state(root, source.id)
    observed={}
    for shot, node in records:
        current = snapshot(node)
        observed[node.sessionId()]=current
        previous = json.loads(node.userData(APPLIED) or '{}')
        expected = resolve_shot_settings(project, shot)
        for key, value in current.items():
            if key == 'denoiser' and not current['denoise']: continue  # retain remembered method
            changed = (legacy and value != expected['karma'][key]) or (not legacy and key in previous and value != previous[key])
            if changed: shot.overrides['karma.' + key] = value
        if legacy:
            for name, _, on in aovs.available(root, shot.id):
                if name != 'dooutputcs' and on != expected['aovs'].get(name, on): shot.overrides['aovs.' + name] = on
            prim, mat = aovs.crypto_state(root, shot.id)
            for key, on in (('primitives', prim), ('materials', mat)):
                if on != expected['crypto'][key]: shot.overrides['crypto.' + key] = on
    project.settings_version = 1
    project.validate()
    if project.dumps() != old:
        if legacy and not root.userData('soulshot.settings_migration_backup'):
            root.setUserData('soulshot.settings_migration_backup', root.userData(h.DATA))
        h.save(root, project)
    for shot,node in records:
        encoded=json.dumps(observed[node.sessionId()])
        if node.userData(APPLIED)!=encoded:node.setUserData(APPLIED,encoded)
    return project


def apply_native(node, project, shot):
    """Apply resolved quality values. Called inside the existing node updater."""
    from .render_pipeline import choose
    values = resolve_shot_settings(project, shot)['karma']
    parm_values = [(sampling_parm(node, values['engine']), values['samples']),
                   (h.parameter(node, ('oracle_minsamples',)), values['min_samples']),
                   (h.parameter(node, ('oracle_variance',)), values['variance_threshold'])]
    for parm, value in parm_values:
        set_managed(parm, value)
    denoiser = h.parameter(node, ('denoiser',))
    if values['denoise']:
        choices = dict(denoisers(node))
        token = values['denoiser']
        if token not in choices:
            raise h.CompatibilityError(node.path() + ': selected denoiser is unavailable; choose an installed native denoiser in Scene Settings or the shot override.')
        if menu_token(denoiser) != token:
            assert_writable(denoiser)
            choose(denoiser, (token,), (choices[token],))
    else:
        labels=dict(zip(denoiser.menuItems(),denoiser.menuLabels()))
        if not is_off(menu_token(denoiser),labels.get(menu_token(denoiser),'')):
            assert_writable(denoiser)
            choose(denoiser, ('off', 'none', 'disabled'), ('No Denoiser', 'None', 'Disabled', 'Off'))
    encoded=json.dumps(snapshot(node))
    if node.userData(APPLIED)!=encoded:node.setUserData(APPLIED,encoded)


@contextmanager
def transaction(root,shot_ids=None):
    """Extend graph rollback to native quality, product and comp parameters."""
    from .migrations import transaction as graph_transaction
    records = []
    for node in h.managed_nodes(root):
        role = node.userData(h.ROLE) or ''
        if role.startswith(('render_native:', 'crypto:', 'comp_output:', 'preview:')) and (shot_ids is None or role.rsplit(':',1)[-1] in shot_ids):
            for parm in node.parms():
                keys = parm.keyframes()
                value = parm.unexpandedString() if parm.parmTemplate().type() == hou.parmTemplateType.String and not keys else parm.eval()
                records.append((parm, keys, value))
    fps = hou.fps()
    with graph_transaction(root):
        try: yield
        except Exception:
            set_fps(fps)
            for parm, keys, value in records:
                # Avoid touching parameters that never changed, including locked ones.
                if parm.keyframes() == keys and (keys or parm.eval() == value): continue
                parm.deleteAllKeyframes()
                if keys: parm.setKeyframes(keys)
                else: parm.set(value, follow_parm_reference=False)
            raise


@h.construction
def save_scene(root, updated):
    from . import aovs, batch
    batch.assert_idle(h.tagged(root, 'topnet'))
    updated.validate()
    before_adoption=h.load(root)
    before=adopt(root)
    for shot in updated.shots:
        if shot.overrides==before_adoption.shot(shot.id).overrides:
            shot.overrides=copy.deepcopy(before.shot(shot.id).overrides)
    if updated.settings_version==0:
        updated.karma={**before.karma,**updated.karma}
        updated.settings_version=1
    for shot in updated.shots:shot.cryptomatte=any(resolve_shot_settings(updated,shot)['crypto'].values())
    updated.validate()
    with hou.undos.group('SoulShot scene settings'), transaction(root):
        # Houdini has a single timebase. No setKeyframes/resampling or cache shift.
        if hou.fps() != updated.fps: set_fps(updated.fps)
        h.save(root, updated)
        for shot in updated.shots:
            old = resolve_shot_settings(before, before.shot(shot.id))
            new = resolve_shot_settings(updated, shot)
            if any(old[key] != new[key] for key in ('output_root','karma','aovs','crypto')):
                h.update_output_parameters(root, shot)
        h.publish_options(root)


def set_fps(value):
    # Preserve frame positions of animation and caches, not their duration in seconds.
    hou.setFps(value, modify_frame_count=False, preserve_keyframes=True, preserve_frame_start=True)


def assert_writable(parm):
    if parm.keyframes() or parm.getReferencedParm() != parm:
        raise h.CompatibilityError(parm.path() + ': animated/expression-driven native setting retained. Remove its native driver before editing this property in SoulShot.')


def set_managed(parm,value):
    if parm.eval() != value:
        assert_writable(parm)
        parm.set(value,follow_parm_reference=False)


def _interface_catalog(node=None):
    """Read the installed Karma interface before a project or shot exists.

    A temporary node supplies dynamic native menus. It is never connected or
    cooked, and is destroyed on every exit, including cancellation/errors.
    """
    from . import aovs
    temporary=None
    display_nodes=[]
    mode=hou.updateModeSetting() if node is None and hasattr(hou,'updateModeSetting') else None
    try:
        if mode is not None:hou.setUpdateMode(hou.updateMode.Manual)
        if node is None:
            stage=hou.node('/stage')
            if stage is None:raise h.CompatibilityError('Open a Solaris /stage network before initializing SoulShot.')
            display_nodes=[n for n in stage.children() if getattr(n,'isDisplayFlagSet',lambda:False)()]
            temporary=h.node_of(stage,('karmarendersettings','karmarenderproperties'),'__SoulShot_settings_catalog')
            node=temporary
            node.setDisplayFlag(False)
        engine=node.parm('engine')
        engines=[(token,label) for token,label in zip(engine.menuItems(),engine.menuLabels()) if token in ('xpu','cpu')]
        # Older native interfaces can expose an unenumerated string property.
        if not engines:engines=[('xpu','Karma XPU'),('cpu','Karma CPU')]
        entries=aovs.available_node(node)
        return dict(engines=engines,denoisers=denoisers(node),aovs=entries,aov_groups=aovs.grouped_node(node,entries))
    finally:
        if temporary is not None:
            aovs._catalog.pop(temporary.sessionId(),None)
            temporary.destroy()
            for original in display_nodes:original.setDisplayFlag(True)
        if mode is not None:hou.setUpdateMode(mode)


def interface_catalog(node=None):
    if node is not None:return _interface_catalog(node)
    from contextlib import nullcontext
    with getattr(hou.undos,'disabler',nullcontext)():
        return _interface_catalog()


def clear_native_cache():
    _cpu_samples.clear()
