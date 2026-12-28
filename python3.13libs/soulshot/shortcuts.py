"""Viewport and network editor shortcuts for Soul Shot wheels."""
from PySide6 import QtCore, QtGui, QtWidgets
import hou

NAV_SHORTCUT = 'Alt+Q'
SHOT_SHORTCUT = 'Alt+W'
CONTEXT_SHORTCUT = 'Alt+E'
_filter = None


def open_navigation():
    from . import houdini as h, ui_style
    from .radial import NavigationPie
    from .ui import focus_node
    try:
        from .hud import install as install_hud
        install_hud()
    except Exception:
        pass
    try:
        root = h.scene_root()
        if root is None:
            return
        project = h._read(root)
        shot = project.find_shot(project.active) if project.active else None
        if shot is None and project.shots:
            shot = project.shots[0]
        from .pipeline import SECTIONS, navigation_role
        nav_sections = [s for s in SECTIONS if s.key != 'batch']
        roles = [navigation_role(s.key) for s in nav_sections]
        main_win = getattr(getattr(hou, 'qt', None), 'mainWindow', lambda: None)()
        with ui_style.modal(NavigationPie([s.label for s in nav_sections] + ['Organize'], main_win, title='Navigate')) as popup:
            popup.show_at(QtGui.QCursor.pos())
            if popup.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
            selected = popup.selected
        if selected == len(nav_sections):
            with hou.undos.group('Organize SoulShot'):
                h.refresh_project_structure(root)
                from . import obj_workspace
                obj_workspace.organize(root, reconcile_cameras=False)
        elif 0 <= selected < len(roles):
            role = roles[selected]
            if shot:
                focus_node(h.tagged(root, role + shot.id if role.endswith(':') else role), preview=True)
            elif hasattr(hou, 'ui') and hasattr(hou.ui, 'setStatusMessage'):
                hou.ui.setStatusMessage('SoulShot: add a shot before navigating to a section.')
    except Exception as exc:
        if hasattr(hou, 'ui') and hasattr(hou.ui, 'displayMessage'):
            hou.ui.displayMessage('SoulShot: ' + str(exc))


def open_shot_wheel():
    from . import houdini as h, ui_style
    from .radial import NavigationPie
    try:
        from .hud import install as install_hud
        install_hud()
    except Exception:
        pass
    try:
        root = h.scene_root()
        if root is None:
            return
        project = h.load(root)
        shot = project.find_shot(project.active) if (project.shots and project.active) else None
        if shot is None and project.shots:
            shot = project.shots[0]
        if not shot:
            slices = [
                ('Add Shot', 'add'),
            ]
            title = project.name
        else:
            slices = [
                ('Look Through Camera', 'camera'),
                ('Next Shot', 'next'),
                ('Add Shot', 'add'),
                ('Edit Current Shot', 'edit'),
                ('Prev Shot', 'prev'),
            ]
            title = shot.name
        labels = [s[0] for s in slices]
        icons = [s[1] for s in slices]
        main_win = getattr(getattr(hou, 'qt', None), 'mainWindow', lambda: None)()
        with ui_style.modal(NavigationPie(labels, main_win, title=title, subtext='Shot Control', icons=icons)) as popup:
            popup.show_at(QtGui.QCursor.pos())
            if popup.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
            choice = popup.selected
        if choice < 0 or choice >= len(slices):
            return
        action = slices[choice][0]
        if action == 'Look Through Camera':
            if shot:
                if project.active != shot.id:
                    h.activate(root, shot.id)
                else:
                    h.focus_shot_camera(root, shot)
        elif action == 'Next Shot':
            h.step_shot(root, 1)
        elif action == 'Add Shot':
            from .model import Shot, next_shot_name, slug
            from .ui import ShotDialog
            new_shot = Shot(name=next_shot_name(project.shots), start=project.start)
            with ui_style.modal(ShotDialog(main_win, root, new_shot, is_new=True)) as dialog:
                if dialog.exec():
                    value = dialog.value()
                    value.key = slug(value.name)
                    h.add_shot(root, value)
        elif action == 'Edit Current Shot':
            if shot:
                from .ui import ShotDialog
                with ui_style.modal(ShotDialog(main_win, root, shot)) as dialog:
                    if dialog.exec():
                        h.update_shot(root, dialog.value())
        elif action == 'Prev Shot':
            h.step_shot(root, -1)
    except Exception as exc:
        if hasattr(hou, 'ui') and hasattr(hou.ui, 'displayMessage'):
            hou.ui.displayMessage('SoulShot: ' + str(exc))


