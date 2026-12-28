"""Lightweight context-aware shot preview/navigation; no scene cooking."""
from collections import deque
import hou

_last_pane = None


def clear():
    global _last_pane
    _last_pane = None


def _ancestor_comp(node):
    curr = node
    while curr is not None and getattr(curr, 'path', lambda: '/')() != '/':
        if hasattr(curr, 'userData'):
            role = curr.userData('soulshot.role') or ''
            if role.startswith('comp:'):
                return True
        if hasattr(curr, 'type'):
            t = curr.type()
            tname = (t.name() if hasattr(t, 'name') else str(t)).split('::')[0]
            if tname in ('copnet', 'cop2net', 'img'):
                return True
        curr = curr.parent() if hasattr(curr, 'parent') else None
    return False


def context(pane):
    try:
        pwd = getattr(pane, 'pwd', lambda: None)()
        if pwd is None:
            return None
        category = getattr(pwd, 'childTypeCategory', lambda: None)()
        cat_name = category.name() if hasattr(category, 'name') else ''
        if cat_name in ('Cop2', 'CopNet', 'Cop'):
            return 'comp'
        if cat_name == 'Top':
            return None
        if cat_name == 'Lop':
            return 'stage'
        if _ancestor_comp(pwd):
            return 'comp'
        path = pwd.path() if hasattr(pwd, 'path') else ''
        if path == '/obj' or path.startswith('/obj/'):
            return 'obj'
        if path == '/stage' or path.startswith('/stage/'):
            return 'stage'
    except Exception:
        return None
    return None


def remember_context(pane):
    """Remember the last clicked work pane, including split OBJ/LOP desktops."""
    global _last_pane
    if pane is not None:
        net_type = getattr(getattr(hou, 'paneTabType', None), 'NetworkEditor', None)
        view_type = getattr(getattr(hou, 'paneTabType', None), 'SceneViewer', None)
        ptype = getattr(pane, 'type', lambda: None)()
        if ptype in (net_type, view_type) and context(pane):
            _last_pane = pane


def working_context():
    global _last_pane
    net_type = getattr(getattr(hou, 'paneTabType', None), 'NetworkEditor', None)
    view_type = getattr(getattr(hou, 'paneTabType', None), 'SceneViewer', None)
    panes = [p for p in getattr(hou.ui, 'paneTabs', lambda: [])() if getattr(p, 'isCurrentTab', lambda: False)() and
             getattr(p, 'type', lambda: None)() in (net_type, view_type)] if hasattr(hou, 'ui') else []
    hovered = getattr(hou.ui, 'paneTabUnderCursor', lambda: None)() if hasattr(hou, 'ui') else None
    if hovered in panes:
        value = context(hovered)
        if value:
            return value
    if _last_pane is not None:
        try:
            getattr(_last_pane, 'type', lambda: None)()
            in_panes = _last_pane in panes
        except Exception:
            _last_pane = None
            in_panes = False
        if in_panes:
            value = context(_last_pane)
            if value:
                return value

    # Check active NetworkEditor first!
    # If the artist is working in a NetworkEditor (Comp or OBJ), stay in that context!
    editors = [p for p in panes if getattr(p, 'type', lambda: None)() == net_type]
    for ed in editors:
        ed_ctx = context(ed)
        if ed_ctx in ('comp', 'obj'):
            return ed_ctx

    # If the network editor is in stage, but there is an active OBJ scene viewer, use 'obj'
    for kind in (view_type, net_type):
        if kind is None:
            continue
        for pane in panes:
            if getattr(pane, 'type', lambda: None)() == kind:
                value = context(pane)
                if value:
                    return value
    return 'stage'


def _pick_network_editor(target_parent=None):
    global _last_pane
    net_type = getattr(getattr(hou, 'paneTabType', None), 'NetworkEditor', None)
    if net_type is None or not hasattr(hou, 'ui'):
        return None
    editors = [p for p in getattr(hou.ui, 'paneTabs', lambda: [])() if getattr(p, 'type', lambda: None)() == net_type]
    visible = [p for p in editors if getattr(p, 'isCurrentTab', lambda: False)()]
    hovered = getattr(hou.ui, 'paneTabUnderCursor', lambda: None)()
    preferred = []
    if hovered in visible:
        preferred.append(hovered)
    if _last_pane is not None:
        try:
            getattr(_last_pane, 'type', lambda: None)()
            if _last_pane in visible and _last_pane not in preferred:
                preferred.append(_last_pane)
        except Exception:
            _last_pane = None
    if target_parent is not None:
        for pool in (preferred, visible, editors):
            for pane in pool:
                try:
                    if hasattr(pane, 'pwd') and pane.pwd() == target_parent:
                        return pane
                except Exception:
                    pass
    return preferred[0] if preferred else (visible[0] if visible else (editors[0] if editors else None))


