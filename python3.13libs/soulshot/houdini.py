"""HOM integration. No stage cooks during ordinary panel refreshes."""
import copy
import json
from pathlib import Path
import weakref
from functools import wraps

import hou
from . import status as workflow
from .model import Project, Shot, slug, node_slug, shot_sort_key
from .theme import frame_color as section_color

DATA = "soulshot.project"
ROLE = "soulshot.role"
OWNER = "soulshot.owner"
_listeners = weakref.WeakSet()
_busy = False
_installed = False
_last_frames = {}
_camera_requests = {}
_node_cache = {}
_role_scopes = {}
_building = 0
_clearing = False
_has_project_flag = None


class MissingNodeError(ValueError):
    """Raised when zero managed nodes match a requested role."""


class DuplicateNodeError(ValueError):
    """Raised when more than one managed node matches a requested role."""


def _disabler():
    return getattr(getattr(hou, 'undos', None), 'disabler', None)


def _without_undo(fn):
    disabler = _disabler()
    if disabler is not None:
        with disabler():
            return fn()
    return fn()


def has_project_cached():
    """Fast O(1) check for high-frequency UI hooks (shortcuts/HUD)."""
    global _has_project_flag
    if _has_project_flag is not None:
        return _has_project_flag
    try:
        _has_project_flag = bool(projects())
    except Exception:
        return False
    return _has_project_flag


def construction(fn):
    """One refresh and one automatic cook after a complete graph edit."""
    @wraps(fn)
    def wrapped(*args,**kwargs):
        global _building
        outer = _building == 0
        mode = hou.updateModeSetting() if outer and hasattr(hou,'updateModeSetting') else None
        _building += 1
        completed=False
        try:
            if mode is not None: hou.setUpdateMode(hou.updateMode.Manual)
            result=fn(*args,**kwargs)
            completed=True
            return result
        finally:
            _building -= 1
            if outer:
                try:
                    from . import pipeline,graph
                    if completed and hasattr(hou,'node'):
                        def _post_build():
                            graph.after_build()
                            for root in projects():
                                project=_read(root)
                                if not project.base_enabled or any(not pipeline.enabled(shot,key) for shot in project.shots for key in pipeline.TOGGLE_KEYS):
                                    pipeline.sync(root)
                        try:
                            _without_undo(_post_build)
                        except Exception:
                            pass
                finally:
                    if mode is not None:hou.setUpdateMode(mode)
                    notify()
    return wrapped


class CompatibilityError(RuntimeError):
    pass


def parameter(node, names=(), labels=(), required=True):
    """Prefer known internal names; fail on ambiguous label matches."""
    for name in names:
        parm = node.parm(name)
        if parm is not None:
            return parm
    found = [p for p in node.parms() if p.parmTemplate().label() in labels] if labels else []
    if len(found) == 1:
        return found[0]
    if required:
        raise CompatibilityError(f"{node.path()}: cannot uniquely locate {names or labels}. "
                                 "Run the bundled diagnostics in this Houdini build.")
    return None


def set_menu(parm, labels):
    items, actual = parm.menuItems(), parm.menuLabels()
    str_type = getattr(hou.parmTemplateType, 'String', 'string')
    menu_type_cls = getattr(hou, 'menuType', None)
    str_menu_types = tuple(getattr(menu_type_cls, name, None) for name in ('StringReplace', 'StringToggle') if menu_type_cls is not None)
    for label in labels:
        for i, candidate in enumerate(actual):
            if candidate.casefold() == label.casefold():
                template = parm.parmTemplate()
                mtype = template.menuType() if hasattr(template, 'menuType') else None
                if template.type() in (str_type, 'string') or (str_menu_types and mtype in str_menu_types):
                    value = items[i]
                elif hasattr(template, "menuUseToken") and template.menuUseToken():
                    try:
                        value = int(items[i])
                    except (TypeError, ValueError):
                        value = items[i]
                else:
                    value = i
                if parm.eval() != value:
                    try:
                        parm.set(value, follow_parm_reference=False)
                    except TypeError:
                        parm.set(value)
                return
    raise CompatibilityError(f"{parm.path()}: expected {labels}, found {actual}")


def _version_sort_key(type_name):
    parts = type_name.split('::')
    base = parts[0]
    nums = []
    for seg in parts[1:]:
        try:
            nums.append(tuple(int(p) for p in seg.split('.') if p.isdigit()))
        except ValueError:
            nums.append((0,))
    return (base, tuple(nums), type_name)


def node_of(parent, types, name):
    category=parent.childTypeCategory()
    lookup=getattr(hou,'nodeType',None)
    if lookup is not None and types:
        for node_type in types:
            try:
                exact=lookup(category,node_type)
            except TypeError:
                exact=None
            if exact is not None and exact.name()==node_type:
                return parent.createNode(node_type,node_name=name)
    available = category.nodeTypes()
    for node_type in types:
        if node_type in available:
            return parent.createNode(node_type, node_name=name)
        variants = [t for t in available if t.split("::")[0] == node_type]
        if variants:
            return parent.createNode(sorted(variants, key=_version_sort_key)[-1], node_name=name)
    raise CompatibilityError(f"{parent.path()}: node types {types} are unavailable.")


def projects():
    global _has_project_flag
    stage = hou.node("/stage")
    if stage is None:
        _has_project_flag = False
        return []
    found = [n for n in stage.children() if n.userData(DATA)]
    _has_project_flag = bool(found)
    return found


LEGACY_SCENES_MESSAGE = ('This HIP contains multiple legacy Soul Shot scenes. '
                         'Keep one Soul Shot scene per HIP before using this panel. '
                         'Existing nodes and shot data have not been changed.')


def scene_root():
    """Resolve the HIP's scene without storing a stale node path in a panel."""
    roots = projects()
    if len(roots) > 1:
        raise ValueError(LEGACY_SCENES_MESSAGE)
    return roots[0] if roots else None


_project_cache = {}


def _read(root):
    """Internal validated read-only view; never modify or return it to editors."""
    raw=root.userData(DATA)
    if not raw:
        raise ValueError('Soul Shot project metadata is missing.')
    key=root.sessionId()
    cached=_project_cache.get(key)
    if cached is None or cached[0]!=raw:
        value=Project.loads(raw)
        if len(_project_cache)>64:_project_cache.clear()
        _project_cache[key]=(raw,value)
    else:value=cached[1]
    return value


def load(root):
    """Independent editable snapshot. Schema validation guarantees flat containers."""
    value=_read(root)
    result=copy.copy(value)
    result.shots=[]
    for shot in value.shots:
        item=copy.copy(shot)
        item.characters=shot.characters.copy()
        item.sections_enabled=shot.sections_enabled.copy()
        item.inherit=shot.inherit.copy()
        item.overrides={k: list(v) if isinstance(v, list) else v for k, v in shot.overrides.items()}
        result.shots.append(item)
    result.karma={k: list(v) if isinstance(v, list) else v for k, v in value.karma.items()}
    result.farm=copy.deepcopy(value.farm)
    result.characters=[copy.copy(character) for character in value.characters]
    result.global_aovs=value.global_aovs.copy() if value.global_aovs is not None else None
    return result


def save(root, project):
    encoded=project.dumps()
    if root.userData(DATA)!=encoded:root.setUserData(DATA,encoded)


def is_flat(root):
    return root.userData('soulshot.scaffold') == '3'


def network(root):
    return root.parent() if is_flat(root) else root


def managed_nodes(root):
    owner = _read(root).id
    if is_flat(root):
        result = []
        top = network(root)
        for child in top.children():
            if child.userData(OWNER) == owner:
                result.append(child)
                role = child.userData(ROLE) or ''
                if role.startswith('comp:') or role in ('topnet', 'preview_outputs'):
                    try:
                        sub = child.children()
                    except Exception:
                        sub = ()
                    for inner in sub:
                        if inner.userData(OWNER) == owner:
                            result.append(inner)
        return result
    try:nodes=network(root).allSubChildren(recurse_in_locked_nodes=False)
    except TypeError:nodes=network(root).allSubChildren()  # Older HOM/test doubles.
    return [n for n in nodes if n.userData(OWNER) == owner]


def project_root(node):
    owner = node.userData(OWNER)
    for root in projects():
        if _read(root).id == owner:
            return root
    raise ValueError('Soul Shot project metadata node is missing.')


def destroy_project(root):
    has_data = bool(root.userData(DATA))
    frames = [b for b in network(root).networkBoxes()
              if b.name().startswith(root.name() + '__')]
    if has_data:
        from . import obj_workspace
        obj_workspace.retire(root)
        # Never destroy /stage or enumerate unowned nodes for deletion.
        owned = managed_nodes(root)
        for node in reversed(owned):
            if node == root:
                continue
            try:
                node.destroy()
            except hou.ObjectWasDeleted:
                pass
    for frame in frames:
        label = network(root).findStickyNote(frame.name() + "__label")
        if label is not None:
            label.destroy()
        frame.destroy()
    try:
        sid = root.sessionId()
        _project_cache.pop(sid, None)
    except Exception:
        pass
    _node_cache.clear()
    try:
        root.destroy()
    except hou.ObjectWasDeleted:
        pass
    global _has_project_flag
    _has_project_flag = None


