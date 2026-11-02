"""Viewport and network editor shortcuts for Soul Shot wheels."""
from PySide6 import QtCore, QtGui, QtWidgets
import hou

NAV_SHORTCUT = 'Alt+Q'
SHOT_SHORTCUT = 'Alt+W'
_filter = None


def open_navigation():
    from . import houdini as h
    from .radial import NavigationPie
    from .ui import focus_node
    try:
        root = h.scene_root()
        if root is None:
            return
        project = h.load(root)
        shot = project.shot(project.active) if project.active else project.shots[0]
        from .pipeline import SECTIONS, navigation_role
        roles = [navigation_role(s.key) for s in SECTIONS]
        main_win = getattr(getattr(hou, 'qt', None), 'mainWindow', lambda: None)()
        popup = NavigationPie([s.label for s in SECTIONS]+['Organize'], main_win, title='Navigate')
        popup.show_at(QtGui.QCursor.pos())
        if popup.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        if popup.selected == len(SECTIONS):
            with hou.undos.group('Organize Soul Shot'):
                h.refresh_project_structure(root)
        else:
            role = roles[popup.selected]
            focus_node(h.tagged(root, role + shot.id if role.endswith(':') else role), preview=True)
    except Exception as exc:
        if hasattr(hou, 'ui') and hasattr(hou.ui, 'displayMessage'):
            hou.ui.displayMessage('Soul Shot: ' + str(exc))


def open_shot_wheel():
    from . import houdini as h
    from .radial import NavigationPie
    try:
        root = h.scene_root()
        if root is None:
            return
        project = h.load(root)
        if not project.shots:
            return
        shot = project.shot(project.active) if project.active else project.shots[0]
        slices = [
            ('Look Through Camera', 'camera'),
            ('Next Shot', 'next'),
            ('Edit Current Shot', 'edit'),
            ('Prev Shot', 'prev'),
        ]
        labels = [s[0] for s in slices]
        icons = [s[1] for s in slices]
        main_win = getattr(getattr(hou, 'qt', None), 'mainWindow', lambda: None)()
        popup = NavigationPie(labels, main_win, title=shot.name, subtext='Shot Control', icons=icons)
        popup.show_at(QtGui.QCursor.pos())
        if popup.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        choice = popup.selected
        if choice == 0:  # Look Through Camera
            h.focus_shot_camera(root, shot)
        elif choice == 1:  # Next Shot
            h.step_shot(root, 1)
        elif choice == 2:  # Edit Current Shot
            from .ui import ShotDialog, ui_style
            with ui_style.modal(ShotDialog(main_win, root, shot)) as dialog:
                if dialog.exec():
                    h.update_shot(root, dialog.value())
        elif choice == 3:  # Prev Shot
            h.step_shot(root, -1)
    except Exception as exc:
        if hasattr(hou, 'ui') and hasattr(hou.ui, 'displayMessage'):
            hou.ui.displayMessage('Soul Shot: ' + str(exc))


class NetworkShortcut(QtCore.QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.pending_nav = False
        self.pending_shot = False

    def eventFilter(self, receiver, event):
        if event.type() == QtCore.QEvent.Type.MouseButtonPress:
            try:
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
        if not (is_q or is_w):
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


def install():
    global _filter
    app = QtWidgets.QApplication.instance()
    if app is not None and _filter is None:
        _filter = NetworkShortcut(app)
        app.installEventFilter(_filter)
