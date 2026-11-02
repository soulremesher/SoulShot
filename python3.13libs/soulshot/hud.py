"""Subtle viewport HUD overlay for multishot information."""
import hou
from PySide6 import QtCore, QtGui, QtWidgets
from . import houdini as h, status as workflow
from .theme import color as theme_color

_overlays = {}
_keepalive_timer = None


def _status_color(status_text):
    sec = workflow.SECTION.get(status_text, 'layout')
    rgb = theme_color(sec)
    return QtGui.QColor.fromRgbF(*rgb)


class ViewportHUD(QtWidgets.QWidget):
    """Subtle transparent overlay displaying active shot info in the 3D viewport."""

    def __init__(self, scene_viewer, parent_widget):
        super().__init__(parent_widget)
        self.scene_viewer = scene_viewer
        self.setObjectName("SoulShotViewportHUD")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowFlags(
            QtCore.Qt.WindowType.Tool
            | QtCore.Qt.WindowType.FramelessWindowHint
            | QtCore.Qt.WindowType.WindowDoesNotAcceptFocus
            | QtCore.Qt.WindowType.NoDropShadowWindowHint
            | QtCore.Qt.WindowType.WindowStaysOnTopHint
        )
        self.setFont(QtGui.QFont("Segoe UI", 9))
        self._pill_rect = QtCore.QRectF()
        self._cached_width = 300
        self._cached_height = 28
        self.setFixedHeight(28)
        self._data = None

        # Track parent and top-level window moves/resizes to stay positioned and visible
        parent_widget.installEventFilter(self)
        top_win = parent_widget.window()
        if top_win is not None and top_win is not parent_widget:
            top_win.installEventFilter(self)
        try:
            parent_widget.destroyed.connect(self._on_parent_destroyed)
        except Exception:
            pass

        # Lightweight keep-alive timer to ensure visibility across context switches (OBJ <-> LOPs)
        self._poll_timer = QtCore.QTimer(self)
        self._poll_timer.setInterval(300)
        self._poll_timer.timeout.connect(self._on_poll)
        self._poll_timer.start()

        h.subscribe(self)
        self.refresh()

    def _on_parent_destroyed(self):
        try:
            if hasattr(self, '_poll_timer') and self._poll_timer.isActive():
                self._poll_timer.stop()
            h.unsubscribe(self)
        except Exception:
            pass
        self.close()
        self.deleteLater()

    def _on_poll(self):
        parent = self.parentWidget()
        if parent is None:
            return
        top = parent.window()
        if top is not None and (not top.isVisible() or top.isMinimized() or (hasattr(top, 'isActiveWindow') and not top.isActiveWindow())):
            if self.isVisible():
                self.hide()
            return
        if not parent.isVisible():
            if self.isVisible():
                self.hide()
            return
        if self._data is not None:
            self._update_position()
            if not self.isVisible():
                self.show()
            self.raise_()
        else:
            self.refresh()

    def eventFilter(self, watched, event):
        t = event.type()
        if t in (QtCore.QEvent.Type.Move, QtCore.QEvent.Type.Resize):
            self._update_position()
        elif t == QtCore.QEvent.Type.Hide:
            top = self.parentWidget().window() if self.parentWidget() else None
            if top is not None and (not top.isVisible() or top.isMinimized() or (hasattr(top, 'isActiveWindow') and not top.isActiveWindow())):
                self.hide()
        elif t == QtCore.QEvent.Type.Show:
            if self._data:
                self._update_position()
                self.show()
                self.raise_()
        elif t == QtCore.QEvent.Type.WindowStateChange:
            if hasattr(watched, 'isMinimized') and watched.isMinimized():
                self.hide()
            elif self._data:
                self._update_position()
                self.show()
                self.raise_()
        elif t == QtCore.QEvent.Type.ActivationChange:
            if hasattr(watched, 'isActiveWindow') and not watched.isActiveWindow():
                self.hide()
            elif self._data:
                self._update_position()
                self.show()
                self.raise_()
        return super().eventFilter(watched, event)

    def _update_position(self):
        parent = self.parentWidget()
        if parent is None:
            return
        if not parent.isVisible():
            self.hide()
            return
        top = parent.window()
        if top is not None and (not top.isVisible() or top.isMinimized() or (hasattr(top, 'isActiveWindow') and not top.isActiveWindow())):
            self.hide()
            return
        pw = parent.width()
        ph = parent.height()
        if pw <= 0 or ph <= 0:
            return
        # Bottom placement: floating centered, 32 pixels above the bottom margin
        local_x = max(10, (pw - self._cached_width) // 2)
        local_y = max(10, ph - self._cached_height - 32)
        try:
            global_pt = parent.mapToGlobal(QtCore.QPoint(local_x, local_y))
            self.setGeometry(global_pt.x(), global_pt.y(), self._cached_width, self._cached_height)
        except Exception:
            self.setGeometry(local_x, local_y, self._cached_width, self._cached_height)
        self.raise_()

    def refresh(self):
        try:
            root = h.scene_root()
            if root is None:
                self.hide()
                return
            if h.scene_loading():
                return
            project = h._read(root)
            if not project.shots or not project.active:
                self.hide()
                return
            shot = project.shot(project.active)
            if shot is None:
                self.hide()
                return

            start_f = shot.start
            end_f = shot.end
            duration = max(1, shot.duration)

            cam_name = 'No Cam'
            if shot.obj_camera:
                cam_name = shot.obj_camera.split('/')[-1]
            elif shot.camera:
                cam_name = shot.camera.split('/')[-1]

            status_str = shot.status or 'Pending'

            # Static info only (no frame counter) to eliminate redraw lag
            new_data = {
                'shot_name': shot.name,
                'status': status_str,
                'status_color': _status_color(status_str),
                'range': f"{start_f}–{end_f} ({duration}f)",
                'cam': f"Cam: {cam_name}"
            }

            self._data = new_data

            # Measure text width
            fm = self.fontMetrics()
            dot_space = 14
            status_w = fm.horizontalAdvance(status_str) + 12
            shot_w = fm.horizontalAdvance(shot.name) + 6
            range_w = fm.horizontalAdvance(self._data['range']) + 6
            cam_w = fm.horizontalAdvance(self._data['cam']) + 6
            separators = 3 * 16

            total_w = 20 + dot_space + status_w + shot_w + range_w + cam_w + separators + 20
            self._cached_width = max(240, total_w)
            self.setFixedWidth(self._cached_width)
            self._update_position()
            self.show()
            self.raise_()
            self.update()
        except Exception:
            if not self._data:
                self.hide()

    def paintEvent(self, event):
        if not self._data:
            return
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)

        rect = QtCore.QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        radius = rect.height() / 2.0

        # Background pill
        painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 32), 1))
        painter.setBrush(QtGui.QColor(18, 20, 24, 215))
        painter.drawRoundedRect(rect, radius, radius)

        fm = self.fontMetrics()
        y_text = rect.center().y() + fm.ascent() / 2.0 - 2
        x = 16.0

        # Status dot
        st_color = self._data['status_color']
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(st_color)
        painter.drawEllipse(QtCore.QPointF(x + 4, rect.center().y()), 4, 4)
        x += 14

        # Status text
        painter.setFont(self.font())
        painter.setPen(QtGui.QColor(200, 205, 215))
        st_text = self._data['status']
        painter.drawText(QtCore.QPointF(x, y_text), st_text)
        x += fm.horizontalAdvance(st_text) + 10

        # Separator
        def draw_sep(cur_x):
            painter.setPen(QtGui.QColor(255, 255, 255, 45))
            painter.drawText(QtCore.QPointF(cur_x, y_text), "·")
            return cur_x + 12

        x = draw_sep(x)

        # Shot name (bold)
        bold_font = QtGui.QFont(self.font())
        bold_font.setBold(True)
        painter.setFont(bold_font)
        painter.setPen(QtGui.QColor(255, 255, 255))
        s_name = self._data['shot_name']
        painter.drawText(QtCore.QPointF(x, y_text), s_name)
        x += fm.horizontalAdvance(s_name) + 10

        x = draw_sep(x)

        # Range & Duration
        painter.setFont(self.font())
        painter.setPen(QtGui.QColor(185, 190, 200))
        range_str = self._data['range']
        painter.drawText(QtCore.QPointF(x, y_text), range_str)
        x += fm.horizontalAdvance(range_str) + 10

        x = draw_sep(x)

        # Cam
        cam_str = self._data['cam']
        painter.setPen(QtGui.QColor(170, 180, 195))
        painter.drawText(QtCore.QPointF(x, y_text), cam_str)

    def closeEvent(self, event):
        try:
            if hasattr(self, '_poll_timer') and self._poll_timer.isActive():
                self._poll_timer.stop()
            h.unsubscribe(self)
        except Exception:
            pass
        super().closeEvent(event)