def reset_project_data():
    """Forget this HIP's Soul Shot setup without deleting or rewiring nodes.

    Deliberately does not deserialize Project: recovery must work after the
    metadata root is deleted or its JSON is damaged.
    """
    import re
    from . import graph, aovs, pipeline, viewers
    global _busy, _has_project_flag
    def _subchildren(container):
        try:
            return container.allSubChildren(recurse_in_locked_nodes=False)
        except TypeError:
            return container.allSubChildren()
    stage = hou.node('/stage')
    nodes = (stage, *_subchildren(stage)) if stage is not None else ()
    obj=hou.node('/obj')
    if obj is not None:
        obj_nodes = []
        for child in obj.children():
            if child.userData(OWNER):
                obj_nodes.append(child)
            role = child.userData(ROLE) or ''
            if role.startswith('obj_animation:'):
                for inner in child.children():
                    if inner.userData(OWNER):
                        obj_nodes.append(inner)
        nodes=(*nodes,*obj_nodes)
    callbacks = set(graph._watchers.values()) | set(aovs._watched.values()) | set(pipeline._watchers.values())
    previous, graph_previous = _busy, graph._busy
    _busy = graph._busy = True
    failures = []
    def attempt(label, operation):
        try:
            operation()
        except Exception as exc:
            failures.append(label + ': ' + str(exc))
    with hou.undos.group('Reset SoulShot Project Data'):
        # Restore forced bypasses even if the project JSON is corrupt.
        previous_pipeline_busy=pipeline._busy
        pipeline._busy=True
        try:
            for node in nodes:
                snapshot=node.userData(pipeline.SNAPSHOT)
                if snapshot and hasattr(node, 'bypass'):
                    attempt(node.path(), lambda n=node, s=snapshot: n.bypass(json.loads(s)['state']))
        finally:
            pipeline._busy=previous_pipeline_busy
        try:
            for node in nodes:
                # Remove only our callbacks; artist and other add-on callbacks stay.
                for events, callback in node.eventCallbacks():
                    if callback in callbacks:
                        attempt(node.path(), lambda n=node, ev=events, cb=callback: n.removeEventCallback(ev, cb))
                role = node.userData(ROLE) or ''
                if role.startswith('switch:'):
                    # Preserve the currently selected branch before forgetting IDs.
                    def detach_switch(n=node):
                        select = n.parm('input')
                        if select is not None:
                            value = select.evalAsInt()
                            select.deleteAllKeyframes()
                            select.set(value)
                        ids = n.parm('ss_shot_ids')
                        if ids is not None:
                            ids.set('[]')
                    attempt(node.path(), detach_switch)
                user_dict = node.userDataDict() if hasattr(node, 'userDataDict') else {}
                for key in tuple(user_dict):
                    if key.startswith('soulshot.'):
                        attempt(node.path() + '/' + key, lambda n=node, k=key: n.destroyUserData(k))
            for name in hou.contextOptionNames():
                if re.fullmatch(r'soulshot_[0-9a-f]{12}', name):
                    attempt(name, lambda opt=name: hou.removeContextOption(opt))
            _last_frames.clear()
            _camera_requests.clear()
            _node_cache.clear()
            _project_cache.clear()
            _has_project_flag = False
            graph.clear()
            aovs.clear()
            pipeline.clear()
            viewers.clear()
            try:
                from .settings_houdini import clear_native_cache
                clear_native_cache()
            except Exception:
                pass
        finally:
            _busy, graph._busy = previous, graph_previous
    notify()
    if failures:
        raise RuntimeError('Some Soul Shot data could not be cleared. No nodes were deleted.\n' + '\n'.join(failures))


def role_scoped(fn):
    """Reuse a role inventory only during one synchronous output operation.

    Negative results never persist across artist edits, undo or callbacks.
    Generated nodes created during the operation enter the inventory via tag().
    """
    @wraps(fn)
    def wrapped(root,*args,**kwargs):
        key=root.sessionId()
        if key in _role_scopes:return fn(root,*args,**kwargs)
        _role_scopes[key]={'owner':_read(root).id,'roles':None}
        try:return fn(root,*args,**kwargs)
        finally:_role_scopes.pop(key,None)
    return wrapped


def _is_live_role_node(node, role, owner):
    if node is None or getattr(node, 'destroyed', False):
        return False
    try:
        return node.userData(ROLE) == role and node.userData(OWNER) == owner
    except hou.ObjectWasDeleted:
        return False


def tagged(root, role):
    if role.startswith('out:') and root.userData('soulshot.scaffold') in ('2', '3'):
        role = 'switch:' + role.split(':', 1)[1]
    owner = _read(root).id
    key = (root.sessionId(), role)
    cached = _node_cache.get(key)
    if _is_live_role_node(cached, role, owner):
        return cached
    # Populate all available roles in one traversal on a cache miss, rather
    # than repeating the traversal for every newly requested role.
    scope=_role_scopes.get(root.sessionId())
    roles=scope['roles'] if scope is not None else None
    if roles is None:
        roles={}
        for node in managed_nodes(root):
            role_value=node.userData(ROLE)
            if role_value:roles.setdefault(role_value,[]).append(node)
        if scope is not None:scope['roles']=roles
        for role_value,nodes in roles.items():
            if len(nodes)==1:_node_cache[(root.sessionId(),role_value)]=nodes[0]
    raw_matches=roles.get(role,[])
    matches=[n for n in raw_matches if _is_live_role_node(n, role, owner)]
    if len(matches) != len(raw_matches) and roles is not None:
        roles[role] = matches
    if len(matches) == 0:
        raise MissingNodeError(f"Expected one managed node '{role}', found 0. "
                               "Restore the missing node or undo the network edit.")
    if len(matches) > 1:
        raise DuplicateNodeError(f"Expected one managed node '{role}', found {len(matches)}. "
                                 "Restore the missing node or undo the network edit.")
    _node_cache[key] = matches[0]
    return matches[0]


def tag(node, project, role):
    node.setUserData(OWNER, project.id)
    node.setUserData(ROLE, role)
    for scope in _role_scopes.values():
        if scope['owner']==project.id and scope['roles'] is not None:
            # A node may be retagged; remove its old scoped identity first.
            for nodes in scope['roles'].values():
                if node in nodes:nodes.remove(node)
            scope['roles'].setdefault(role,[]).append(node)
    return node


def make(root, parent, types, name, role, source=None, pos=(0, 0)):
    if parent == root and is_flat(root):
        parent = root.parent()
        pos = hou.Vector2(pos) + root.position()
    n = tag(node_of(parent, types, name), _read(root), role)
    if source is not None:
        n.setInput(0, source)
    n.setPosition(hou.Vector2(pos))
    scope = _role_scopes.get(root.sessionId())
    if scope is None or scope['roles'] is None or len(scope['roles'].get(role, ())) == 1:
        _node_cache[(root.sessionId(), role)] = n
    else:
        _node_cache.pop((root.sessionId(), role), None)
    return n


_BOX_THEME_KEYS = {
    'box_layout': 'layout',
    'box_camera_anim': 'camera_anim',
    'box_lighting': 'lighting',
    'box_shading': 'shading',
    'box_render': 'render',
    'box_comp': 'comp',
    'box_batch': 'batch',
    'box_preview': 'preview',
    'box_base_layout': 'layout',
    'box_base_shading': 'shading',
    'box_base_lighting': 'lighting',
    'box_characters': 'camera_anim',
}


def box(root, name, title, color, nodes):
    if not nodes:
        return
    if name in _BOX_THEME_KEYS:
        from .theme import frame_color
        color = frame_color(_BOX_THEME_KEYS[name])
    compact = name in ("box_batch", "box_preview")
    if is_flat(root):
        name = root.name() + '__' + name
        root = root.parent()
    frame = root.findNetworkBox(name)
    if frame is None:
        frame = root.createNetworkBox(name)
    if not (callable(getattr(frame, 'comment', None)) and frame.comment() == title):
        frame.setComment(title)
    c = hou.Color(color)
    current_c = frame.color() if callable(getattr(frame, 'color', None)) else getattr(frame, 'color', None)
    if current_c != c:
        frame.setColor(c)
    # Detach while changing bounds. Native network boxes translate their
    # contents when resized/moved; restoring attached items can re-fit them.
    positions = [(node, hou.Vector2(tuple(node.position()))) for node in nodes]
    frame.setAutoFit(False)
    for item in tuple(frame.items()):
        frame.removeItem(item)
    left=min(pos[0] for node,pos in positions)-1.5
    low=min(pos[1] for node,pos in positions)-1.0
    right=max(pos[0]+max(node.size()[0],len(node.name())*.15) for node,pos in positions)+1.5
    high=max(pos[1]+node.size()[1] for node,pos in positions)+1.0
    lower=hou.Vector2((left,low))
    upper=hou.Vector2((max(right,left+(4 if compact else 10)),max(high,low+(3 if compact else 5))))
    frame.setBounds(hou.BoundingRect(lower,upper))
    for item,position in positions:
        item.setPosition(position)
        frame.addItem(item)
    label = root.findStickyNote(name + '__label')
    if label is None:
        label = root.createStickyNote(name + '__label')
    label_text = title.replace(' AND ', '\n').replace('PER SHOT ', '')
    current_text = label.text() if callable(getattr(label, 'text', None)) else getattr(label, 'text', None)
    if current_text != label_text:
        label.setText(label_text)
    label.setTextSize(0.5)
    label.setDrawBackground(False)
    label.setTextColor(hou.Color(color))
    label.setSize(hou.Vector2((7.0, 2.0)))
    position, size = frame.position(), frame.size()
    label.setPosition(hou.Vector2((position[0]-8.0, position[1]+size[1]-label.size()[1])))


def python_code(node, code):
    parameter(node, ("python", "code"), ("Python Code", "Code")).set(code)


