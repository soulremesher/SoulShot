"""Theme resources shared by widgets, the radial menu and network frames.

Missing resources fall back to the active Qt palette, never a fixed RGB color.
Qt imports stay lazy so project data and graph tools also work in hython.
"""
_RESOURCES = {
    'layout': ('GraphWireUnused', 'Mid'),
    'camera_anim': ('GraphDisplayHighlight', 'Highlight'),
    'lighting': ('GraphBypassFlag', 'Link'),
    'shading': ('GraphRenderHighlight', 'LinkVisited'),
    'render': ('GraphFilterHighlight', 'Link'),
    'comp': ('ParmSyntaxErrorColor', 'BrightText'),
    'batch': ('GraphOverviewBorder', 'Mid'),
}

def color(key):
    resource, role = _RESOURCES.get(key, _RESOURCES['layout'])
    try:
        import hou
        return tuple(hou.ui.colorFromName(resource).rgb())
    except Exception:
        from PySide6 import QtGui, QtWidgets
        app=QtWidgets.QApplication.instance()
        palette=app.palette() if app else QtGui.QPalette()
        qcolor=palette.color(getattr(QtGui.QPalette.ColorRole,role))
        return qcolor.redF(),qcolor.greenF(),qcolor.blueF()


def contrast_text(rgb):
    """Choose black or white using the higher sRGB contrast ratio."""
    linear=[c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4 for c in rgb]
    luminance=sum(c*w for c,w in zip(linear,(.2126,.7152,.0722)))
    return (0.,0.,0.) if (luminance+.05)/.05 >= 1.05/(luminance+.05) else (1.,1.,1.)


def sync_project(root):
    """Refresh only managed frame/label colors; never move or recook a node."""
    import hou
    from . import houdini as h
    network=h.network(root)
    prefix=root.name()+'__' if h.is_flat(root) else ''
    names={**{'box_'+key:key for key in _RESOURCES},
           'box_base_layout':'layout','box_base_shading':'shading',
           'box_base_lighting':'lighting','box_characters':'camera_anim',
           'box_preview':'render'}
    for name,key in names.items():
        frame=network.findNetworkBox(prefix+name)
        if frame is not None:frame.setColor(hou.Color(color(key)))
        label=network.findStickyNote(prefix+name+'__label')
        if label is not None:label.setTextColor(hou.Color(color(key)))
    name=root.userData('soulshot.obj_box')
    if name:
        obj=hou.node('/obj');frame=obj.findNetworkBox(name) if obj is not None else None
        if frame is not None:frame.setColor(hou.Color(color('camera_anim')))