def open_context_wheel():
    """Alt+E Wheel for switching network contexts (OBJ, Stage, Batch TOP net)."""
    from . import houdini as h, ui_style
    from .radial import NavigationPie
    try:
        from .hud import install as install_hud
        install_hud()
    except Exception:
        pass
    try:
        root = h.scene_root()
        if root is None:
            return
        slices = [
            ('OBJ', 'obj'),
            ('Stage', 'stage'),
            ('Batch', 'batch'),
        ]
        labels = [s[0] for s in slices]
        icons = [s[1] for s in slices]
        main_win = getattr(getattr(hou, 'qt', None), 'mainWindow', lambda: None)()
        with ui_style.modal(NavigationPie(labels, main_win, title='Context', subtext='Network', icons=icons)) as popup:
            popup.show_at(QtGui.QCursor.pos())
            if popup.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
            choice = popup.selected
        if choice < 0 or choice >= len(slices):
            return
        action = slices[choice][0]
        from . import viewers
        target_parent = None
        if action == 'OBJ':
            target_parent = getattr(hou, 'node', lambda p: None)('/obj')
        elif action == 'Stage':
            try:
                target_parent = root.parent() if (root is not None and hasattr(root, 'parent') and root.parent() is not None and root.parent().path() != '/') else (getattr(hou, 'node', lambda p: None)('/stage') or root)
            except Exception:
                target_parent = getattr(hou, 'node', lambda p: None)('/stage')
        editor = viewers._pick_network_editor(target_parent)
        hovered_tab = getattr(hou.ui, 'paneTabUnderCursor', lambda: None)() if hasattr(hou, 'ui') else None
        view_type = getattr(getattr(hou, 'paneTabType', None), 'SceneViewer', None)
        if action in ('OBJ', 'Stage'):
            if editor is not None and target_parent is not None:
                try:
                    editor.setIsCurrentTab()
                    editor.setPwd(target_parent)
                    viewers.remember_context(editor)
                except Exception:
                    pass
            if view_type is not None and target_parent is not None and hasattr(hou, 'ui'):
                viewers_list = [p for p in getattr(hou.ui, 'paneTabs', lambda: [])()
                                if getattr(p, 'type', lambda: None)() == view_type and getattr(p, 'isCurrentTab', lambda: False)()]
                target_viewer = hovered_tab if hovered_tab in viewers_list else (viewers_list[0] if len(viewers_list) == 1 else None)
                if target_viewer is not None and hasattr(target_viewer, 'setPwd'):
                    try:
                        target_viewer.setPwd(target_parent)
                    except Exception:
                        pass
        elif action == 'Batch':
            from . import graph
            all_shots = graph.optional(root, 'all_shots')
            topnet = graph.optional(root, 'topnet') or (all_shots.parent() if (all_shots is not None and hasattr(all_shots, 'parent')) else None)
            if editor is not None and topnet is not None:
                try:
                    editor.setIsCurrentTab()
                    editor.setPwd(topnet)
                    viewers.remember_context(editor)
                except Exception:
                    pass
                if all_shots is not None and hasattr(all_shots, 'position'):
                    try:
                        viewers._center_editor(editor, all_shots.position(), radius=(10, 8))
                    except Exception:
                        pass
    except Exception as exc:
        if hasattr(hou, 'ui') and hasattr(hou.ui, 'displayMessage'):
            hou.ui.displayMessage('SoulShot: ' + str(exc))