def subnet_output(subnet, source):
    outputs = [n for n in subnet.children() if n.type().name() == "output"]
    output = outputs[0] if outputs else node_of(subnet, ("output",), "OUTPUT")
    output.setInput(0, source)
    output.setPosition(source.position() + hou.Vector2((0,-1.5)))
    source.setDisplayFlag(True)


def stage_base():
    """Compatibility hook: initialization no longer auto-connects displayed nodes."""
    if hou.node('/stage') is None:
        raise ValueError('The scene has no /stage Solaris context.')
    return None


@construction
def create_project(project, base=None, default_shot=True):
    from .migrations import CURRENT
    project.pipeline_version=CURRENT
    project.validate()
    if projects():
        raise ValueError('Soul Shot is already initialized in this HIP. Use scene settings or start a new HIP for another scene.')
    stage = hou.node("/stage")
    if stage is None:
        raise ValueError("Open a scene with a /stage Solaris network first.")
    root = None
    initial_shots = list(project.shots)
    initial_active = project.active
    with hou.undos.group("Create Soul Shot project"):
        try:
            existing = stage.children()
            x = max((n.position()[0] for n in existing), default=-8) + 8
            root = stage.createNode('null', 'OUT_BASE_' + slug(project.name))
            if initial_shots:
                from dataclasses import replace as _dc_replace
                save(root, _dc_replace(project, shots=[], active=''))
            else:
                save(root, project)
            root.setUserData('soulshot.scaffold', '3')
            root.setUserData('soulshot.flow_order', '2')
            tag(root, project, 'base')
            root.setPosition(hou.Vector2((x, 0)))
            # The legacy base argument is intentionally not auto-wired.
            from . import base as base_pipeline
            base_pipeline.ensure(root)
            outbase = root
            previous = outbase
            for section, title, y, color in SECTIONS:
                switch = make(root, root, ("switch",), "SWITCH_" + section.upper(),
                              "switch:" + section, previous, (0, y - 5))
                ids_template = hou.StringParmTemplate("ss_shot_ids", "Soul Shot IDs", 1,
                                                     default_value=("[]",))
                ids_template.hide(True)
                templates = switch.parmTemplateGroup()
                templates.append(ids_template)
                switch.setParmTemplateGroup(templates)
                # Index expression resolves a stable ID to its current branch slot.
                select = parameter(switch, ("input",), ("Select Input", "Select Input (integer)"))
                select.setExpression(
                    f'(lambda ids, opt: ids.index(opt) + 1 if opt in ids else 0)'
                    f'(__import__("json").loads(hou.evalParm("ss_shot_ids") or "[]"), '
                    f'hou.contextOption({project.option!r}))',
                    hou.exprLanguage.Python)
                previous = switch
            tops = make(root, root, ("topnet",), "BATCH_" + slug(project.name), "topnet", pos=(20, -31))
            schedulers = [n for n in tops.children() if n.type().name().startswith("localscheduler")]
            scheduler = schedulers[0] if schedulers else node_of(tops, ("localscheduler",), "LOCAL")
            parameter(scheduler, ("local_single",), ("Single",)).set(1)
            box(root, "box_batch", "BATCH", section_color('batch'), [tops])
            previous.setDisplayFlag(True)
            install()
            publish_options(root)
            if initial_shots:
                add_shots(root, initial_shots, undo_label="Create Soul Shot project")
                if any(s.inherit for s in initial_shots):
                    from . import inheritance
                    inheritance.sync(root)
                if initial_active:
                    activate(root, initial_active)
            elif default_shot and not project.shots:
                add_shot(root, Shot(name='Shot_01_A', start=project.start))
            else:
                organize(root)
            from .settings_houdini import set_fps
            if hou.fps() != project.fps:set_fps(project.fps)
            from . import aovs
            aovs.watch(root)
            global _has_project_flag
            _has_project_flag = True
            return root
        except Exception:
            if root is not None:
                destroy_project(root)
            raise


from .pipeline import SECTIONS as PIPELINE
SECTIONS = tuple((s.key,s.graph_title,-2-i*7,s.color)
                 for i,s in enumerate(s for s in PIPELINE if s.graph_title))


def add_flat_section(root, shot, section, title, y, color, index, previous,
                     automatic_camera, duplicate_id, project=None):
    project = _read(root) if project is None else project
    name = slug(shot.name)
    node_name = node_slug(shot.name)
    if duplicate_id:
        original = tagged(root, section + ':' + duplicate_id)
        end = tagged(root, 'terminal:' + section + ':' + duplicate_id)
        selected = []
        visited = set()
        def visit(node):
            if node is None or node == previous or node in visited or node.parent() != network(root):
                return
            role = node.userData(ROLE)
            if role and not role.endswith(':' + duplicate_id):
                return
            visited.add(node)
            for upstream in node.inputs():
                visit(upstream)
            selected.append(node)
        visit(end)
        copies = hou.copyNodesTo(tuple(selected), network(root))
        mapping = dict(zip(selected, copies))
        if original not in mapping or end not in mapping:
            for c in copies:
                try:
                    c.destroy()
                except hou.ObjectWasDeleted:
                    pass
            raise ValueError(f"Cannot duplicate {section} section for {shot.name}: boundary nodes are disconnected from {end.path()}.")
        branch, terminal = mapping[original], mapping[end]
        offset = root.position() + hou.Vector2((index*4, y)) - original.position()
        old_node_prefix = node_slug(project.shot(duplicate_id).name)
        for old, new in mapping.items():
            role = old.userData(ROLE)
            tag(new, project, role[:-len(duplicate_id)] + shot.id if role else 'art:' + shot.id)
            old_node_name = old.name()
            new_node_name = (node_name + old_node_name[len(old_node_prefix):]) if old_node_name.startswith(old_node_prefix) else old_node_name
            new.setName(new_node_name, unique_name=True)
            new.setPosition(old.position() + offset)
            for slot, upstream in enumerate(old.inputs()):
                if upstream is not None:
                    new.setInput(slot, mapping.get(upstream, upstream))
        if automatic_camera and branch.userData('soulshot.auto_camera'):
            parameter(branch, ('primpath',)).set(shot.camera)
        if section == 'camera_anim':
            # Prevent a duplicated obj_camera sceneimport from hijacking the source shot's /obj camera.
            for new_node in mapping.values():
                if (new_node.userData(ROLE) or '') == 'obj_camera:' + shot.id:
                    obj_parm = new_node.parm('objects')
                    if obj_parm is not None:
                        obj_parm.set('')
                    force_parm = new_node.parm('forceobjects')
                    if force_parm is not None:
                        force_parm.set('')
                    if hasattr(new_node, 'bypass'):
                        new_node.bypass(True)
    else:
        camera = section == 'camera_anim' and automatic_camera
        branch = make(root, root, ('camera',) if camera else ('null',),
                      name if camera else name + '_' + section.upper() + '_IN',
                      section + ':' + shot.id, previous, (index*4, y))
        if camera:
            branch.setUserData('soulshot.auto_camera', '1')
            parameter(branch, ('primpath',), ('Primitive Path',)).set(shot.camera)
        terminal = make(root, root, ('null',), name + '_' + section.upper(),
                        'terminal:' + section + ':' + shot.id, branch, (index*4, y-2))
    branch.setComment(shot.name + ' | ' + title)
    if section == 'camera_anim':
        ensure_section_input(root, shot, section, branch)
    switch = tagged(root, 'switch:' + section)
    ids = json.loads(switch.parm('ss_shot_ids').evalAsString() or '[]')
    if shot.id not in ids:
        ids.append(shot.id)
    switch.setInput(ids.index(shot.id)+1, terminal)
    switch.parm('ss_shot_ids').set(json.dumps(ids))
    if not duplicate_id:
        from .sections import defaults
        defaults(root, shot, section)


def ensure_section_input(root, shot, section, branch):
    if not is_flat(root):
        return branch
    role = 'input:' + section + ':' + shot.id
    try:
        return tagged(root, role)
    except ValueError:
        if section != 'camera_anim':
            return branch
        upstream = branch.inputs()[0] if branch.inputs() else None
        entry = make(root, root, ('null',), slug(shot.name) + '_CAMERA_ANIM_IN', role, upstream)
        entry.setPosition(branch.position() + hou.Vector2((0,2)))
        branch.setInput(0, entry)
        return entry


def section_chain(entry, end):
    """Only nodes downstream of this entry and upstream of its output belong here."""
    memo, visiting = {}, set()
    def included(node):
        if node is None or node.parent() != entry.parent():
            return False
        if node == entry:
            memo[node] = 0
            return True
        role = node.userData(ROLE) or ''
        if role == 'base' or role.startswith('switch:'):
            return False
        if node in memo:
            return memo[node] >= 0
        if node in visiting:
            return False
        visiting.add(node)
        levels = [memo[n] for n in node.inputs() if included(n)]
        visiting.remove(node)
        memo[node] = max(levels) + 1 if levels else -1
        return memo[node] >= 0
    included(end)
    return {node: rank for node, rank in memo.items() if rank >= 0}


def organize(root):
    from . import graph
    res = graph.organize(root)
    from . import obj_workspace
    obj_workspace.organize(root)
    return res


def _assign_auto_camera_path(shot):
    camera_name = slug(shot.name).replace('-', '_')
    if camera_name[0].isdigit():
        camera_name = '_' + camera_name
    shot.camera = '/cameras/' + camera_name


