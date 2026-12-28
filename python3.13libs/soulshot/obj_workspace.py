"""Shot camera mirrors and artist-owned animation workspaces in OBJ."""
import json
import hou
from . import houdini as h
from .model import slug, node_slug, shot_sort_key
from .theme import frame_color as color


def _is_top_level_obj(node):
    parent = node.parent() if hasattr(node, 'parent') else None
    return parent is None or (hasattr(parent, 'path') and parent.path() == '/obj')


def _all_obj_mirrors(root):
    obj = getattr(hou, 'node', lambda p: None)('/obj')
    if obj is None:
        return []
    owner = h._read(root).id
    try:
        candidates = obj.allSubChildren(recurse_in_locked_nodes=False)
    except TypeError:
        candidates = obj.allSubChildren()
    return [n for n in candidates if getattr(n, 'userData', lambda k: None)(h.OWNER) == owner and (getattr(n, 'userData', lambda k: None)(h.ROLE) or '').startswith('obj_mirror:')]


def owned(root):
    obj = getattr(hou, 'node', lambda p: None)('/obj')
    owner = h._read(root).id
    return [n for n in obj.children() if getattr(n, 'userData', lambda k: None)(h.OWNER) == owner] if obj else []


def is_camera_node(n):
    if n is None:
        return False
    t = getattr(n, 'type', lambda: None)()
    tname = t.name().split('::')[0] if t and hasattr(t, 'name') else ''
    if not tname or 'lopimport' in tname.lower():
        return False
    cam_cat = getattr(hou, 'objNodeTypeCategory', lambda: None)()
    if cam_cat is not None and hasattr(t, 'category') and t.category() != cam_cat:
        return False
    if tname == 'cam':
        return True
    if tname in ('geo', 'null', 'subnet', 'lopnet', 'ropnet', 'copnet', 'topnet', 'fetch', 'merge', 'switch'):
        return False
    if hasattr(n, 'params') and isinstance(n.params, dict) and ('focal' not in n.params or 'aperture' not in n.params):
        return False
    parm_fn = getattr(n, 'parm', None)
    return parm_fn is not None and parm_fn('focal') is not None and parm_fn('aperture') is not None


def _remove_mirror_node(node):
    t = getattr(node, 'type', lambda: None)()
    tname = t.name().split('::')[0] if t and hasattr(t, 'name') else ''
    if tname == 'lopimportcam':
        try:
            node.destroy()
        except getattr(hou, 'ObjectWasDeleted', RuntimeError):
            pass
        return True
    if getattr(node, 'userData', lambda k: None)(h.ROLE) is not None:
        node.destroyUserData(h.ROLE)
    if getattr(node, 'userData', lambda k: None)(h.OWNER) is not None:
        node.destroyUserData(h.OWNER)
    return False


def find_obj_camera(root, shot, children=None):
    """Find or recognize an OBJ-level camera for a shot."""
    obj = getattr(hou, 'node', lambda p: None)('/obj')
    if obj is None:
        return None

    # 1. Check if shot already has obj_camera set and valid
    if getattr(shot, 'obj_camera', None):
        cam = getattr(hou, 'node', lambda p: None)(shot.obj_camera)
        if is_camera_node(cam):
            return cam

    # 2. Check if there is an importer in Solaris (sceneimport) referencing an OBJ camera
    cleared_importer = False
    try:
        from . import graph, pipeline
        importer = graph.optional(root, 'obj_camera:' + shot.id)
        if importer is not None:
            found_any = False
            for parm_name in ('objects', 'forceobjects'):
                p = getattr(importer, 'parm', lambda name: None)(parm_name)
                if p is not None:
                    src_path = p.evalAsString().strip() if hasattr(p, 'evalAsString') else ''
                    if src_path:
                        found_any = True
                        first_path = src_path.split()[0]
                        cam = getattr(hou, 'node', lambda p: None)(first_path)
                        if is_camera_node(cam):
                            return cam
            if not found_any and pipeline.prior_bypass(importer):
                cleared_importer = True
    except Exception:
        pass

    if children is None:
        children = obj.children() if hasattr(obj, 'children') else ()

    # 3. Check for an already tagged obj_mirror that is an actual OBJ cam (not lopimportcam)
    owner = h._read(root).id
    mirror_role = 'obj_mirror:' + shot.id
    for n in children:
        if getattr(n, 'userData', lambda k: None)(h.OWNER) == owner and n.userData(h.ROLE) == mirror_role:
            if is_camera_node(n):
                return n

    # 4. Search /obj for a cam node matching shot name (skip if explicitly cleared)
    if not cleared_importer:
        expected_slug = node_slug(shot.name).lower()
        candidate_names = {expected_slug, 'cam_' + expected_slug, expected_slug + '_cam'}
        for n in children:
            n_owner = getattr(n, 'userData', lambda k: None)(h.OWNER)
            n_role = getattr(n, 'userData', lambda k: None)(h.ROLE) or ''
            if n_owner == owner and n_role.startswith('obj_mirror:') and n_role != mirror_role:
                continue
            cname = getattr(n, 'name', lambda: '')().lower()
            if cname in candidate_names and is_camera_node(n):
                return n

    return None


