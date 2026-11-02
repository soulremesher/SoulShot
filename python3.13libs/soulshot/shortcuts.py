"""Network-only radial shortcut. No polling and no changes to Houdini keymaps."""
from PySide6 import QtCore, QtGui, QtWidgets
import hou

SHORTCUT = 'Shift+Q'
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
        shot = project.shot(project.active)
        from .pipeline import SECTIONS, navigation_role
        roles = [navigation_role(s.key) for s in SECTIONS]
        popup = NavigationPie([s.label for s in SECTIONS]+['Organize'],hou.qt.mainWindow())
        popup.show_at(QtGui.QCursor.pos())
        if popup.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        if popup.selected == 7:
            with hou.undos.group('Organize Soul Shot'):
                h.refresh_project_structure(root)
        else:
            role = roles[popup.selected]
            focus_node(h.tagged(root, role + shot.id if role.endswith(':') else role),preview=True)
    except Exception as exc:
        hou.ui.displayMessage('Soul Shot: ' + str(exc))


class NetworkShortcut(QtCore.QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.pending = False

    def eventFilter(self, receiver, event):
        if event.type()==QtCore.QEvent.Type.MouseButtonPress:
            try:
                from .viewers import remember_context
                remember_context(hou.ui.paneTabUnderCursor())
            except Exception:pass  # Never interfere with clicks or require initialization.
            return False
        if event.type() not in (QtCore.QEvent.Type.ShortcutOverride, QtCore.QEvent.Type.KeyPress):
            return False
        if event.key() != QtCore.Qt.Key.Key_Q or event.modifiers() != QtCore.Qt.KeyboardModifier.ShiftModifier:
            return False
        app = QtWidgets.QApplication.instance()
        if app.activeModalWidget() or app.activePopupWidget():
            return False
        widget = app.focusWidget()
        while widget is not None:
            if isinstance(widget,(QtWidgets.QLineEdit, QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit,
                                  QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)):
                return False
            # The panel has its own widget-scoped shortcut.
            if widget.property('soulshot_panel'):
                return False
            widget = widget.parentWidget()
        try:
            pane = hou.ui.paneTabUnderCursor()
            if pane is None or pane.type() != hou.paneTabType.NetworkEditor:
                return False
            # Resolve live custom overrides, scoped to the network hierarchy.
            if hou.hotkeys.findConflicts('h.pane.wsheet', 'h.pane.wsheet.home', SHORTCUT):
                return False
            from . import houdini as h
            if h.scene_root() is None:
                return False
        except Exception:
            return False
        event.accept()
        if event.type() == QtCore.QEvent.Type.KeyPress and not event.isAutoRepeat() and not self.pending:
            self.pending = True
            QtCore.QTimer.singleShot(0, self.open)
        return True

    def open(self):
        try:
            open_navigation()
        finally:
            self.pending = False


def install():
    global _filter
    app = QtWidgets.QApplication.instance()
    if app is not None and _filter is None:
        _filter = NetworkShortcut(app)
        app.installEventFilter(_filter)
