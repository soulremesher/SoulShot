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
    'preview': ('GraphOverviewBackground', 'Dark'),
    'extras': ('GraphOverviewBackground', 'Mid'),
}

# Harmonized studio palette for network boxes and graph frames
_HARMONIZED = {
    'layout': (0.33, 0.37, 0.43),       # Slate blue-grey
    'camera_anim': (0.24, 0.44, 0.58),  # Cinematic cobalt cyan
    'lighting': (0.58, 0.46, 0.22),     # Warm golden amber
    'shading': (0.46, 0.34, 0.52),      # Muted plum violet
    'render': (0.22, 0.46, 0.44),       # Deep spruce teal
    'comp': (0.54, 0.32, 0.32),         # Muted terracotta crimson
    'batch': (0.28, 0.30, 0.34),        # Neutral graphite
    'preview': (0.36, 0.38, 0.42),      # Neutral cool grey (NOT green)
    'extras': (0.36, 0.38, 0.42),       # Studio neutral grey
}


def color(key):
    resource, role = _RESOURCES.get(key, _RESOURCES['layout'])
    try:
        import hou
        if hasattr(hou, 'ui') and hasattr(hou.ui, 'colorFromName'):
            return tuple(hou.ui.colorFromName(resource).rgb())
    except Exception:
        pass
    try:
        from PySide6 import QtGui, QtWidgets
        app = QtWidgets.QApplication.instance()
        palette = app.palette() if app else QtGui.QPalette()
        qcolor = palette.color(getattr(QtGui.QPalette.ColorRole, role))
        return qcolor.redF(), qcolor.greenF(), qcolor.blueF()
    except ImportError:
        return _HARMONIZED.get(key, (0.36, 0.38, 0.42))


def frame_color(key):
    """Harmonized studio palette for network boxes and graph frames."""
    return _HARMONIZED.get(key, color(key))


def contrast_text(rgb):
    """Choose black or white using the higher sRGB contrast ratio."""
    linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in rgb]
    luminance = sum(c * w for c, w in zip(linear, (.2126, .7152, .0722)))
    return (0., 0., 0.) if (luminance + .05) / .05 >= 1.05 / (luminance + .05) else (1., 1., 1.)


def sync_project(root):
    """Refresh only managed frame/label colors; never move or recook a node."""
    import hou
    from . import houdini as h
    try:
        network = h.network(root)
        prefix = root.name() + '__' if h.is_flat(root) else ''
        names = {
            **{'box_' + key: key for key in _RESOURCES},
            'box_base_layout': 'layout',
            'box_base_shading': 'shading',
            'box_base_lighting': 'lighting',
            'box_characters': 'camera_anim',
            'box_preview': 'preview'
        }
        for name, key in names.items():
            frame = network.findNetworkBox(prefix + name)
            if frame is not None:
                frame.setColor(hou.Color(frame_color(key)))
            label = network.findStickyNote(prefix + name + '__label')
            if label is not None:
                label.setTextColor(hou.Color(frame_color(key)))
        name = root.userData('soulshot.obj_box')
        obj = hou.node('/obj') if hou.node else None
        if name and obj is not None:
            frame = obj.findNetworkBox(name)
            if frame is not None:
                frame.setColor(hou.Color(frame_color('camera_anim')))
        extras_name = root.userData('soulshot.obj_extras_box')
        if extras_name and obj is not None:
            frame_extras = obj.findNetworkBox(extras_name)
            if frame_extras is not None:
                frame_extras.setColor(hou.Color(frame_color('extras')))
    except getattr(hou, 'ObjectWasDeleted', RuntimeError):
        return