def sync_rigs(project, shot, animation, warnings):
    """Seed assigned rigs without rebuilding or wiring the artist's SOP graph."""
    from .dependencies import writable
    roles = {}
    for node in animation.children():
        if node.userData(h.OWNER) != project.id:
            continue
        role = node.userData(h.ROLE) or ''
        if role.startswith('obj_rig:'):
            if role in roles:
                warnings.append(animation.path() + ': duplicate rig identity; rig imports preserved unchanged.')
                return
            roles[role] = node

    for character in project.characters:
        role = 'obj_rig:' + character.id + ':' + shot.id
        node = roles.get(role)
        is_assigned = character.id in shot.characters and bool(character.rig_path.strip())

        if not is_assigned:
            if node is not None:
                # If a char is removed, just bypass the added file node for that char, don't delete it
                if hasattr(node, 'bypass') and hasattr(node, 'isBypassed') and not node.isBypassed():
                    node.bypass(True)
                    node.setUserData('soulshot.rig_detached', '1')
            continue

        created = False
        try:
            if node is None:
                occupied = animation.children()
                node = h.node_of(animation, ('file',), 'RIG_' + slug(character.name))
                created = True
                node.parm('file').set(character.rig_path)
                if occupied:
                    x = max(n.position()[0] + max(n.size()[0], len(n.name()) * .15) for n in occupied) + 2
                    y = max(n.position()[1] for n in occupied)
                    node.setPosition(hou.Vector2((x, y)))
                    node.setDisplayFlag(False)
                    node.setRenderFlag(False)
                else:
                    node.setPosition(hou.Vector2((0, 0)))
                h.tag(node, project, role)
                node.setUserData('soulshot.rig_path', character.rig_path)
                node.setUserData('soulshot.rig_name', 'RIG_' + slug(character.name))
                roles[role] = node
            elif node.type().name().split('::')[0] != 'file':
                warnings.append(node.path() + ': rig node type changed; preserved unchanged.')
                continue
            else:
                if hasattr(node, 'bypass') and hasattr(node, 'isBypassed') and node.isBypassed():
                    if node.userData('soulshot.rig_detached') == '1':
                        node.bypass(False)
                if node.userData('soulshot.rig_detached') is not None:
                    node.destroyUserData('soulshot.rig_detached')
                parm = node.parm('file')
                raw = parm.unexpandedString()
                if raw != character.rig_path:
                    allowed, reason = writable(parm)
                    if raw != node.userData('soulshot.rig_path') or not allowed:
                        warnings.append(node.path() + ': customized rig path preserved' + (' (' + reason + ')' if reason else '') + '.')
                    else:
                        parm.set(character.rig_path)
                        node.setUserData('soulshot.rig_path', character.rig_path)
            name = 'RIG_' + slug(character.name)
            if node.userData('soulshot.rig_name') != name:
                if node.name() != name:
                    node.setName(name, unique_name=True)
                node.setUserData('soulshot.rig_name', name)
        except Exception as exc:
            if created and node is not None:
                node.destroy()
            warnings.append(shot.name + ' / ' + character.name + ': rig import could not be synchronized: ' + str(exc))

    project_char_ids = {c.id for c in project.characters}
    for role, node in roles.items():
        parts = role.split(':')
        if len(parts) >= 2 and parts[1] not in project_char_ids:
            if hasattr(node, 'bypass') and hasattr(node, 'isBypassed') and not node.isBypassed():
                node.bypass(True)
                node.setUserData('soulshot.rig_detached', '1')