def _create_shot_sections(root, project, shot, index, automatic_camera, duplicate_id=None):
    previous = tagged(root, "base")
    for section, title, y, color in SECTIONS:
        role = f"{section}:{shot.id}"
        if is_flat(root):
            add_flat_section(root, shot, section, title, y, color, index,
                             previous, automatic_camera, duplicate_id, project=project)
            previous = tagged(root, 'out:' + section)
            continue
        if duplicate_id:
            original = tagged(root, f"{section}:{duplicate_id}")
            branch = hou.copyNodesTo((original,), root)[0]
            branch.setName(slug(shot.name) + '_' + section.upper() + '_EDIT', unique_name=True)
            tag(branch, project, role)
            # Retag descendants; they are artist-owned and never regenerated.
            for child in branch.allSubChildren():
                if child.userData(ROLE):
                    child.destroyUserData(ROLE)
                if child.userData(OWNER):
                    child.destroyUserData(OWNER)
        else:
            branch = make(root, root, ("subnet",), slug(shot.name) + '_' + section.upper() + '_EDIT', role)
            output = node_of(branch, ("null",), "OUT")
            output.setInput(0, branch.indirectInputs()[0])
            subnet_output(branch, output)
        if section == 'camera_anim' and automatic_camera:
            cameras = [n for n in branch.allSubChildren() if n.userData('soulshot.auto_camera')]
            if cameras:
                camera = cameras[0]
                camera.setName(slug(shot.name), unique_name=True)
            else:
                camera = node_of(branch, ('camera',), slug(shot.name))
                camera.setInput(0, branch.indirectInputs()[0])
                camera.setPosition(hou.Vector2((0, 2)))
                branch.node('OUT').setInput(0, camera)
            camera.setUserData('soulshot.auto_camera', '1')
            parameter(camera, ('primpath',), ('Primitive Path',)).set(shot.camera)
        branch.setInput(0, previous)
        branch.setPosition(hou.Vector2((index * 3, y)))
        branch.setComment(shot.name + " | " + title)
        branch.setGenericFlag(hou.nodeFlag.DisplayComment, True)
        switch = tagged(root, "switch:" + section)
        terminal = make(root, root, ('null',), slug(shot.name) + '_' + section.upper(),
                        'terminal:' + section + ':' + shot.id, branch, (index * 3, y - 2))
        switch.setInput(index, terminal)
        switch.parm("ss_shot_ids").set(json.dumps([s.id for s in project.shots]))
        all_nodes = [n for n in managed_nodes(root) if (n.userData(ROLE) or '').startswith(
            (section + ':', 'terminal:' + section + ':'))]
        box(root, "box_" + section, title, color, all_nodes or [branch, terminal])
        previous = tagged(root, "out:" + section)


def _rollback_added_shots(root, old_data, slots, before, before_obj, new_shot_ids):
    from . import obj_workspace
    for n in reversed(managed_nodes(root)):
        if n not in before:
            try:
                n.destroy()
            except hou.ObjectWasDeleted:
                pass
    try:
        current_obj = obj_workspace.owned(root)
    except Exception:
        current_obj = ()
    for n in reversed(current_obj):
        if n in before_obj:
            continue
        role = n.userData(ROLE) or ''
        t = n.type().name().split('::')[0] if hasattr(n, 'type') else ''
        if role.startswith('obj_mirror:') and t != 'lopimportcam':
            try:
                if n.userData(ROLE) is not None: n.destroyUserData(ROLE)
                if n.userData(OWNER) is not None: n.destroyUserData(OWNER)
            except hou.ObjectWasDeleted:
                pass
        elif t == 'lopimportcam' or any(role.endswith(':' + sid) for sid in new_shot_ids):
            try:
                n.destroy()
            except hou.ObjectWasDeleted:
                pass
    root.setUserData(DATA, old_data)
    _node_cache.clear()
    for section, *_ in SECTIONS:
        switch = tagged(root, "switch:" + section)
        switch.parm("ss_shot_ids").set(slots[section])
    try:
        from . import batch
        batch.sync_all_shots(root)
    except Exception as recovery:
        root.setUserData('soulshot.warnings', 'Batch queue recovery: ' + str(recovery))
    publish_options(root)


@construction
@role_scoped
def add_shot(root, shot, duplicate_id=None):
    from .sections import upgrade, reorder
    upgrade(root)
    reorder(root)
    shot = copy.deepcopy(shot)
    automatic_camera = not shot.camera
    if duplicate_id:
        shot.obj_camera = ''
        original_branch = tagged(root, 'camera_anim:' + duplicate_id)
        automatic_camera = bool(original_branch.userData('soulshot.auto_camera')) or any(n.userData('soulshot.auto_camera') for n in original_branch.allSubChildren())
    if automatic_camera:
        _assign_auto_camera_path(shot)
    project = load(root)
    from . import render_pipeline
    render_pipeline.validate_name(project, shot)
    project.shots.append(shot)
    project.active = shot.id
    project.validate()
    old_data = root.userData(DATA)
    slots = {section: tagged(root, "switch:"+section).parm("ss_shot_ids").evalAsString()
             for section, *_ in SECTIONS}
    before = set(managed_nodes(root))
    from . import obj_workspace
    before_obj = set(obj_workspace.owned(root))
    with hou.undos.group("Add Soul Shot"):
        try:
            dup_source = None
            if duplicate_id:
                from .settings_houdini import adopt
                dup_source = adopt(root, [duplicate_id]).shot(duplicate_id)
                shot.overrides = copy.deepcopy(dup_source.overrides)
                project = load(root)
                project.shots.append(shot)
                project.active = shot.id
                project.validate()
            save(root, project)
            index = len(project.shots)
            _create_shot_sections(root, project, shot, index, automatic_camera, duplicate_id)
            publish_options(root)
            build_outputs(root, shot, index, duplicate_id)
            from . import autofocus, animation, aovs
            autofocus.apply(root, shot, dup_source)
            animation.ensure(root, shot)
            organize(root)
            if not is_flat(root):
                from . import batch
                batch.sync_shot_queue(root, shot.id)
                batch.organize(root, synchronize=False)
            publish_options(root)
            aovs.watch(root)
            activate(root, shot.id)
        except Exception:
            _rollback_added_shots(root, old_data, slots, before, before_obj, {shot.id})
            raise


@construction
@role_scoped
def add_shots(root, shots, description_updates=None, duration_updates=None, undo_label="Import Soul Shot CSV"):
    """Atomically create multiple shots and/or update descriptions and durations in one undo step."""
    shots_list = [copy.deepcopy(s) for s in shots]
    updates = dict(description_updates or {})
    dur_updates = dict(duration_updates or {})
    updated_ids = list(dict.fromkeys([*updates.keys(), *dur_updates.keys()]))
    if not shots_list and not updated_ids:
        return ([], [])
    from .sections import upgrade, reorder
    upgrade(root)
    reorder(root)
    project = load(root)
    old_active = project.active
    for sid, text in updates.items():
        project.shot(sid).description = text
    for sid, frames in dur_updates.items():
        project.shot(sid).duration = frames
    from . import render_pipeline
    auto_flags = []
    for shot in shots_list:
        automatic_camera = not shot.camera
        if automatic_camera:
            _assign_auto_camera_path(shot)
        auto_flags.append(automatic_camera)
        project.shots.append(shot)
        render_pipeline.validate_name(project, shot)
    if shots_list and not project.active:
        project.active = shots_list[0].id
    project.validate()
    if not shots_list:
        with hou.undos.group(undo_label):
            save(root, project)
            for sid in dur_updates:
                update_output_parameters(root, project.shot(sid))
            if project.active in dur_updates:
                activate(root, project.active)
        return ([], updated_ids)
    old_data = root.userData(DATA)
    slots = {section: tagged(root, "switch:" + section).parm("ss_shot_ids").evalAsString()
             for section, *_ in SECTIONS}
    before = set(managed_nodes(root))
    from . import obj_workspace
    before_obj = set(obj_workspace.owned(root))
    new_ids = {s.id for s in shots_list}
    with hou.undos.group(undo_label):
        try:
            save(root, project)
            for sid in dur_updates:
                update_output_parameters(root, project.shot(sid))
            base_index = len(project.shots) - len(shots_list)
            from . import autofocus, animation, aovs
            for offset, (shot, auto_cam) in enumerate(zip(shots_list, auto_flags), 1):
                index = base_index + offset
                _create_shot_sections(root, project, shot, index, auto_cam, None)
                build_outputs(root, shot, index, None)
                autofocus.apply(root, shot)
                animation.ensure(root, shot)
            publish_options(root)
            organize(root)
            if not is_flat(root):
                from . import batch
                batch.sync_all_shots(root)
                batch.organize(root, synchronize=False)
            publish_options(root)
            aovs.watch(root)
            target_active = old_active if old_active else shots_list[0].id
            if target_active:
                activate(root, target_active)
        except Exception:
            _rollback_added_shots(root, old_data, slots, before, before_obj, new_ids)
            if dur_updates:
                rolled_back = load(root)
                for sid in dur_updates:
                    update_output_parameters(root, rolled_back.shot(sid))
                if old_active in dur_updates:
                    activate(root, old_active)
            raise
    return (shots_list, updated_ids)