class NetworkShortcut(QtCore.QObject):
    _MOUSE_PRESS = QtCore.QEvent.Type.MouseButtonPress
    _SHORTCUT_OVERRIDE = QtCore.QEvent.Type.ShortcutOverride
    _KEY_PRESS = QtCore.QEvent.Type.KeyPress
    _ALT_MOD = QtCore.Qt.KeyboardModifier.AltModifier
    _KEYS = (QtCore.Qt.Key.Key_Q, QtCore.Qt.Key.Key_W, QtCore.Qt.Key.Key_E)

    def __init__(self, parent):
        super().__init__(parent)
        self.pending_nav = False
        self.pending_shot = False
        self.pending_context = False
        self._last_press_t = 0.0

    def eventFilter(self, receiver, event):
        etype = event.type()
        if etype == self._MOUSE_PRESS:
            import time
            now = time.monotonic()
            if now - self._last_press_t < 0.025:
                return False
            self._last_press_t = now
            try:
                from . import houdini as h
                if h.has_project_cached():
                    from .viewers import remember_context
                    remember_context(hou.ui.paneTabUnderCursor())
            except Exception:
                pass  # Never interfere with clicks or require initialization.
            return False
        if etype != self._SHORTCUT_OVERRIDE and etype != self._KEY_PRESS:
            return False
        if event.modifiers() != self._ALT_MOD:
            return False
        key = event.key()
        if key not in self._KEYS:
            return False
        is_q = (key == QtCore.Qt.Key.Key_Q)
        is_w = (key == QtCore.Qt.Key.Key_W)
        is_e = (key == QtCore.Qt.Key.Key_E)
        app = QtWidgets.QApplication.instance()
        if app.activeModalWidget() or app.activePopupWidget():
            return False
        widget = app.focusWidget()
        while widget is not None:
            if isinstance(widget, (QtWidgets.QLineEdit, QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit,
                                  QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)):
                return False
            # The panel has its own widget-scoped shortcut.
            if widget.property('soulshot_panel'):
                return False
            widget = widget.parentWidget()
        try:
            pane = hou.ui.paneTabUnderCursor()
            allowed = (hou.paneTabType.NetworkEditor, getattr(hou.paneTabType, 'SceneViewer', None))
            if pane is None or pane.type() not in allowed:
                return False
            from . import houdini as h
            if h.scene_root() is None:
                return False
        except Exception:
            return False
        event.accept()
        if etype == self._KEY_PRESS and not event.isAutoRepeat():
            if is_q and not self.pending_nav:
                self.pending_nav = True
                QtCore.QTimer.singleShot(0, self.open_nav)
            elif is_w and not self.pending_shot:
                self.pending_shot = True
                QtCore.QTimer.singleShot(0, self.open_shot)
            elif is_e and not self.pending_context:
                self.pending_context = True
                QtCore.QTimer.singleShot(0, self.open_context)
        return True

    def open_nav(self):
        try:
            open_navigation()
        finally:
            self.pending_nav = False

    def open_shot(self):
        try:
            open_shot_wheel()
        finally:
            self.pending_shot = False

    def open_context(self):
        try:
            open_context_wheel()
        finally:
            self.pending_context = False


_APP_PROP = '_soulshot_shortcut_filter'


def uninstall():
    global _filter
    from shiboken6 import isValid
    app = QtWidgets.QApplication.instance()
    if app is not None:
        existing = app.property(_APP_PROP)
        if existing is not None and isValid(existing):
            try:
                app.removeEventFilter(existing)
                existing.deleteLater()
            except Exception:
                pass
        app.setProperty(_APP_PROP, None)
    if _filter is not None and isValid(_filter):
        try:
            _filter.deleteLater()
        except Exception:
            pass
    _filter = None


def install():
    global _filter
    from shiboken6 import isValid
    app = QtWidgets.QApplication.instance()
    if app is None:
        return
    existing = app.property(_APP_PROP)
    if existing is not None and isValid(existing):
        if _filter is not existing:
            app.removeEventFilter(existing)
            existing.deleteLater()
        else:
            return
    if _filter is None or not isValid(_filter):
        _filter = NetworkShortcut(app)
        app.installEventFilter(_filter)
        app.setProperty(_APP_PROP, _filter)