def camera_for_shot(root, shot_id):
    """Resolve by immutable identity, repairing only managed camera source paths."""
    project = h._read(root)
    shot = project.shot(shot_id)
    obj_cam = find_obj_camera(root, shot)
    if obj_cam is not None:
        return obj_cam
    obj = getattr(hou, 'node', lambda p: None)('/obj')
    if obj is None:
        raise ValueError('OBJ context is unavailable for the shot camera.')
    matches = [n for n in owned(root) if n.userData(h.ROLE) == 'obj_mirror:' + shot.id]
    if len(matches) > 1:
        raise ValueError(shot.name + ': duplicate managed OBJ cameras; camera selection cancelled.')
    if matches:
        node = matches[0]
        if node.type().name().split('::')[0] != 'lopimportcam':
            raise ValueError(node.path() + ': managed camera type changed; camera selection cancelled.')
    else:
        node = h.tag(h.node_of(obj, ('lopimportcam',), slug(shot.name)), project, 'obj_mirror:' + shot.id)
    try:
        source = h.tagged(root, 'terminal:camera_anim:' + shot.id)
        for name, value in (('loppath', source.path()), ('primpath', shot.camera)):
            parm = getattr(node, 'parm', lambda k: None)(name)
            if parm is not None and parm.rawValue() != value:
                parm.set(value, follow_parm_reference=False)
    except Exception:
        pass
    return node


