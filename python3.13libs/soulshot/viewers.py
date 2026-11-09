"""Lightweight context-aware shot preview/navigation; no scene cooking."""
import hou

_last_pane = None


def context(pane):
    try:
        pwd = getattr(pane, 'pwd', lambda: None)()
        if pwd is None:
            return None
        path = pwd.path() if hasattr(pwd, 'path') else ''
        if path == '/obj' or path.startswith('/obj/'):
            category = getattr(pwd, 'childTypeCategory', lambda: None)()
            cat_name = category.name() if hasattr(category, 'name') else ''
            if cat_name == 'Lop':
                return 'stage'
            return 'obj'
        if path == '/stage' or path.startswith('/stage/'):
            # Check comp first (comp networks or COP subnets under /stage)
            curr = pwd
            while curr is not None and getattr(curr, 'path', lambda: '/')() != '/':
                if hasattr(curr, 'userData'):
                    role = curr.userData('soulshot.role') or ''
                    if role.startswith('comp:'):
                        return 'comp'
                if hasattr(curr, 'type'):
                    t = curr.type()
                    tname = t.name() if hasattr(t, 'name') else str(t)
                    if tname in ('copnet', 'cop2net', 'img'):
                        return 'comp'
                curr = curr.parent() if hasattr(curr, 'parent') else None
            return 'stage'
        category = getattr(pwd, 'childTypeCategory', lambda: None)()
        cat_name = category.name() if hasattr(category, 'name') else ''
        if cat_name in ('Cop2', 'CopNet', 'Cop'):
            return 'comp'
        if cat_name == 'Lop':
            return 'stage'
        # Check comp first (comp networks or COP subnets under other contexts)
        curr = pwd
        while curr is not None and getattr(curr, 'path', lambda: '/')() != '/':
            if hasattr(curr, 'userData'):
                role = curr.userData('soulshot.role') or ''
                if role.startswith('comp:'):
                    return 'comp'
            if hasattr(curr, 'type'):
                t = curr.type()
                tname = t.name() if hasattr(t, 'name') else str(t)
                if tname in ('copnet', 'cop2net', 'img'):
                    return 'comp'
            curr = curr.parent() if hasattr(curr, 'parent') else None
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
    net_type = getattr(getattr(hou, 'paneTabType', None), 'NetworkEditor', None)
    view_type = getattr(getattr(hou, 'paneTabType', None), 'SceneViewer', None)
    panes = [p for p in getattr(hou.ui, 'paneTabs', lambda: [])() if getattr(p, 'isCurrentTab', lambda: False)() and
             getattr(p, 'type', lambda: None)() in (net_type, view_type)] if hasattr(hou, 'ui') else []
    hovered = getattr(hou.ui, 'paneTabUnderCursor', lambda: None)() if hasattr(hou, 'ui') else None
    if hovered in panes:
        value = context(hovered)
        if value:
            return value
    if _last_pane in panes:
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


def show_shot(root, shot_id, mode):
    """Context-aware shot navigation for the active Network Editor and viewers."""
    from . import houdini as h, graph

    net_type = getattr(getattr(hou, 'paneTabType', None), 'NetworkEditor', None)
    editors = [p for p in getattr(hou.ui, 'paneTabs', lambda: [])() if net_type is not None and getattr(p, 'type', lambda: None)() == net_type] if hasattr(hou, 'ui') else []
    visible = [p for p in editors if getattr(p, 'isCurrentTab', lambda: False)()]
    pane = visible[0] if visible else (editors[0] if editors else None)

    if mode == 'comp':
        comp = graph.optional(root, 'comp:' + shot_id)
        if comp is not None and pane is not None:
            if hasattr(pane, 'setPwd'):
                pane.setPwd(comp)
            out_node = graph.optional(root, 'comp_output:' + shot_id)
            if out_node is None:
                for child in getattr(comp, 'children', lambda: [])():
                    if getattr(child, 'isDisplayFlagSet', lambda: False)():
                        out_node = child
                        break
            if out_node is not None:
                if hasattr(pane, 'setCurrentNode'):
                    pane.setCurrentNode(out_node)
                try:
                    pane.setVisibleBounds(hou.BoundingRect(
                        out_node.position() - hou.Vector2((6, 4)),
                        out_node.position() + hou.Vector2((6, 4))
                    ))
                except Exception:
                    pass
        return

    if mode == 'obj':
        from . import obj_workspace
        target = obj_workspace.camera_for_shot(root, shot_id)
        if target is None:
            target = graph.optional(root, 'obj_animation:' + shot_id) or graph.optional(root, 'obj_mirror:' + shot_id)
        if target is not None and pane is not None:
            obj_node = getattr(hou, 'node', lambda p: None)('/obj')
            if obj_node is not None and hasattr(pane, 'pwd') and pane.pwd() != obj_node:
                try:
                    pane.setPwd(obj_node)
                except Exception:
                    pass
            if hasattr(pane, 'setCurrentNode'):
                pane.setCurrentNode(target)
            try:
                pane.setVisibleBounds(hou.BoundingRect(
                    target.position() - hou.Vector2((6, 4)),
                    target.position() + hou.Vector2((6, 4))
                ))
            except Exception:
                pass
        return

    if mode == 'stage':
        node = graph.optional(root, 'settings:' + shot_id)
        if node is not None:
            if hasattr(node, 'isDisplayFlagSet') and not node.isDisplayFlagSet():
                node.setDisplayFlag(True)
            if hasattr(node, 'isCurrent') and (not node.isCurrent() or not node.isSelected()):
                node.setCurrent(True, clear_all_selected=True)
            if pane is not None:
                if hasattr(pane, 'pwd') and hasattr(node, 'parent') and pane.pwd() != node.parent():
                    try:
                        pane.setPwd(node.parent())
                    except Exception:
                        pass
                if hasattr(pane, 'setCurrentNode'):
                    pane.setCurrentNode(node)
                try:
                    pane.setVisibleBounds(hou.BoundingRect(
                        node.position() - hou.Vector2((6, 4)),
                        node.position() + hou.Vector2((6, 4))
                    ))
                except Exception:
                    pass
        return