def set_range(node, start, end):
    mode = parameter(node, ("trange",), ("Valid Frame Range",))
    set_menu(mode, ("Render Specific Frame Range Only (Strict)",
                    "Render Frame Range Only (Strict)", "Render Frame Range (Strict)",
                    "Render Specific Frame Range", "Render Frame Range"))
    frames = node.parmTuple("f")
    if frames is None:
        raise CompatibilityError(node.path() + ": missing Start/End/Inc tuple")
    has_keys = any(p.keyframes() for p in frames) if hasattr(frames, '__iter__') else False
    if has_keys or tuple(frames.eval() or ())!=(start,end,1):
        frames.deleteAllKeyframes()
        frames.set((start,end,1))


def build_outputs(root, shot, index, duplicate_id=None):
    project = load(root)
    native = create_native_settings(root, shot, index, duplicate_id)
    settings = make(root, root, ("null",), slug(shot.name) + "_RENDER_OUT",
                    "settings:" + shot.id, native, (index*4, -37))
    from . import render_pipeline
    beauty_tail=render_pipeline.ensure_beauty(root,shot)
    settings.setInput(0,beauty_tail)
    settings.setUserData("soulshot.shot", shot.id)
    if duplicate_id:
        try:
            source_crypto = tagged(root, 'crypto:' + duplicate_id)
        except ValueError:
            source_crypto = None
        if source_crypto is not None:
            crypto = hou.copyNodesTo((source_crypto,), network(root))[0]
            tag(crypto, project, 'crypto:' + shot.id)
            crypto.setName(slug(shot.name) + '_CRYPTOMATTE', unique_name=True)
            crypto.setInput(0, beauty_tail)
            render_pipeline.crypto(root, shot, crypto)
            settings.setInput(0, crypto)
    render = make(root, root, ("usdrender_rop",), slug(shot.name) + "_RENDER",
                  "render:" + shot.id, settings, (index*4, -40))
    parameter(render, ('allframesatonce',), ("Render All Frames with a Single Process",)).set(0)
    parameter(render, ("optioncount",), ("Number of Options",)).set(1)
    parameter(render, ("optionname1",)).set(project.option)
    parameter(render, ("optiontype1",)).set("string")
    parameter(render, ("optionstrvalue1",)).set(shot.id)
    settings_path = parameter(render, ("rendersettings", "rendersettingsprim"),
                              ("Render Settings", "Render Settings Prim"))
    settings_path.set(native.parm("primpath"),follow_parm_reference=False)
    compnet = network(root) if is_flat(root) else tagged(root, "compnet")
    if duplicate_id:
        comp = hou.copyNodesTo((tagged(root, "comp:" + duplicate_id),), compnet)[0]
        comp.setName(slug(shot.name) + "_COMP", unique_name=True)
        tag(comp, project, "comp:" + shot.id)
        for child in comp.allSubChildren():
            old_role = child.userData(ROLE)
            if old_role and old_role.endswith(duplicate_id):
                tag(child, project, old_role[:-len(duplicate_id)] + shot.id)
    else:
        comp = make(root, compnet, ("copnet",) if is_flat(root) else ("subnet",), slug(shot.name) + "_COMP", "comp:" + shot.id)
        image = make(root, comp, ("file",), slug(shot.name) + "_READ_RENDER", "comp_input:" + shot.id)
        # Output directly from File; artist inserts processing on this connection.
        write = make(root, comp, ("rop_image",), slug(shot.name) + "_WRITE_COMP", "comp_output:" + shot.id,
                     image, (0, -3))
    comp.setPosition(root.position() + hou.Vector2((index*4, -47)) if is_flat(root) else hou.Vector2((index*4, 0)))
    comp.setComment(shot.name + " | Insert processing between READ_RENDER and WRITE_COMP")
    if not is_flat(root):
        render_nodes = [n for n in managed_nodes(root) if (n.userData(ROLE) or '').startswith(
            ('render_native:', 'settings:', 'render:'))]
        box(root, "box_render", "RENDERING", section_color('render'), render_nodes or [native, settings, render])
    render_pipeline.link_comp(root,shot,fresh=True)
    update_output_parameters(root, shot)


def configure_native_settings(node, project, shot=None, fresh=False, legacy_project=None):
    """Only metadata-owned fields are synchronized; artist quality settings remain."""
    for name in ('resolution_control', 'camera_control', 'pixelAspectRatio_control'):
        control = node.parm(name)
        if control is not None:
            if control.evalAsString()!='set':control.set('set')
    from .settings import resolve_shot_settings
    effective = resolve_shot_settings(project, shot)['karma']
    from .settings_houdini import set_managed, assert_writable
    set_managed(parameter(node, ('engine',)), effective['engine'])
    mode = node.parm('res_mode')
    if mode is not None and mode.evalAsString()!='manual':
        mode.set('manual')
    resolution = node.parmTuple('resolution')
    if resolution is None:
        raise CompatibilityError(node.path() + ': missing resolution tuple')
    if fresh and not node.userData('soulshot.applied_settings'):
        # A newly created HDA may still carry its built-in camera-aspect expression.
        resolution.lock(False)
        resolution.deleteAllKeyframes()
    if tuple(resolution.eval()) != tuple(effective['resolution']):
        for parm in resolution:assert_writable(parm)
        resolution.lock(False)
        resolution.set(tuple(effective['resolution']))
    set_managed(parameter(node, ('pixelAspectRatio',)), effective['pixel_aspect'])
    if shot:
        from .settings_houdini import apply_native
        apply_native(node, project, shot)
    if shot:
        from . import render_pipeline
        legacy_outputs=()
        if legacy_project is not None:
            legacy_shot=legacy_project.find_shot(shot.id)
            if legacy_shot is not None:
                legacy_outputs=(legacy_project.output(legacy_shot),)
        render_pipeline.identity(node,project,shot,fresh,legacy_outputs=legacy_outputs)
        set_managed(parameter(node, ('camera',)),shot.camera)


def create_native_settings(root, shot, index, duplicate_id=None):
    source = None
    try:
        source = tagged(root, 'render_native:' + duplicate_id if duplicate_id else 'render_defaults')
    except ValueError:
        pass
    native = (hou.copyNodesTo((source,), network(root))[0] if source else
              node_of(network(root), ('karmarendersettings', 'karmarenderproperties'),
                      slug(shot.name) + '_KARMA_SETTINGS'))
    tag(native, _read(root), 'render_native:' + shot.id)
    native.setName(slug(shot.name) + '_KARMA_SETTINGS', unique_name=True)
    from .graph import optional
    entry = optional(root, 'render_input:' + shot.id)
    if entry is None:
        entry = make(root, root, ('null',), slug(shot.name) + '_RENDER_IN',
                     'render_input:' + shot.id, tagged(root, 'out:shading'), (index*4,-32))
    native.setInput(0, entry)
    native.setPosition((root.position() if is_flat(root) else hou.Vector2((0,0))) + hou.Vector2((index*4,-34)))
    from . import render_pipeline
    if not duplicate_id:render_pipeline.defaults(native)
    configure_native_settings(native, _read(root), shot,fresh=True)
    render_pipeline.ensure_beauty(root,shot,create=True)
    return native


def ensure_native_settings(root, shot):
    try:
        native = tagged(root, 'render_native:' + shot.id)
        if is_flat(root):
            try:
                tagged(root, 'render_input:' + shot.id)
            except ValueError:
                upstream = native.inputs()[0] if native.inputs() else None
                entry = make(root, root, ('null',), slug(shot.name) + '_RENDER_IN',
                             'render_input:' + shot.id, upstream)
                native.setInput(0, entry)
        return native
    except ValueError:
        project = load(root)
        settings = tagged(root, 'settings:' + shot.id)
        upstream = settings.inputs()[0] if settings.inputs() else None
        shot_index = next(i for i, s in enumerate(project.shots) if s.id == shot.id) + 1
        native = create_native_settings(root, shot, shot_index)
        if upstream is not None:
            tagged(root,'render_input:' + shot.id).setInput(0,upstream)
        native.setPosition(settings.position() + hou.Vector2((0, 2)))
        from . import render_pipeline
        settings.setInput(0,render_pipeline.ensure_beauty(root,shot))
        if not is_flat(root):
            render_nodes = [n for n in managed_nodes(root) if (n.userData(ROLE) or '').startswith(
                ('render_native:', 'settings:', 'render:'))]
            box(root, 'box_render', 'RENDERING', section_color('render'), render_nodes or [native])
        return native


def ensure_cryptomatte(root, shot):
    fresh=False
    try:
        crypto = tagged(root, 'crypto:' + shot.id)
    except ValueError:
        if not shot.cryptomatte:
            return
        output = tagged(root, 'settings:' + shot.id)
        upstream = output.inputs()[0] if output.inputs() else None
        crypto = make(root, root, ('karmacryptomatte',), slug(shot.name) + '_CRYPTOMATTE',
                      'crypto:' + shot.id, upstream)
        try:
            from . import render_pipeline
            render_pipeline.crypto(root,shot,crypto,fresh=True)
            fresh=True
            parameter(crypto, ('doprimcrypto',)).set(1)
            parameter(crypto, ('domtlcrypto',)).set(1)
            output.setInput(0, crypto)
        except Exception:
            crypto.destroy()
            raise
    if not fresh:
        from . import render_pipeline
        render_pipeline.crypto(root,shot,crypto)
    # Keep artist adjustments and wiring when disabling the managed pass.
    from .pipeline import set_bypass
    set_bypass(crypto,not shot.cryptomatte)
    from . import render_pipeline, aovs
    render_pipeline.finish_links(root,shot,create=shot.cryptomatte)
    aovs.watch(root)


