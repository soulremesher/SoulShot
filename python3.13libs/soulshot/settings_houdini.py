"""Native parameter discovery, conservative adoption and incremental settings sync.

No USD stage is cooked. Menu tokens are obtained from the installed node, not
from a duplicate list of denoiser names. Color/compression are creation defaults.
"""
import copy
import json
import math
from contextlib import contextmanager
import hou
from . import houdini as h
from .settings import resolve_shot_settings, KARMA_DEFAULTS
from .graph import optional

APPLIED = 'soulshot.applied_settings'
_cpu_samples={}
_catalog_cache=None
_NON_VALUE_TEMPLATE_NAMES=('Button','Folder','FolderSet','Label','Separator','Data','String')
_NON_VALUE_TX_NAMES=('Button','Folder','FolderSet','Label','Separator','Data')
_NON_VALUE_TYPES_CACHE={}


def _set_parm(parm, value):
    try:parm.set(value, follow_parm_reference=False)
    except TypeError:parm.set(value)


def _menu_choices(parm):
    if parm is None:return []
    try:
        return list(zip(parm.menuItems(), parm.menuLabels()))
    except (AttributeError, getattr(hou, 'OperationFailed', AttributeError)):
        return []


def _is_non_value(parm, names=_NON_VALUE_TEMPLATE_NAMES):
    template=parm.parmTemplate()
    t=template.type() if hasattr(template,'type') else None
    types=getattr(hou,'parmTemplateType',None)
    if types is None or t is None:return False
    cache_key=(id(types),names)
    cached=_NON_VALUE_TYPES_CACHE.get(cache_key)
    if cached is None:
        cached=frozenset(getattr(types,name) for name in names if hasattr(types,name))
        if len(_NON_VALUE_TYPES_CACHE)>16:_NON_VALUE_TYPES_CACHE.clear()
        _NON_VALUE_TYPES_CACHE[cache_key]=cached
    return t in cached


def sampling_parm(node, engine):
    if engine == 'xpu': return h.parameter(node, ('pathtracedsamples',))
    # CPU Primary Samples is distinct from XPU path-traced samples.
    cached=_cpu_samples.get(node.sessionId())
    if cached is not None:
        parm=node.parm(cached)
        if parm is not None:return parm
    candidates=[parm for parm in node.parms()
                if parm.parmTemplate().label() in ('Primary Samples','Pixel Samples')
                and not _is_non_value(parm)
                and 'outline' not in (parm.name()+' / '+' / '.join(parm.containingFolders())).casefold()]
    int_type=getattr(getattr(hou,'parmTemplateType',None),'Int',None)
    if int_type is not None and len(candidates)>1:
        int_only=[p for p in candidates if p.parmTemplate().type()==int_type]
        if int_only:candidates=int_only
    if len(candidates)==1:
        if len(_cpu_samples)>256:_cpu_samples.clear()
        _cpu_samples[node.sessionId()]=candidates[0].name()
        return candidates[0]
    raise h.CompatibilityError(node.path()+': cannot uniquely discover CPU Primary Samples outside the outline controls.')


def denoisers(node):
    if node is None: return []
    parm = h.parameter(node, ('denoiser',))
    return [(token, label) for token, label in _menu_choices(parm)
            if not is_off(token, label)]


def is_off(token, label=''):
    return token.casefold() in ('off', 'none', 'disabled', '') or label.casefold() in ('no denoiser', 'none', 'disabled', 'off')


def menu_token(parm):
    choices = _menu_choices(parm)
    items = [token for token, _ in choices]
    value = parm.eval()
    if isinstance(value, int):
        template = parm.parmTemplate()
        if getattr(template, 'menuUseToken', lambda: False)():
            return str(value)
        if 0 <= value < len(items): return items[value]
    return str(value)