def refresh_all():
    """Immediately refresh and maintain all active HUD overlays."""
    install()
    for hud in list(_overlays.values()):
        try:
            hud.refresh()
        except Exception:
            pass


def start_keepalive():
    """Maintain an active HUD watchdog across Houdini pane/context transitions."""
    global _keepalive_timer
    if _keepalive_timer is None and hasattr(QtCore, 'QTimer'):
        try:
            _keepalive_timer = QtCore.QTimer()
            _keepalive_timer.setInterval(400)
            _keepalive_timer.timeout.connect(install)
            _keepalive_timer.start()
        except Exception:
            pass


def install():
    """Install HUD overlay on active SceneViewer pane tabs."""
    if not hasattr(hou, 'isUIAvailable') or not hou.isUIAvailable():
        return
    start_keepalive()
    try:
        view_type = getattr(getattr(hou, 'paneTabType', None), 'SceneViewer', None)
        if view_type is None:
            return
        viewers = [p for p in getattr(hou.ui, 'paneTabs', lambda: [])() if getattr(p, 'type', lambda: None)() == view_type]
        active_keys = set()
        for pane in viewers:
            key = getattr(pane, 'name', lambda: None)()
            if not key:
                continue
            active_keys.add(key)
            qt_win = getattr(pane, 'qtWindow', lambda: None)()
            if qt_win is None:
                continue
            existing = _overlays.get(key)
            if existing is not None:
                try:
                    if existing.parentWidget() is qt_win:
                        existing.refresh()
                        continue
                    else:
                        existing.close()
                        existing.deleteLater()
                except Exception:
                    pass
            hud = ViewportHUD(pane, qt_win)
            _overlays[key] = hud

        for key in list(_overlays.keys()):
            if key not in active_keys:
                try:
                    _overlays[key].close()
                    _overlays[key].deleteLater()
                except Exception:
                    pass
                del _overlays[key]
    except Exception:
        pass


def uninstall():
    global _keepalive_timer
    if _keepalive_timer is not None:
        try:
            _keepalive_timer.stop()
        except Exception:
            pass
        _keepalive_timer = None
    for hud in list(_overlays.values()):
        try:
            hud.close()
            hud.deleteLater()
        except Exception:
            pass
    _overlays.clear()