@role_scoped
def update_output_parameters(root, shot, legacy_project=None):
    project = _read(root)
    configure_native_settings(ensure_native_settings(root, shot), project, shot, legacy_project=legacy_project)
    from . import render_pipeline
    render_pipeline.ensure_beauty(root,shot)
    from . import aovs
    aovs.sync_shot(root,shot,synchronize_comp=False)
    render_pipeline.finish_links(root,shot,create=shot.cryptomatte)
    render = tagged(root, "render:" + shot.id)
    render_pipeline.rop(root,shot)
    from .settings import resolve_shot_settings
    renderer=parameter(render,('renderer',))
    value='BRAY_HdKarmaXPU' if resolve_shot_settings(project,shot)['karma']['engine']=='xpu' else 'BRAY_HdKarma'
    if renderer.evalAsString()!=value:renderer.set(value)
    set_range(render, *shot.render_range)
    render_pipeline.link_comp(root,shot,legacy_project=legacy_project)
    from . import preview
    preview.ensure(root,shot,legacy_project=legacy_project)


def author_settings(node):
    """Runs only as the managed Python LOP cooks. Never mutates UI/context."""
    from pxr import UsdRender, Sdf, Gf
    root = project_root(node)
    project = _read(root)
    shot = project.shot(node.userData("soulshot.shot"))
    stage = node.editableStage()
    if not shot.camera:
        raise hou.NodeError("Soul Shot: assign a camera in the shot editor.")
    camera = stage.GetPrimAtPath(shot.camera)
    if not camera or camera.GetTypeName() != "Camera":
        raise hou.NodeError("Soul Shot: camera is missing: " + shot.camera)
    from .render_pipeline import settings_path,beauty_path,name
    try:identity=tagged(root,'render_native:'+shot.id).parm('primpath').evalAsString()
    except ValueError:identity=settings_path(shot)
    settings=UsdRender.Settings.Define(stage,identity)
    settings.CreateCameraRel().SetTargets([Sdf.Path(shot.camera)])
    from .settings import resolve_shot_settings
    effective = resolve_shot_settings(project, shot)["karma"]
    settings.CreateResolutionAttr(Gf.Vec2i(*effective["resolution"]))
    settings.CreatePixelAspectRatioAttr(effective["pixel_aspect"])
    product = UsdRender.Product.Define(stage,beauty_path(shot))
    product.CreateProductTypeAttr("raster")
    # The managed ROP uses a separate process per frame, with a frame-expanded path.
    product.CreateProductNameAttr().Set(hou.expandStringAtFrame(project.output(shot), hou.frame()))
    var = UsdRender.Var.Define(stage, "/Render/SoulShot/C")
    var.CreateDataTypeAttr("color4f")
    var.CreateSourceNameAttr("C")
    var.CreateSourceTypeAttr("raw")
    product.CreateOrderedVarsRel().SetTargets([var.GetPath()])
    relationship=settings.CreateProductsRel()
    existing=list(relationship.GetTargets())
    relationship.SetTargets(list(dict.fromkeys(existing+[product.GetPath()])))
    # LOP editableStage targets a sublayer. Stage-level metadata cannot be
    # authored here. Frame ranges live on the ROP; FPS is validated against HIP.
    # The ROP explicitly selects /Render/SoulShot/settings.



def _next_active_non_omitted(project, omitted_shot_id):
    ordered = sorted(project.shots, key=shot_sort_key)
    cur_pos = next((i for i, s in enumerate(ordered) if s.id == omitted_shot_id), 0)
    for offset in range(1, len(ordered)):
        cand = ordered[(cur_pos + offset) % len(ordered)]
        if not workflow.is_omitted(cand.status):
            return cand.id
    return None


def _prepare_omitted(root, project, shot):
    """Disable all queue flags on a newly omitted shot and select fallback active shot."""
    queue_changed = bool(shot.render_enabled or shot.comp_enabled)
    if queue_changed:
        from . import batch
        from .graph import optional
        tops = optional(root, 'topnet')
        if tops is not None:
            batch.assert_idle(tops)
    shot.render_enabled = False
    shot.comp_enabled = False
    shot.preview_enabled = False
    next_active = _next_active_non_omitted(project, shot.id) if project.active == shot.id else None
    return queue_changed, next_active


def _finish_omitted(root, queue_changed, next_active):
    if queue_changed:
        from . import batch
        from .graph import optional
        if optional(root, 'topnet') is not None:
            batch.sync_all_shots(root)
            batch.organize(root, synchronize=False)
    if next_active:
        activate(root, next_active)


@construction
def set_shot_status(root, shot_id, new_status):
    """Update a shot's workflow status; omitting turns off its queues without deleting nodes."""
    project = load(root)
    shot = project.find_shot(shot_id)
    if shot is None or shot.status == new_status:
        return shot
    old_data = root.userData(DATA)
    omitting = workflow.is_omitted(new_status) and not workflow.is_omitted(shot.status)
    queue_changed, next_active = (_prepare_omitted(root, project, shot) if omitting else (False, None))
    shot.status = new_status
    with hou.undos.group('Change SoulShot workflow status'):
        try:
            save(root, project)
            _finish_omitted(root, queue_changed, next_active)
        except Exception:
            root.setUserData(DATA, old_data)
            raise
    return shot


@construction
def update_shot(root, shot):
    from dataclasses import fields
    old_shot=_read(root).shot(shot.id)
    changed={field.name for field in fields(shot) if getattr(shot,field.name)!=getattr(old_shot,field.name)}
    omitting = workflow.is_omitted(shot.status) and not workflow.is_omitted(old_shot.status)
    if changed and changed <= {'description','status'}:
        project=load(root)
        old_data=root.userData(DATA)
        index=next(i for i,s in enumerate(project.shots) if s.id==shot.id)
        updated_shot = copy.deepcopy(shot)
        queue_changed, next_active = (_prepare_omitted(root, project, updated_shot) if omitting else (False, None))
        project.shots[index] = updated_shot
        with hou.undos.group('Change SoulShot workflow status' if 'status' in changed else 'Edit SoulShot description'):
            try:
                save(root,project)
                _finish_omitted(root, queue_changed, next_active)
            except Exception:
                root.setUserData(DATA,old_data)
                raise
        return
    from . import cameras as camera_sources
    if shot.obj_camera:
        camera_sources.validate_source(shot.obj_camera)
    from .render_pipeline import validate_name
    validate_name(_read(root), shot)
    old_data_pre = root.userData(DATA)
    from .settings_houdini import adopt, transaction
    from .graph import optional
    before_adoption = _read(root).shot(shot.id)
    with hou.undos.group("Edit Soul Shot"), transaction(root, [shot.id]):
        try:
            adopted = adopt(root,[shot.id]).shot(shot.id)
            if shot.overrides == before_adoption.overrides:
                shot = copy.deepcopy(shot)
                shot.overrides = copy.deepcopy(adopted.overrides)
            project = load(root)
            legacy_project = copy.deepcopy(project)
            validate_name(project,shot)
            index = next(i for i, s in enumerate(project.shots) if s.id == shot.id)
            previous = project.shots[index]
            shot = copy.deepcopy(shot)
            queue_changed, next_active = (_prepare_omitted(root, project, shot) if omitting else (False, None))
            if shot.name != previous.name and shot.key == previous.key:
                shot.key = slug(shot.name)
            render_fields={'overrides','width','height','pixel_aspect','render_start','render_end','render_version','comp_version','cryptomatte','description','status','render_enabled','comp_enabled','preview_enabled'}
            changed={field.name for field in fields(shot) if getattr(shot,field.name)!=getattr(project.shots[index],field.name)}
            queue_flag_changed = bool(changed & {'render_enabled', 'comp_enabled'}) or queue_changed
            if queue_flag_changed and not omitting:
                from . import batch
                tops = optional(root, 'topnet')
                if tops is not None:
                    batch.assert_idle(tops)
            if changed <= render_fields:
                project.shots[index]=shot;project.validate()
                from .settings import resolve_shot_settings
                shot.cryptomatte=any(resolve_shot_settings(project,shot)['crypto'].values())
                had_crypto = optional(root, 'crypto:' + shot.id) is not None
                save(root,project);update_output_parameters(root,shot)
                settings=tagged(root,'settings:'+shot.id)
                if settings.type().name().split('::')[0]=='pythonscript':
                    parameter(settings,('python','code')).set('from soulshot.houdini import author_settings\nauthor_settings(hou.pwd())\n# revision '+str(__import__('time').time_ns()))
                has_crypto = optional(root, 'crypto:' + shot.id) is not None
                if has_crypto != had_crypto or shot.cryptomatte != previous.cryptomatte:
                    organize(root)
                _finish_omitted(root, queue_flag_changed, next_active)
                return
            all_managed = managed_nodes(root)
            shot_nodes = [n for n in all_managed if (n.userData(ROLE) or '').endswith(':' + shot.id)]
            cameras = [n for n in shot_nodes if n.userData('soulshot.auto_camera')]
            camera_paths = [(n, n.parm('primpath').evalAsString()) for n in cameras]
            if (shot.name != previous.name and shot.camera == previous.camera
                    and any(path == previous.camera for _, path in camera_paths)):
                camera_name = node_slug(shot.name)
                if camera_name[0].isdigit():
                    camera_name = '_' + camera_name
                shot.camera = '/cameras/' + camera_name
            names = [(n, n.name()) for n in shot_nodes]
            project.shots[index] = shot
            project.validate()
            orig_cam_node = hou.node(shot.obj_camera) if shot.obj_camera else (hou.node(previous.obj_camera) if previous.obj_camera else None)
            orig_cam_name = orig_cam_node.name() if orig_cam_node is not None and hasattr(orig_cam_node, 'name') else None
            try:
                save(root, project)
                if shot.name != previous.name:
                    old_prefix, new_prefix = node_slug(previous.name), node_slug(shot.name)
                    for node, name in names:
                        if name.startswith(old_prefix):
                            node.setName(new_prefix + name[len(old_prefix):], unique_name=True)
                    for camera, old_path in camera_paths:
                        if old_path == previous.camera and shot.camera != previous.camera:
                            camera.parm('primpath').set(shot.camera)
                if shot.obj_camera or previous.obj_camera:
                    camera_sources.apply(root, shot)
                    save(root, project)
                from . import autofocus
                focus_added=autofocus.apply(root,shot,previous)
                update_output_parameters(root, shot, legacy_project=legacy_project)
                from . import obj_workspace
                # ROP paths are string parameters; explicitly repair unsnapshotted tasks.
                for node in managed_nodes(root):
                    role = node.userData(ROLE)
                    if role in ('batch_render:' + shot.id, 'batch_comp:' + shot.id, 'batch_preview:' + shot.id):
                        external = node.parm('useexternalhip')
                        if external is not None and external.evalAsInt():
                            continue
                        target = ('render:' if role.startswith('batch_render:') else
                                  'comp_output:' if role.startswith('batch_comp:') else 'preview:')
                        ropparm = node.parm('roppath')
                        if ropparm is not None:
                            ropparm.set(tagged(root, target + shot.id).path())
                if shot.inherit != previous.inherit or (shot.name != previous.name and any(shot.id in s.inherit.values() for s in project.shots)):
                    from . import inheritance
                    inheritance.sync(root)
                for section, title, *_ in SECTIONS:
                    tagged(root, f"{section}:{shot.id}").setComment(shot.name + " | " + title)
                # User-data changes alone do not guarantee invalidation of a Python LOP.
                settings = tagged(root, 'settings:' + shot.id)
                if settings.type().name().split('::')[0] == 'pythonscript':
                    code = parameter(settings, ('python', 'code'))
                    code.set('from soulshot.houdini import author_settings\nauthor_settings(hou.pwd())\n'
                             '# revision ' + str(__import__('time').time_ns()))
                if focus_added or shot.name != previous.name or shot.cryptomatte != previous.cryptomatte or shot.inherit != previous.inherit or shot.obj_camera != previous.obj_camera or shot.autofocus != previous.autofocus:
                    organize(root)
                else:
                    obj_workspace.sync(root)
                publish_options(root)
                if queue_flag_changed or next_active:
                    _finish_omitted(root, queue_flag_changed, next_active)
                elif project.active == shot.id and changed & {'name','start','duration','handles_before','handles_after','camera','obj_camera','autofocus'}:
                    activate(root, shot.id)
            except Exception:
                root.setUserData(DATA, old_data_pre)
                for node, name in names:
                    try:
                        node.setName(name, unique_name=True)
                    except hou.ObjectWasDeleted:
                        pass
                for camera, path in camera_paths:
                    try:
                        camera.parm('primpath').set(path)
                    except hou.ObjectWasDeleted:
                        pass
                if orig_cam_node is not None and orig_cam_name and hasattr(orig_cam_node, 'setName'):
                    try:
                        if orig_cam_node.name() != orig_cam_name:
                            orig_cam_node.setName(orig_cam_name, unique_name=True)
                    except Exception:
                        pass
                if shot.obj_camera or previous.obj_camera:
                    camera_sources.apply(root, previous)
                if optional(root,'autofocus:'+shot.id) is not None:
                    from . import autofocus
                    autofocus.apply(root,previous,shot)
                update_output_parameters(root, load(root).shot(shot.id))
                raise
        except Exception:
            root.setUserData(DATA, old_data_pre)
            raise