def _center_editor(pane, position, radius=(6, 4)):
    rect = hou.BoundingRect(
        position - hou.Vector2(radius),
        position + hou.Vector2(radius),
    )
    try:
        pane.setVisibleBounds(
            rect,
            transition_time=0.0,
            max_scale=100.0,
            set_center_when_scale_rejected=False,
        )
    except TypeError:
        pane.setVisibleBounds(rect)
    try:
        bounds = pane.visibleBounds() if hasattr(pane, 'visibleBounds') else None
        center = bounds.center() if bounds is not None and hasattr(bounds, 'center') else None
        if center is not None and hasattr(pane, 'translate'):
            pane.translate(position - center)
    except (TypeError, AttributeError):
        pass
    except getattr(hou, 'Error', RuntimeError):
        pass


_STAGE_SECTION_PREFIXES = (
    ('render', ('render_input:', 'render_native:', 'beauty_product:', 'crypto:', 'beauty_links:', 'settings:', 'render:')),
    ('shading', ('shading:', 'terminal:shading:', 'starter:shading:', 'inherit:shading:')),
    ('lighting', ('lighting:', 'terminal:lighting:', 'starter:lighting:', 'inherit:lighting:')),
    ('camera_anim', ('input:camera_anim:', 'camera_anim:', 'terminal:camera_anim:', 'autofocus_target:', 'autofocus:', 'obj_camera:', 'animation_cache:', 'char_animation:')),
    ('layout', ('layout:', 'terminal:layout:', 'starter:layout:', 'char_merge:', 'char_reference:', 'inherit:layout:')),
)


def _role_section(role, allow_shared=False):
    if not role:
        return None
    for section, prefixes in _STAGE_SECTION_PREFIXES:
        if role.startswith(prefixes):
            return section
    if allow_shared:
        if role.startswith('switch:'):
            sec = role.split(':', 1)[1]
            if sec in ('layout', 'camera_anim', 'lighting', 'shading'):
                return sec
        elif role.startswith(('base_input:', 'base_terminal:', 'base_starter:')):
            parts = role.split(':')
            for part in reversed(parts):
                if part in ('layout', 'lighting', 'shading'):
                    return part
    return None


def _stage_section(root, net, pane=None):
    from . import houdini as h

    candidate = None
    if net is not None:
        if hasattr(net, 'displayNode'):
            try:
                candidate = net.displayNode()
            except Exception:
                candidate = None
        if candidate is None:
            for child in getattr(net, 'children', lambda: ())():
                try:
                    if getattr(child, 'isDisplayFlagSet', lambda: False)():
                        candidate = child
                        break
                except Exception:
                    pass
    if candidate is None and pane is not None and hasattr(pane, 'currentNode'):
        try:
            cur = pane.currentNode()
            if cur is not None and net is not None and hasattr(cur, 'parent') and cur.parent() == net:
                candidate = cur
        except Exception:
            pass
    if candidate is None or net is None:
        return 'render'

    # Handle legacy subnet children inside /stage.
    top = candidate
    while hasattr(top, 'parent') and top.parent() not in (None, net):
        top = top.parent()
    candidate = top if getattr(top, 'parent', lambda: None)() == net else candidate

    role = getattr(candidate, 'userData', lambda k: None)(h.ROLE) or ''
    direct = _role_section(role, allow_shared=True)
    if direct is not None:
        return direct

    # Walk upstream first (staying within section boundaries), then downstream for un-sourced branches.
    seen = {candidate}
    queue = deque(n for n in getattr(candidate, 'inputs', lambda: ())() if n is not None and getattr(n, 'parent', lambda: None)() == net)
    while queue:
        node = queue.popleft()
        if node in seen:
            continue
        seen.add(node)
        r = getattr(node, 'userData', lambda k: None)(h.ROLE) or ''
        if r == 'base' or r.startswith('switch:'):
            continue
        sec = _role_section(r)
        if sec is not None:
            return sec
        queue.extend(n for n in getattr(node, 'inputs', lambda: ())() if n is not None and getattr(n, 'parent', lambda: None)() == net)

    children = getattr(net, 'children', lambda: ())()
    consumers = {}
    for child in children:
        for src in getattr(child, 'inputs', lambda: ())():
            if src is not None:
                consumers.setdefault(src, []).append(child)
    seen = {candidate}
    queue = deque(consumers.get(candidate, ()))
    while queue:
        node = queue.popleft()
        if node in seen:
            continue
        seen.add(node)
        r = getattr(node, 'userData', lambda k: None)(h.ROLE) or ''
        if r == 'base' or r.startswith('switch:'):
            continue
        sec = _role_section(r)
        if sec is not None:
            return sec
        queue.extend(consumers.get(node, ()))

    return 'render'