def snapshot(node):
    engine_parm=h.parameter(node,('engine',))
    engine = engine_parm.evalAsString()
    res=node.parmTuple('resolution')
    if res is None:raise h.CompatibilityError(node.path()+': missing resolution tuple')
    values = dict(engine=engine,
                  resolution=list(res.eval()),
                  pixel_aspect=h.parameter(node,('pixelAspectRatio',)).eval(),
                  samples=sampling_parm(node, engine).evalAsInt(),
                  min_samples=h.parameter(node,('oracle_minsamples',)).evalAsInt(),
                  variance_threshold=h.parameter(node,('oracle_variance',)).eval())
    parm = h.parameter(node,('denoiser',));token = menu_token(parm)
    labels = dict(_menu_choices(parm))
    values.update(denoise=not is_off(token, labels.get(token, '')), denoiser=token if not is_off(token, labels.get(token,'')) else '')
    return values


def _sanitize_karma(values, defaults=KARMA_DEFAULTS):
    clean=dict(values)
    samples=clean.get('samples', defaults['samples'])
    clean['samples']=max(1, int(samples)) if isinstance(samples, (int, float)) and math.isfinite(samples) else defaults['samples']
    min_samples=clean.get('min_samples', defaults['min_samples'])
    clean['min_samples']=min(max(1, int(min_samples)) if isinstance(min_samples, (int, float)) and math.isfinite(min_samples) else 1, clean['samples'])
    variance=clean.get('variance_threshold', defaults['variance_threshold'])
    clean['variance_threshold']=float(variance) if isinstance(variance, (int, float)) and math.isfinite(variance) and variance > 0 else defaults['variance_threshold']
    aspect=clean.get('pixel_aspect', 1.0)
    clean['pixel_aspect']=float(aspect) if isinstance(aspect, (int, float)) and math.isfinite(aspect) and aspect > 0 else 1.0
    if clean.get('denoise') and not clean.get('denoiser'):
        clean['denoise']=False
    return clean


def adopt(root,shot_ids=None):
    """Adopt legacy differences and later manual native edits without changing nodes.

    First adoption chooses the active shot deterministically as the quality
    baseline. Existing metadata wins for scene engine/resolution/AOV defaults.
    Later adoption compares native values with the last applied state, so a
    pending scene-default change cannot be mistaken for an artist override.
    """
    from . import aovs
    selected_ids=None if shot_ids is None else set(shot_ids)
    project = h.load(root)
    old = project.dumps()
    if project.settings_version not in (0,1):
        raise h.CompatibilityError('This project uses a newer scene-settings format. Update SoulShot first.')
    legacy = project.settings_version == 0
    shots = sorted((shot for shot in project.shots if legacy or selected_ids is None or shot.id in selected_ids),key=lambda s:(s.id!=project.active,s.id))
    records = [(shot, optional(root, 'render_native:' + shot.id)) for shot in shots]
    records = [(shot, node) for shot, node in records if node is not None]
    if legacy and records:
        first = _sanitize_karma(snapshot(records[0][1]))
        project.karma = {k: first[k] for k in KARMA_DEFAULTS}
        if project.global_aovs is None:
            source = records[0][0]
            project.global_aovs = {n: v for n, _, v in aovs.available(root, source.id)}
            project.crypto_primitives, project.crypto_materials = aovs.crypto_state(root, source.id)
    observed={}
    baseline = resolve_shot_settings(project)
    for shot, node in records:
        raw_current = snapshot(node)
        current = _sanitize_karma(raw_current)
        observed[node.sessionId()]=raw_current
        try:
            previous = json.loads(node.userData(APPLIED) or '{}')
            if not isinstance(previous, dict):
                previous = {}
        except (ValueError, TypeError):
            previous = {}
        expected = resolve_shot_settings(project, shot)
        for key, value in current.items():
            if key == 'denoiser' and not current['denoise']: continue  # retain remembered method
            changed = (legacy and value != expected['karma'][key]) or (not legacy and key in previous and raw_current.get(key) != previous[key])
            if changed:
                if value == baseline['karma'][key]:
                    shot.overrides.pop('karma.' + key, None)
                else:
                    shot.overrides['karma.' + key] = value
        eff_samples = shot.overrides.get('karma.samples', baseline['karma']['samples'])
        eff_min = shot.overrides.get('karma.min_samples', baseline['karma']['min_samples'])
        if eff_min > eff_samples:
            if eff_samples == baseline['karma']['min_samples']:
                shot.overrides.pop('karma.min_samples', None)
            else:
                shot.overrides['karma.min_samples'] = eff_samples
        if legacy:
            for name, _, on in aovs.available(root, shot.id):
                if name != 'dooutputcs' and on != expected['aovs'].get(name, on): shot.overrides['aovs.' + name] = on
            prim, mat = aovs.crypto_state(root, shot.id)
            for key, on in (('primitives', prim), ('materials', mat)):
                if on != expected['crypto'][key]: shot.overrides['crypto.' + key] = on
            shot.cryptomatte = any(resolve_shot_settings(project, shot)['crypto'].values())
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
        labels=dict(_menu_choices(denoiser))
        if not is_off(menu_token(denoiser),labels.get(menu_token(denoiser),'')):
            assert_writable(denoiser)
            choose(denoiser, ('off', 'none', 'disabled'), ('No Denoiser', 'None', 'Disabled', 'Off'))
    encoded=json.dumps(snapshot(node))
    if node.userData(APPLIED)!=encoded:node.setUserData(APPLIED,encoded)


