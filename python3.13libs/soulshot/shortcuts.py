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
        root = h.scene_root()
        if root is None:
            return
        project = h.load(root)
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
                obj_workspace.organize(root)
        elif 0 <= selected < len(roles):
            role = roles[selected]
            if shot:
                focus_node(h.tagged(root, role + shot.id if role.endswith(':') else role), preview=True)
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
        net_type = getattr(getattr(hou, 'paneTabType', None), 'NetworkEditor', None)
        editors = [p for p in getattr(hou.ui, 'paneTabs', lambda: [])() if net_type is not None and getattr(p, 'type', lambda: None)() == net_type] if hasattr(hou, 'ui') else []
        editor = next((p for p in editors if getattr(p, 'isCurrentTab', lambda: False)()), (editors[0] if editors else None))
        if action == 'OBJ':
            obj_node = getattr(hou, 'node', lambda p: None)('/obj')
            if editor is not None and obj_node is not None:
                try:
                    editor.setIsCurrentTab()
                    editor.setPwd(obj_node)
                except Exception:
                    pass
            view_type = getattr(getattr(hou, 'paneTabType', None), 'SceneViewer', None)
            viewers = [p for p in getattr(hou.ui, 'paneTabs', lambda: [])() if view_type is not None and getattr(p, 'type', lambda: None)() == view_type and getattr(p, 'isCurrentTab', lambda: False)()]
            for v in viewers:
                if hasattr(v, 'setPwd') and obj_node is not None:
                    try:
                        v.setPwd(obj_node)
                    except Exception:
                        pass
        elif action == 'Stage':
            try:
                stage_node = root.parent() if (root is not None and hasattr(root, 'parent') and root.parent() is not None and root.parent().path() != '/') else (getattr(hou, 'node', lambda p: None)('/stage') or root)
            except Exception:
                stage_node = getattr(hou, 'node', lambda p: None)('/stage')
            if editor is not None and stage_node is not None:
                try:
                    editor.setIsCurrentTab()
                    editor.setPwd(stage_node)
                except Exception:
                    pass
            view_type = getattr(getattr(hou, 'paneTabType', None), 'SceneViewer', None)
            viewers = [p for p in getattr(hou.ui, 'paneTabs', lambda: [])() if view_type is not None and getattr(p, 'type', lambda: None)() == view_type and getattr(p, 'isCurrentTab', lambda: False)()]
            for v in viewers:
                if hasattr(v, 'setPwd') and stage_node is not None:
                    try:
                        v.setPwd(stage_node)
                    except Exception:
                        pass
        elif action == 'Batch':
            from . import graph
            topnet = graph.optional(root, 'topnet')
            if topnet is None:
                try:
                    topnet = h.tagged(root, 'topnet')
                except Exception:
                    pass
            all_shots = None
            try:
                all_shots = h.tagged(root, 'all_shots')
            except Exception:
                pass
            if all_shots is None:
                all_shots = graph.optional(root, 'all_shots')
            if topnet is None and all_shots is not None and hasattr(all_shots, 'parent'):
                topnet = all_shots.parent()

            target_container = topnet if topnet is not None else (all_shots.parent() if (all_shots and hasattr(all_shots, 'parent')) else all_shots)
            if editor is not None and target_container is not None:
                try:
                    editor.setIsCurrentTab()
                    editor.setPwd(target_container)
                except Exception:
                    pass
                frame_target = all_shots or target_container
                if hasattr(frame_target, 'position'):
                    try:
                        from .viewers import _center_editor
                        _center_editor(editor, frame_target.position(), radius=(10, 8))
                    except Exception:
                        pass
    except Exception as exc:
        if hasattr(hou, 'ui') and hasattr(hou.ui, 'displayMessage'):
            hou.ui.displayMessage('SoulShot: ' + str(exc))


class NetworkShortcut(QtCore.QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.pending_nav = False
        self.pending_shot = False
        self.pending_context = False
        self._last_press_t = 0.0

    def eventFilter(self, receiver, event):
        if event.type() == QtCore.QEvent.Type.MouseButtonPress:
            if not (isinstance(receiver, QtWidgets.QWidget) and receiver.isWindow()):
                return False
            import time
            now = time.monotonic()
            if now - self._last_press_t < 0.025:
                return False
            self._last_press_t = now
            try:
                from . import houdini as h
                if h.scene_root() is not None:
                    from .viewers import remember_context
                    remember_context(hou.ui.paneTabUnderCursor())
            except Exception:
                pass  # Never interfere with clicks or require initialization.
            return False
        if event.type() not in (QtCore.QEvent.Type.ShortcutOverride, QtCore.QEvent.Type.KeyPress):
            return False
        if event.modifiers() != QtCore.Qt.KeyboardModifier.AltModifier:
            return False
        is_q = (event.key() == QtCore.Qt.Key.Key_Q)
        is_w = (event.key() == QtCore.Qt.Key.Key_W)
        is_e = (event.key() == QtCore.Qt.Key.Key_E)
        if not (is_q or is_w or is_e):
            return False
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
        if event.type() == QtCore.QEvent.Type.KeyPress and not event.isAutoRepeat():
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


def install():
    global _filter
    from shiboken6 import isValid
    app = QtWidgets.QApplication.instance()
    if app is not None and (_filter is None or not isValid(_filter)):
        _filter = NetworkShortcut(app)
        app.installEventFilter(_filter)