def sync(root, apply_visibility=True, do_organize=True):
    obj = getattr(hou, 'node', lambda p: None)('/obj')
    if obj is None:
        return  # Standalone graph tests have no Object context.
    project = h._read(root)
    nodes = owned(root)
    roles = {}
    warnings = []
    for node in nodes:
        role = node.userData(h.ROLE)
        if role in roles:
            warnings.append('Duplicate SoulShot OBJ identity preserved: ' + str(role))
            continue
        roles[role] = node
    ids = {s.id for s in project.shots}
    for node in nodes:
        role = node.userData(h.ROLE) or ''
        if role.startswith('obj_mirror:') and role.split(':')[-1] not in ids:
            _remove_mirror_node(node)
        elif role.startswith(('obj_animation:', 'obj_scene:', 'obj_extras:')) and role.split(':')[-1] not in ids:
            node.setComment('SoulShot: shot removed. Work preserved for manual recovery.')
    for nested_mirror in _all_obj_mirrors(root):
        nrole = nested_mirror.userData(h.ROLE) or ''
        if nrole.split(':')[-1] not in ids:
            _remove_mirror_node(nested_mirror)
    children = list(obj.children()) if hasattr(obj, 'children') else []
    cam_updates = {}
    for shot in sorted(project.shots, key=shot_sort_key):
        role = 'obj_mirror:' + shot.id
        node = roles.get(role)
        obj_cam = find_obj_camera(root, shot, children=children)
        if obj_cam is not None:
            if node is not None and node != obj_cam:
                try:
                    if _remove_mirror_node(node) and node in children:
                        children.remove(node)
                except Exception:
                    pass
                node = None
            expected = node_slug(shot.name)
            if _is_top_level_obj(obj_cam) and hasattr(obj_cam, 'name') and obj_cam.name() != expected:
                try:
                    obj_cam.setName(expected, unique_name=True)
                except Exception:
                    pass
            if hasattr(obj_cam, 'path'):
                cam_path = obj_cam.path()
                if shot.obj_camera != cam_path:
                    cam_updates[shot.id] = cam_path
            h.tag(obj_cam, project, role)
            roles[role] = obj_cam
            # Ensure no other owned lopimportcam exists for this shot
            for n in list(children):
                if n != obj_cam:
                    n_role = getattr(n, 'userData', lambda k: None)(h.ROLE) or ''
                    n_owner = getattr(n, 'userData', lambda k: None)(h.OWNER)
                    if n_role == role or (n_owner == project.id and getattr(n, 'name', lambda: '')() == expected):
                        t = getattr(n, 'type', lambda: None)()
                        tname = t.name().split('::')[0] if t else ''
                        if tname == 'lopimportcam':
                            try:
                                n.destroy()
                                if n in children:
                                    children.remove(n)
                            except Exception:
                                pass
        else:
            if node is not None and node.type().name().split('::')[0] != 'lopimportcam':
                node.destroyUserData(h.ROLE)
                node.destroyUserData(h.OWNER)
                node = None
            try:
                source = h.tagged(root, 'terminal:camera_anim:' + shot.id)
            except ValueError:
                warnings.append(shot.name + ': camera section output missing; use Update to repair its boundary.')
                source = None
            if source is not None:
                expected_mirror = node_slug(shot.name)
                if node is None:
                    node = h.tag(h.node_of(obj, ('lopimportcam',), expected_mirror), project, role)
                    roles[role] = node
                    children.append(node)
                elif node.type().name().split('::')[0] != 'lopimportcam':
                    warnings.append(node.path() + ': managed camera type was changed; preserved unchanged.')
                    node = None
                if node is not None:
                    if node.name() != expected_mirror:
                        node.setName(expected_mirror, unique_name=True)
                    for name, value in (('loppath', source.path()), ('primpath', shot.camera)):
                        parm = node.parm(name)
                        if parm is not None and parm.rawValue() != value:
                            parm.set(value, follow_parm_reference=False)

        # Animation container: created by default for every shot
        role = 'obj_animation:' + shot.id
        animation = roles.get(role)
        anim_name = 'Animation_' + node_slug(shot.name).removeprefix('Shot_')
        if animation is None:
            animation = h.tag(obj.createNode('geo', node_name=anim_name,
                                             run_init_scripts=False), project, role)
            roles[role] = animation
        if animation is not None:
            if animation.name() != anim_name:
                animation.setName(anim_name, unique_name=True)
            if animation.type().name().split('::')[0] == 'geo':
                sync_rigs(project, shot, animation, warnings)
            else:
                warnings.append(animation.path() + ': animation container type changed; rig imports preserved.')

        # Scene container: created by default for every shot with lopimport and OUT null
        role = 'obj_scene:' + shot.id
        scene = roles.get(role)
        scene_name = 'Scene_' + node_slug(shot.name).removeprefix('Shot_')
        if scene is None:
            scene = obj.createNode('geo', node_name=scene_name, run_init_scripts=False)
            try:
                importer = h.node_of(scene, ('lopimport',), 'IMPORT_SCENE')
                h.set_menu(h.parameter(importer, ('timesample',)), ('Static',))
                output = h.node_of(scene, ('null',), 'OUT')
                output.setInput(0, importer)
                if hasattr(importer, 'setPosition'):
                    importer.setPosition(hou.Vector2((0, 0)))
                if hasattr(output, 'setPosition'):
                    output.setPosition(hou.Vector2((0, -2)))
                if hasattr(output, 'setDisplayFlag'):
                    output.setDisplayFlag(True)
                if hasattr(output, 'setRenderFlag'):
                    output.setRenderFlag(True)
                h.tag(scene, project, role)
                roles[role] = scene
            except Exception:
                scene.destroy()
                raise
        if scene is not None:
            if scene.name() != scene_name:
                scene.setName(scene_name, unique_name=True)

        # Extras container: created by default for every shot for sims and extra geometry
        role = 'obj_extras:' + shot.id
        extras = roles.get(role)
        extras_name = 'Extras_' + node_slug(shot.name).removeprefix('Shot_')
        if extras is None:
            extras = h.tag(obj.createNode('geo', node_name=extras_name,
                                          run_init_scripts=False), project, role)
            roles[role] = extras
        if extras is not None:
            if extras.name() != extras_name:
                extras.setName(extras_name, unique_name=True)

    if cam_updates:
        try:
            writable = h.load(root)
            for sid, cam_path in cam_updates.items():
                writable.shot(sid).obj_camera = cam_path
            h.save(root, writable)
        except Exception:
            pass
    if do_organize:
        organize(root, reconcile_cameras=False)
    if apply_visibility and project.active:
        show_shot(root, project.active)
    warn_str = '\n'.join(warnings)
    if (root.userData('soulshot.obj_warnings') or '') != warn_str:
        root.setUserData('soulshot.obj_warnings', warn_str)


def _move_if_needed(node, x, y):
    p = node.position()
    if abs(p[0] - x) > 0.001 or abs(p[1] - y) > 0.001:
        node.setPosition(hou.Vector2((x, y)))