@contextmanager
def transaction(root,shot_ids=None):
    """Extend graph rollback to native quality, product and comp parameters."""
    from .migrations import transaction as graph_transaction
    selected_ids=None if shot_ids is None else set(shot_ids)
    records = []
    container_children=[]
    user_data_records=[]
    tracked_prefixes=('render_native:','render:','crypto:','comp_input:','comp_output:','preview:')
    for node in h.managed_nodes(root):
        role = node.userData(h.ROLE) or ''
        if role.startswith(('comp:',)) and (selected_ids is None or role.rsplit(':',1)[-1] in selected_ids):
            container_children.append((node, set(node.children())))
        elif role == 'preview_outputs':
            container_children.append((node, set(node.children())))
        if role.startswith(tracked_prefixes) and (selected_ids is None or role.rsplit(':',1)[-1] in selected_ids):
            for key in ('soulshot.render_fields','soulshot.applied_settings','soulshot.crypto_expression','soulshot.comp_source','soulshot.comp_timing_warning','soulshot.preview_manifest','soulshot.preview_manifest_resolved','soulshot.preview_manual_picture','soulshot.preview_root'):
                user_data_records.append((node, key, node.userData(key)))
            for parm in node.parms():
                if getattr(parm,'isLocked',lambda:False)() or _is_non_value(parm,_NON_VALUE_TX_NAMES):
                    continue
                keys = parm.keyframes() if hasattr(parm,'keyframes') else ()
                is_string = parm.parmTemplate().type() == hou.parmTemplateType.String and not keys
                if keys:
                    value = None
                elif is_string:
                    value = parm.unexpandedString()
                else:
                    try:value = parm.eval()
                    except Exception:continue
                records.append((parm, keys, value, is_string))
    fps = hou.fps()
    with graph_transaction(root):
        try: yield
        except Exception:
            if hou.fps() != fps:
                set_fps(fps)
            for parent_node, before_kids in reversed(container_children):
                try:
                    for child in reversed(tuple(parent_node.children())):
                        if child not in before_kids:
                            try:child.destroy()
                            except Exception:pass
                except Exception:pass
            for node, key, val in reversed(user_data_records):
                try:
                    if val is None:
                        if node.userData(key) is not None:
                            node.destroyUserData(key)
                    else:node.setUserData(key,val)
                except Exception:pass
            for parm, keys, value, is_string in records:
                try:
                    if getattr(parm,'isLocked',lambda:False)():continue
                    cur_keys = parm.keyframes() if hasattr(parm,'keyframes') else ()
                    if cur_keys == keys:
                        if keys:continue
                        try:
                            cur_val = parm.unexpandedString() if is_string else parm.eval()
                            if cur_val == value:continue
                        except Exception:pass
                    parm.deleteAllKeyframes()
                    if keys: parm.setKeyframes(keys)
                    else: _set_parm(parm, value)
                except Exception:
                    continue
            for scope in h._role_scopes.values():
                roles=scope.get('roles')
                if roles:
                    for key in [k for k,v in roles.items() if getattr(v,'destroyed',False)]:
                        roles.pop(key,None)
            h._node_cache.clear()
            raise