def _defer_center(pane, position):
    def _run():
        try:
            _center_editor(pane, position)
        except Exception:
            pass
    _run()
    try:
        from PySide6 import QtCore
        QtCore.QTimer.singleShot(0, lambda: _center_editor(pane, position))
    except Exception:
        pass


def show_shot(root, shot_id, mode):
    """Context-aware shot navigation for the active Network Editor and viewers."""
    from . import houdini as h, graph

    if mode == 'comp':
        comp = graph.optional(root, 'comp:' + shot_id)
        pane = _pick_network_editor(comp)
        if comp is not None and pane is not None:
            pwd_changed = False
            if hasattr(pane, 'setPwd') and (not hasattr(pane, 'pwd') or pane.pwd() != comp):
                try:
                    pane.setPwd(comp)
                    pwd_changed = True
                except Exception:
                    pass
            out_node = graph.optional(root, 'comp_output:' + shot_id)
            if out_node is None:
                for child in getattr(comp, 'children', lambda: [])():
                    if getattr(child, 'isDisplayFlagSet', lambda: False)():
                        out_node = child
                        break
            if out_node is not None:
                if hasattr(pane, 'setCurrentNode'):
                    try:
                        pane.setCurrentNode(out_node)
                    except Exception:
                        pass
                try:
                    if pwd_changed:
                        _defer_center(pane, out_node.position())
                    else:
                        _center_editor(pane, out_node.position())
                except Exception:
                    pass
        return

    if mode == 'obj':
        from . import obj_workspace
        try:
            target = obj_workspace.camera_for_shot(root, shot_id)
        except Exception:
            target = None
        if target is None:
            target = graph.optional(root, 'obj_animation:' + shot_id) or graph.optional(root, 'obj_mirror:' + shot_id)
        obj_node = getattr(hou, 'node', lambda p: None)('/obj')
        pane = _pick_network_editor(obj_node)
        if target is not None and pane is not None:
            # Avoid ripping an artist out of /stage when only the SceneViewer is in /obj.
            if obj_node is not None and hasattr(pane, 'pwd') and pane.pwd() != obj_node:
                if context(pane) != 'obj':
                    return
                try:
                    pane.setPwd(obj_node)
                except Exception:
                    pass
            if hasattr(pane, 'setCurrentNode'):
                try:
                    pane.setCurrentNode(target)
                except Exception:
                    pass
            try:
                _center_editor(pane, target.position())
            except Exception:
                pass
        return

    if mode == 'stage':
        from . import pipeline
        net = h.network(root)
        pane = _pick_network_editor(net)
        # Keep dynamic switch:* display flags intact instead of pinning to one shot branch.
        display_node = None
        try:
            if hasattr(net, 'displayNode'):
                display_node = net.displayNode()
        except Exception:
            display_node = None
        if display_node is not None and (getattr(display_node, 'userData', lambda k: None)(h.ROLE) or '').startswith('switch:'):
            return
        section = _stage_section(root, net, pane)
        target_role = pipeline.navigation_role(section) + shot_id
        node = graph.optional(root, target_role) or graph.optional(root, 'settings:' + shot_id)
        if node is not None:
            if hasattr(node, 'isDisplayFlagSet') and not node.isDisplayFlagSet():
                try:
                    node.setDisplayFlag(True)
                except Exception:
                    pass
            if hasattr(node, 'isCurrent') and (not node.isCurrent() or not node.isSelected()):
                try:
                    node.setCurrent(True, clear_all_selected=True)
                except Exception:
                    pass
            parent = node.parent() if hasattr(node, 'parent') else None
            if pane is None:
                pane = _pick_network_editor(parent)
            if pane is not None:
                pwd_changed = False
                if hasattr(pane, 'pwd') and parent is not None and pane.pwd() != parent:
                    try:
                        pane.setPwd(parent)
                        pwd_changed = True
                    except Exception:
                        pass
                if hasattr(pane, 'setCurrentNode'):
                    try:
                        pane.setCurrentNode(node)
                    except Exception:
                        pass
                try:
                    if pwd_changed:
                        _defer_center(pane, node.position())
                    else:
                        _center_editor(pane, node.position())
                except Exception:
                    pass
        return