def _sync_network_box(frame, comment, target_color, items, bounds):
    comment_fn = getattr(frame, 'comment', None)
    if not callable(comment_fn) or comment_fn() != comment:
        frame.setComment(comment)
    color_fn = getattr(frame, 'color', None)
    if not callable(color_fn):
        frame.setColor(target_color)
    else:
        try:
            if color_fn() != target_color:
                frame.setColor(target_color)
        except Exception:
            frame.setColor(target_color)
    frame.setAutoFit(False)
    items_list = list(items)
    if items_list and bounds is not None:
        current_items = set(frame.items())
        desired_items = set(items_list)
        try:
            cur_pos = frame.position()
            cur_size = frame.size()
            same_bounds = (
                abs(cur_pos[0] - bounds.min()[0]) < 0.01 and
                abs(cur_pos[1] - bounds.min()[1]) < 0.01 and
                abs(cur_size[0] - bounds.size()[0]) < 0.01 and
                abs(cur_size[1] - bounds.size()[1]) < 0.01
            )
        except Exception:
            same_bounds = False
        if current_items == desired_items and same_bounds:
            return
        # Detach items before resizing bounds; native network boxes translate attached contents.
        positions = [(n, hou.Vector2(tuple(n.position()))) for n in items_list]
        for n in tuple(frame.items()):
            frame.removeItem(n)
        frame.setBounds(bounds)
        for n, pos in positions:
            n.setPosition(pos)
            frame.addItem(n)
    else:
        current_items = set(frame.items())
        desired_items = set(items_list)
        if current_items != desired_items:
            for n in tuple(current_items - desired_items):
                frame.removeItem(n)
            for n in items_list:
                if n not in current_items:
                    frame.addItem(n)


def show_shot(root, shot_id):
    """Viewport display flags only; never change SOP flags, bypass or render flags."""
    seen = set()
    for node in (*owned(root), *_all_obj_mirrors(root)):
        if node in seen:
            continue
        seen.add(node)
        role = node.userData(h.ROLE) or ''
        if role.startswith(('obj_mirror:', 'obj_scene:', 'obj_animation:', 'obj_extras:')):
            visible = role.rsplit(':', 1)[-1] == shot_id
            current = node.isDisplayFlagSet() if hasattr(node, 'isDisplayFlagSet') else False
            if current != visible and hasattr(node, 'setDisplayFlag'):
                node.setDisplayFlag(visible)