@h.construction
def save_scene(root, updated):
    from . import aovs, batch
    batch.assert_idle(h.tagged(root, 'topnet'))
    working = copy.deepcopy(updated)
    working.validate()
    with hou.undos.group('SoulShot scene settings'), transaction(root):
        before_adoption = h.load(root)
        before = adopt(root)
        for shot in working.shots:
            prior_shot = before_adoption.find_shot(shot.id)
            if prior_shot is not None and shot.overrides == prior_shot.overrides:
                adopted_shot = before.find_shot(shot.id)
                if adopted_shot is not None:
                    shot.overrides = copy.deepcopy(adopted_shot.overrides)
        if working.settings_version == 0:
            working.karma = {**before.karma, **working.karma}
            working.settings_version = 1
        if working.global_aovs is None and before.global_aovs is not None:
            working.global_aovs = copy.deepcopy(before.global_aovs)
            working.crypto_primitives = before.crypto_primitives
            working.crypto_materials = before.crypto_materials
        for shot in working.shots:
            shot.cryptomatte = any(resolve_shot_settings(working, shot)['crypto'].values())
        if working.name != before.name and working.key == before.key:
            from .model import slug
            working.key = slug(working.name)
        working.validate()
        # Houdini has a single timebase. No setKeyframes/resampling or cache shift.
        if hou.fps() != working.fps: set_fps(working.fps)
        root_renamed = False
        renamed_containers = False
        renamed_boxes = []
        renamed_notes = []
        try:
            if working.name != before.name:
                from .model import slug
                new_slug = slug(working.name)
                old_root_name = root.name()
                if old_root_name.startswith('OUT_BASE_') and old_root_name != 'OUT_BASE_' + new_slug:
                    root.setName('OUT_BASE_' + new_slug, unique_name=True)
                    root_renamed = root.name() != old_root_name
                    renamed_containers = renamed_containers or root_renamed
                    if root_renamed and h.is_flat(root):
                        net = h.network(root)
                        old_prefix = old_root_name + '__'
                        new_prefix = root.name() + '__'
                        for box in tuple(net.networkBoxes()):
                            if box.name().startswith(old_prefix):
                                old_bname = box.name()
                                if hasattr(box, 'setName'):
                                    box.setName(new_prefix + old_bname[len(old_prefix):])
                                    renamed_boxes.append((box, old_bname))
                                else:
                                    box.destroy()
                        if hasattr(net, 'stickyNotes'):
                            notes = tuple(net.stickyNotes())
                        else:
                            notes = tuple(getattr(net, 'notes', ()))
                        for note in notes:
                            if note.name().startswith(old_prefix):
                                old_nname = note.name()
                                if hasattr(note, 'setName'):
                                    note.setName(new_prefix + old_nname[len(old_prefix):])
                                    renamed_notes.append((note, old_nname))
                                else:
                                    note.destroy()
                for role, prefix in (('topnet', 'BATCH_'), ('preview_outputs', 'PREVIEW_')):
                    container = optional(root, role)
                    if container is not None and container.name().startswith(prefix) and container.name() != prefix + new_slug:
                        prev_name = container.name()
                        container.setName(prefix + new_slug, unique_name=True)
                        if container.name() != prev_name:
                            renamed_containers = True
            h.save(root, working)
            scene_output_changed = working.key != before.key or working.name != before.name
            for shot in working.shots:
                prior = before.find_shot(shot.id)
                old = resolve_shot_settings(before, prior) if prior is not None else None
                new = resolve_shot_settings(working, shot)
                if old is None or scene_output_changed or any(old[key] != new[key] for key in ('output_root','karma','aovs','crypto')):
                    h.update_output_parameters(root, shot, legacy_project=before)
            if renamed_containers:
                for node in h.managed_nodes(root):
                    role = node.userData(h.ROLE) or ''
                    if role.startswith(('batch_render:', 'batch_comp:', 'batch_preview:')):
                        external = node.parm('useexternalhip')
                        if external is not None and external.evalAsInt():
                            continue
                        shot_id = role.rsplit(':', 1)[-1]
                        target_role = ('render:' if role.startswith('batch_render:') else
                                       'comp_output:' if role.startswith('batch_comp:') else 'preview:') + shot_id
                        target = optional(root, target_role)
                        ropparm = node.parm('roppath')
                        if target is not None and ropparm is not None and ropparm.unexpandedString() != target.path():
                            ropparm.set(target.path())
                if root_renamed:
                    h.organize(root)
            h.publish_options(root)
        except Exception:
            for box, old_bname in renamed_boxes:
                try: box.setName(old_bname)
                except Exception: pass
            for note, old_nname in renamed_notes:
                try: note.setName(old_nname)
                except Exception: pass
            raise


