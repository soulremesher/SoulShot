"""Lightweight context-aware shot preview/navigation; no scene cooking."""
import hou

_last_pane=None


def context(pane):
    try:
        pwd=pane.pwd()
        if pwd is None:return None
        category=pwd.childTypeCategory()
        if category is not None and category.name()=='Lop':return 'stage'
        path=pwd.path()
        if path=='/obj' or path.startswith('/obj/'):return 'obj'
        if path=='/stage' or path.startswith('/stage/'):return 'stage'
    except hou.Error:return None  # A pane may still reference a closing network.
    return None


def remember_context(pane):
    """Remember the last clicked work pane, including split OBJ/LOP desktops."""
    global _last_pane
    if pane is not None and pane.type() in (hou.paneTabType.SceneViewer,hou.paneTabType.NetworkEditor):
        if context(pane):_last_pane=pane


def working_context():
    panes=[p for p in hou.ui.paneTabs() if p.isCurrentTab() and
           p.type() in (hou.paneTabType.SceneViewer,hou.paneTabType.NetworkEditor)]
    hovered=hou.ui.paneTabUnderCursor()
    if hovered in panes:
        value=context(hovered)
        if value:return value
    if _last_pane in panes:
        value=context(_last_pane)
        if value:return value
    # A click in the SoulShot panel has no network PWD. The visible scene
    # viewer tells us whether the artist is animating in OBJ or in Solaris.
    for kind in (hou.paneTabType.SceneViewer,hou.paneTabType.NetworkEditor):
        for pane in panes:
            if pane.type()==kind:
                value=context(pane)
                if value:return value
    return 'stage'


def show_shot(root,shot_id,mode):
    """Select/display the final LOP only; never navigate a Network Editor.

    OBJ visibility is maintained by activate/show_shot in obj_workspace.
    Keep the artist's current OBJ/SOP selection and work location intact.
    """
    if mode!='stage':return
    from . import houdini as h
    node=h.tagged(root,'settings:'+shot_id)
    if not node.isDisplayFlagSet():node.setDisplayFlag(True)
    if not node.isCurrent() or not node.isSelected():node.setCurrent(True,clear_all_selected=True)