@construction
def set_batch_enabled(root, shot_id, render, comp):
    project = load(root)
    shot = project.shot(shot_id)
    if (shot.render_enabled,shot.comp_enabled) == (render,comp):
        return
    previous = root.userData(DATA)
    from . import batch
    batch.assert_idle(tagged(root,'topnet'))
    with hou.undos.group('Soul Shot render and comp selection'):
        shot.render_enabled,shot.comp_enabled = render,comp
        save(root,project)
        try:
            batch.sync_shot_queue(root,shot_id)
            batch.organize(root,synchronize=False)
        except Exception:
            root.setUserData(DATA,previous)
            batch.sync_shot_queue(root,shot_id)
            batch.organize(root,synchronize=False)
            raise
    notify()


@construction
def set_queue_flags(root,ids,field,value):
    if field not in ('render_enabled','comp_enabled','preview_enabled') or type(value) is not bool:
        raise ValueError('Invalid queue flag.')
    from . import batch
    tops=tagged(root,'topnet');batch.assert_idle(tops)
    project=load(root);old=root.userData(DATA)
    shots=[shot for shot in project.shots
           if (ids is None and not (value and workflow.is_omitted(shot.status)))
           or (ids is not None and shot.id in ids)]
    changed=[shot for shot in shots if getattr(shot,field)!=value]
    if not changed:return
    before=set(tops.children());wires={n:n.inputs() for n in before}
    queue_state={k:tops.userData(k) for k in ('soulshot.queue_scope','soulshot.queue_mode')}
    with hou.undos.group('SoulShot queue selection'):
        try:
            for shot in changed:setattr(shot,field,value)
            save(root,project)
            if field!='preview_enabled':
                if tops.userData('soulshot.queue_mode') not in ('preview', 'pdg_farm'):
                    tops.setUserData('soulshot.queue_scope','null')
                    tops.setUserData('soulshot.queue_mode','both')
                batch.sync_all_shots(root)
                batch.organize(root,synchronize=False)
        except Exception:
            root.setUserData(DATA,old)
            for key,value in queue_state.items():
                if value is None:
                    if tops.userData(key) is not None:tops.destroyUserData(key)
                else:tops.setUserData(key,value)
            for node,sources in wires.items():
                try:
                    for i in range(max(len(node.inputs()),len(sources))):node.setInput(i,sources[i] if i<len(sources) else None)
                except hou.ObjectWasDeleted:
                    pass
            for node in tops.children():
                if node not in before:
                    try:node.destroy()
                    except hou.ObjectWasDeleted:pass
            _node_cache.clear()
            raise


@construction
@role_scoped
def refresh_project_structure(root):
    """Upgrade managed settings/frames without replacing artist chains."""
    from . import graph
    from .sections import upgrade
    project = load(root)
    with hou.undos.group('Update Soul Shot project nodes'):
        upgrade(root)
        graph.repair(root)
        for shot in project.shots:
            settings = tagged(root, 'settings:' + shot.id)
            if settings.type().name().split('::')[0] == 'pythonscript':
                upstream = settings.inputs()[0] if settings.inputs() else None
                code = parameter(settings, ('python','code')).evalAsString()
                settings = settings.changeNodeType('null', keep_name=True, keep_parms=False)
                settings.setUserData('soulshot.previous_python', code)
                tag(settings, project, 'settings:' + shot.id)
                settings.setName(slug(shot.name) + '_RENDER_OUT', unique_name=True)
                settings.setInput(0, tagged(root,'render_native:'+shot.id))
        if not is_flat(root):
            all_managed = managed_nodes(root)
            for section, title, _, color in SECTIONS:
                nodes = [n for n in all_managed if (n.userData(ROLE) or '').startswith(
                    (section + ':', 'terminal:' + section + ':'))]
                if nodes:
                    box(root, 'box_' + section, title, color, nodes)
            nodes = [n for n in all_managed if (n.userData(ROLE) or '').startswith(
                ('render_native:', 'settings:', 'render:'))]
            box(root, 'box_render', 'RENDERING', section_color('render'), nodes)
        try:
            defaults = tagged(root, 'render_defaults')
        except ValueError:
            defaults = None
        if defaults is not None:
            consumers = [n for n in network(root).children() if defaults in n.inputs()]
            if all(n.userData(OWNER) == project.id for n in consumers):
                upstream = defaults.inputs()[0] if defaults.inputs() else None
                for node in consumers:
                    for index, source in enumerate(node.inputs()):
                        if source == defaults:
                            node.setInput(index, upstream)
                defaults.destroy()
        organize(root)
        publish_options(root)


def publish_options(root):
    global _busy
    project = _read(root)
    previous = _busy
    _busy = True
    try:
        config = json.dumps({"label": "Soul Shot", "type": "string", "hidden": True})
        if hou.contextOptionConfig(project.option) != config:
            hou.setContextOptionConfig(project.option, config)
        if hou.contextOption(project.option) != project.active:
            hou.setContextOption(project.option, project.active)
        hide_legacy_shot_menu()
    finally:
        _busy = previous


def hide_legacy_shot_menu():
    """Hide only Soul Shot's stale option UI, preserving cook context values."""
    for name in hou.contextOptionNames():
        if not name.startswith('soulshot_'):
            continue
        try:
            config=json.loads(hou.contextOptionConfig(name) or '{}')
        except (ValueError,TypeError):
            config={}
        if not config.get('hidden'):
            config['hidden']=True
            hou.setContextOptionConfig(name,json.dumps(config))