def set_fps(value):
    # Preserve frame positions of animation and caches, not their duration in seconds.
    hou.setFps(value, modify_frame_count=False, preserve_keyframes=True, preserve_frame_start=True)


def assert_writable(parm):
    if getattr(parm, 'isLocked', lambda: False)():
        raise h.CompatibilityError(parm.path() + ': parameter is locked. Unlock it before editing this property in SoulShot.')
    if parm.keyframes() or parm.getReferencedParm() != parm:
        raise h.CompatibilityError(parm.path() + ': animated/expression-driven native setting retained. Remove its native driver before editing this property in SoulShot.')


def set_managed(parm,value):
    if parm.eval() != value:
        assert_writable(parm)
        _set_parm(parm, value)


def _interface_catalog(node=None):
    """Read the installed Karma interface before a project or shot exists.

    A temporary node supplies dynamic native menus. It is never connected or
    cooked, and is destroyed on every exit, including cancellation/errors.
    """
    from . import aovs
    temporary=None
    display_nodes=[]
    mode=hou.updateModeSetting() if node is None and hasattr(hou,'updateModeSetting') else None
    building=False
    try:
        if mode is not None:hou.setUpdateMode(hou.updateMode.Manual)
        if node is None:
            stage=hou.node('/stage')
            if stage is None:raise h.CompatibilityError('Open a Solaris /stage network before initializing SoulShot.')
            display_nodes=[n for n in stage.children() if getattr(n,'isDisplayFlagSet',lambda:False)()]
            h._building+=1;building=True
            temporary=h.node_of(stage,('karmarendersettings','karmarenderproperties'),'__SoulShot_settings_catalog')
            node=temporary
            node.setDisplayFlag(False)
        engine=node.parm('engine')
        engines=[(token,label) for token,label in _menu_choices(engine) if token in ('xpu','cpu')]
        # Older native interfaces can expose an unenumerated string property.
        if not engines:engines=[('xpu','Karma XPU'),('cpu','Karma CPU')]
        entries=aovs.available_node(node)
        return dict(engines=engines,denoisers=denoisers(node),aovs=entries,aov_groups=aovs.grouped_node(node,entries))
    finally:
        if temporary is not None:
            aovs._catalog.pop(temporary.sessionId(),None)
            temporary.destroy()
            for original in display_nodes:
                try:original.setDisplayFlag(True)
                except Exception:pass
        if building:h._building=max(0,h._building-1)
        if mode is not None:hou.setUpdateMode(mode)


def interface_catalog(node=None):
    if node is not None:return _interface_catalog(node)
    from contextlib import nullcontext
    with getattr(hou.undos,'disabler',nullcontext)():
        return _interface_catalog()


def clear_native_cache():
    global _catalog_cache
    _cpu_samples.clear()
    _catalog_cache=None