def organize(root, reconcile_cameras=True):
    obj = getattr(hou, 'node', lambda p: None)('/obj')
    if obj is None:
        return
    project = h._read(root)

    children = list(obj.children()) if hasattr(obj, 'children') else []

    if reconcile_cameras:
        # 1. Recognize OBJ level cameras, remove redundant lopimportcam nodes, and place the OBJ camera in the network box
        cam_updates = {}
        for shot in project.shots:
            obj_cam = find_obj_camera(root, shot, children=children)
            if obj_cam is not None:
                h.tag(obj_cam, project, 'obj_mirror:' + shot.id)
                expected_name = node_slug(shot.name)
                if _is_top_level_obj(obj_cam) and hasattr(obj_cam, 'name') and obj_cam.name() != expected_name:
                    try:
                        obj_cam.setName(expected_name, unique_name=True)
                    except Exception:
                        pass
                if hasattr(obj_cam, 'path') and shot.obj_camera != obj_cam.path():
                    cam_updates[shot.id] = obj_cam.path()

                # Remove redundant owned lopimportcam for this shot
                for n in list(children):
                    if n != obj_cam:
                        role = getattr(n, 'userData', lambda k: None)(h.ROLE) or ''
                        n_owner = getattr(n, 'userData', lambda k: None)(h.OWNER)
                        if role == 'obj_mirror:' + shot.id or (n_owner == project.id and getattr(n, 'name', lambda: '')() == expected_name):
                            t = getattr(n, 'type', lambda: None)()
                            tname = t.name().split('::')[0] if t else ''
                            if tname == 'lopimportcam':
                                try:
                                    n.destroy()
                                    if n in children:
                                        children.remove(n)
                                except Exception:
                                    pass

        if cam_updates:
            try:
                writable = h.load(root)
                for sid, cam_path in cam_updates.items():
                    writable.shot(sid).obj_camera = cam_path
                h.save(root, writable)
            except Exception:
                pass

    nodes = owned(root)
    if not nodes:
        return

    # Cameras and Animation section
    name = root.userData('soulshot.obj_box')
    frame = obj.findNetworkBox(name) if name else None
    if frame is None:
        frame = obj.createNetworkBox('SoulShot_Cameras_Animation_' + project.id)
        root.setUserData('soulshot.obj_box', frame.name())
    source = h.network(root).findNetworkBox(root.name() + '__box_camera_anim')
    src_col = source.color() if (source is not None and callable(source.color)) else (source.color if source is not None else None)
    cam_color = src_col if src_col is not None else hou.Color(color('camera_anim'))
    origin = root.userData('soulshot.obj_origin')
    if origin is None:
        x = max((n.position()[0] + n.size()[0] for n in obj.children() if n not in nodes), default=-4) + 4
        origin = json.dumps([x, 0])
        root.setUserData('soulshot.obj_origin', origin)
    x, y = json.loads(origin)
    roles = {n.userData(h.ROLE): n for n in nodes}
    active = []
    for i, shot in enumerate(sorted(project.shots, key=shot_sort_key)):
        for row, key in enumerate(('obj_mirror:', 'obj_animation:', 'obj_scene:')):
            node = roles.get(key + shot.id)
            if node is not None:
                _move_if_needed(node, x + i * 5, y - row * 3)
                active.append(node)
    # Retired animation workspaces stay visible; never clear or remove them.
    retired = [n for n in nodes if n not in active and (n.userData(h.ROLE) or '').startswith(('obj_animation:', 'obj_scene:'))]
    for i, node in enumerate(retired):
        _move_if_needed(node, x + i * 5, y - 10)
        active.append(node)
    cam_bounds = None
    if active:
        lo = hou.Vector2((min(n.position()[0] for n in active) - 2, min(n.position()[1] for n in active) - 1))
        hi = hou.Vector2((max(n.position()[0] + max(n.size()[0], len(n.name()) * .15) for n in active) + 2,
                          max(n.position()[1] + n.size()[1] for n in active) + 2))
        cam_bounds = hou.BoundingRect(lo, hi)
    _sync_network_box(frame, 'Cameras and Animation', cam_color, active, cam_bounds)

    # Extras section: frame in grey for extra geometry / simulations per shot
    extras_name = root.userData('soulshot.obj_extras_box')
    frame_extras = obj.findNetworkBox(extras_name) if extras_name else None
    if frame_extras is None:
        frame_extras = obj.createNetworkBox('SoulShot_Extras_' + project.id)
        root.setUserData('soulshot.obj_extras_box', frame_extras.name())
    from . import theme
    extras_color = hou.Color(theme.frame_color('extras'))

    y_extras = (min(n.position()[1] for n in (active or retired)) - 4) if (active or retired) else (y - 12)
    active_extras = []
    for i, shot in enumerate(sorted(project.shots, key=shot_sort_key)):
        node = roles.get('obj_extras:' + shot.id)
        if node is not None:
            _move_if_needed(node, x + i * 5, y_extras)
            active_extras.append(node)

    retired_extras = [n for n in nodes if n not in active_extras and (n.userData(h.ROLE) or '').startswith('obj_extras:')]
    for i, node in enumerate(retired_extras):
        _move_if_needed(node, x + i * 5, y_extras - 5)
        active_extras.append(node)

    extras_bounds = None
    if active_extras:
        lo_ex = hou.Vector2((min(n.position()[0] for n in active_extras) - 2, min(n.position()[1] for n in active_extras) - 1))
        hi_ex = hou.Vector2((max(n.position()[0] + max(n.size()[0], len(n.name()) * .15) for n in active_extras) + 2,
                             max(n.position()[1] + n.size()[1] for n in active_extras) + 2))
        extras_bounds = hou.BoundingRect(lo_ex, hi_ex)
    _sync_network_box(frame_extras, 'Extras', extras_color, active_extras, extras_bounds)


def retire(root):
    """Remove managed view mirrors; retain all artist animation workspaces."""
    seen = set()
    for node in (*owned(root), *_all_obj_mirrors(root)):
        if node in seen:
            continue
        seen.add(node)
        role = node.userData(h.ROLE) or ''
        if role.startswith('obj_mirror:'):
            if node.type().name().split('::')[0] == 'lopimportcam':
                try:
                    node.destroy()
                except getattr(hou, 'ObjectWasDeleted', RuntimeError):
                    pass
            else:
                if node.userData(h.ROLE) is not None: node.destroyUserData(h.ROLE)
                if node.userData(h.OWNER) is not None: node.destroyUserData(h.OWNER)
        elif role.startswith(('obj_animation:', 'obj_scene:', 'obj_extras:')):
            node.setComment('SoulShot project removed. Work preserved for manual recovery.')