def focus_shot_camera(root, shot, context=None):
    """Bind and verify the live camera after the viewer's stage has settled."""
    from PySide6 import QtCore
    key=root.sessionId();request=object()
    _camera_requests[key]=request
    shot_id=shot.id
    def finish():
        if _camera_requests.get(key) is request:_camera_requests.pop(key,None)
    def apply(attempt=0):
        if _camera_requests.get(key) is not request:return
        try:
            if scene_loading() or not root.userData(DATA):finish();return
            project=_read(root)
            if project.active!=shot_id:finish();return
            current=project.shot(shot_id)
            viewers=[p for p in hou.ui.paneTabs() if p.type()==hou.paneTabType.SceneViewer and p.isCurrentTab()]
            camera=None;unresolved=[];bound=False
            for pane in viewers:
                pwd=pane.pwd()
                if pwd is None:continue
                if context is not None:
                    from .viewers import context as pane_context
                    if pane_context(pane)!=context:continue
                viewport=pane.selectedViewport()
                if viewport is None:continue
                cat = pwd.childTypeCategory() if hasattr(pwd, 'childTypeCategory') else None
                if cat is not None and cat.name()=='Lop':
                    if not current.camera:continue
                    expected=current.camera
                    if viewport.cameraPath()!=expected:viewport.setCamera(expected)
                elif pwd.path()=='/obj' or pwd.path().startswith('/obj/'):
                    from .obj_workspace import camera_for_shot
                    if camera is None:camera=_without_undo(lambda: camera_for_shot(root,shot_id))
                    expected=camera.path()
                    if viewport.cameraPath()!=expected:viewport.settings().setCamera(camera)
                else:continue
                bound=True
                if viewport.cameraPath()!=expected:unresolved.append(expected)
            # Recheck on a later event-loop turn even after immediate success:
            # stage/display changes can reset the viewport after the first call.
            if bound and attempt<4 and (attempt==0 or unresolved):
                QtCore.QTimer.singleShot(40,lambda:apply(attempt+1));return
            if unresolved:
                hou.ui.setStatusMessage('Soul Shot: could not enter camera view for '+current.name+
                                        ' ('+', '.join(unresolved)+'). Check the displayed stage and camera availability.')
            finish()
        except hou.Error as exc:
            if attempt<4:
                QtCore.QTimer.singleShot(40,lambda:apply(attempt+1));return
            finish()
            hou.ui.setStatusMessage('Soul Shot camera: '+str(exc))
        except (ValueError, TypeError, KeyError, StopIteration) as exc:
            finish()
            hou.ui.setStatusMessage('Soul Shot camera: '+str(exc))
    QtCore.QTimer.singleShot(0,apply)


def show_camera_output(root,shot_id):
    """Make the active shot's camera/animation OUT the Solaris viewport stage."""
    node=tagged(root,'terminal:camera_anim:'+shot_id)
    if not node.isDisplayFlagSet():node.setDisplayFlag(True)
    if not node.isCurrent() or not node.isSelected():node.setCurrent(True,clear_all_selected=True)


def activate(root, shot_id):
    global _busy
    if _busy:
        return
    project = load(root)
    shot = project.shot(shot_id)
    mode=None
    if hou.isUIAvailable():
        from .viewers import working_context
        mode=working_context()
    _busy = True
    try:
        from contextlib import nullcontext
        undo_ctx = hou.undos.group('Activate SoulShot') if hasattr(hou, 'undos') else nullcontext()
        with undo_ctx:
            if project.active:
                _last_frames[(project.id, project.active)] = hou.frame()
            if project.active != shot_id:
                project.active = shot_id
                save(root, project)
            if hou.contextOption(project.option) != shot.id:
                hou.setContextOption(project.option, shot.id)
            from soulshot.obj_workspace import show_shot
            show_shot(root,shot.id)
            if hou.isUIAvailable():
                from .viewers import show_shot as show_preview
                show_preview(root,shot.id,mode)
                hou.playbar.stop()
                if tuple(hou.playbar.frameRange()) != tuple(shot.full_range):
                    hou.playbar.setFrameRange(*shot.full_range)
                if tuple(hou.playbar.playbackRange()) != (shot.start, shot.end):
                    hou.playbar.setPlaybackRange(shot.start, shot.end)
                hou.playbar.setPlayMode(hou.playMode.Loop)
                hou.playbar.setRestrictRange(True)
                frame = _last_frames.get((project.id, shot.id), shot.start)
                frame=max(shot.start, min(shot.end, frame))
                if hou.frame()!=frame: hou.setFrame(frame)
                focus_shot_camera(root, shot, mode)
    finally:
        _busy = False
    notify()


def step_shot(root, delta):
    """Step to previous (-1) or next (+1) shot in sequence order, skipping omitted shots when possible."""
    project = _read(root)
    if not project.shots:
        return None
    ordered = sorted(project.shots, key=shot_sort_key)
    active_shots = [s for s in ordered if not workflow.is_omitted(s.status)]
    if active_shots:
        if any(s.id == project.active for s in active_shots):
            current_idx = next(i for i, s in enumerate(active_shots) if s.id == project.active)
            target = active_shots[(current_idx + delta) % len(active_shots)]
        else:
            cur_pos = next((i for i, s in enumerate(ordered) if s.id == project.active), 0)
            step = 1 if delta >= 0 else -1
            target = active_shots[0]
            for offset in range(1, len(ordered) + 1):
                cand = ordered[(cur_pos + offset * step) % len(ordered)]
                if not workflow.is_omitted(cand.status):
                    target = cand
                    break
    else:
        current_idx = next((i for i, s in enumerate(ordered) if s.id == project.active), 0)
        target = ordered[(current_idx + delta) % len(ordered)]
    activate(root, target.id)
    return target


def scene_loading():
    """Ignore intermediate graph events while Houdini replaces the HIP network."""
    hip=getattr(hou,'hipFile',None)
    loading=getattr(hip,'isLoadingHipFile',None)
    return _clearing or (loading is not None and loading())


def _context_changed(name):
    if _busy or scene_loading() or not hou.isUIAvailable():
        return
    for root in projects():
        try:
            project = _read(root)
        except ValueError:
            continue
        if name == project.option:
            value = hou.contextOption(name)
            if value != project.active and value in {s.id for s in project.shots}:
                activate(root, value)
            return


@construction
def _restore_scene(roots):
    def _do_restore():
        for root in roots:
            publish_options(root)
            from . import render_pipeline, obj_workspace
            render_pipeline.observe(root)
            obj_workspace.sync(root)
        if len(roots)==1 and hou.isUIAvailable():
            root=roots[0];active=_read(root).active
            if active:activate(root,active)
    _without_undo(_do_restore)


def _hip_changed(event):
    global _clearing, _has_project_flag
    if event==hou.hipFileEventType.BeforeClear:
        _clearing=True
        from . import pipeline, graph, aovs, viewers
        pipeline.clear()  # Invalidate deferred work belonging to the previous HIP.
        graph.clear();aovs.clear();viewers.clear()
        from .settings_houdini import clear_native_cache
        clear_native_cache()
        return
    if event not in (hou.hipFileEventType.AfterLoad,hou.hipFileEventType.AfterClear):
        return  # Saving needs no SoulShot processing or reserialization.
    _clearing=False
    if scene_loading():
        return  # AfterClear inside a load is intermediate; wait for AfterLoad.
    _last_frames.clear()
    _camera_requests.clear()
    _node_cache.clear()
    _project_cache.clear()
    _has_project_flag = None
    from . import graph, aovs, pipeline, viewers
    pipeline.clear()
    graph.clear()
    aovs.clear()
    viewers.clear()
    try:
        from .settings_houdini import clear_native_cache
        clear_native_cache()
    except Exception:
        pass
    roots=projects()
    if roots:
        try:
            _restore_scene(roots)
        except Exception:
            notify()
        for root in roots:
            try:
                graph.watch(root)
                aovs.watch(root)
            except Exception:
                pass
    else:notify()


def install():
    global _installed
    if _installed:
        return
    hou.addContextOptionChangeCallback(_context_changed)
    hou.hipFile.addEventCallback(_hip_changed)
    _installed = True


def subscribe(widget):
    install()
    _listeners.add(widget)
    hide_legacy_shot_menu()
    for root in projects():
        try:
            def _sync_sub(r=root):
                publish_options(r)
                from . import pipeline,render_pipeline
                render_pipeline.observe(r)
                pipeline.sync(r)
            _without_undo(_sync_sub)
        except Exception:
            pass  # Keep recovery controls accessible with damaged metadata.


def unsubscribe(widget):
    _listeners.discard(widget)


def notify():
    if _building or scene_loading():
        return
    for widget in list(_listeners):
        try:
            widget.refresh()
        except RuntimeError:
            _listeners.discard(widget)
    try:
        from .hud import refresh_all
        refresh_all()
    except Exception:
        pass


def camera_paths(root):
    """Explicit user-requested cook only."""
    stage = tagged(root, "out:camera_anim").stage()
    if stage is None:
        return []
    return sorted(str(p.GetPath()) for p in stage.Traverse() if p.GetTypeName() == "Camera")


@role_scoped
def validate(root, ids=None, require_camera=True):
    errors = []
    project = _read(root)
    project.validate()
    if abs(hou.fps() - project.fps) > .001:
        errors.append(f"HIP FPS is {hou.fps():g}; project expects {project.fps:g}. Set the HIP FPS explicitly.")
    for shot in project.shots:
        if ids is not None and shot.id not in ids:
            continue
        if require_camera and not shot.camera:
            errors.append(shot.name + ": no camera assigned")
        for role in ("render", "settings", "comp_input", "comp_output", "layout", "shading", "camera_anim", "lighting"):
            try:
                tagged(root, role + ":" + shot.id)
            except ValueError as exc:
                errors.append(str(exc))
    return errors
