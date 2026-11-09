"""Subtle in-viewport HUD overlay for multishot information."""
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
    """Subtle transparent overlay displaying active shot info inside the 3D viewport."""

    def __init__(self, scene_viewer, parent_widget):
        super().__init__(parent_widget)
        self.scene_viewer = scene_viewer
        self.setObjectName("SoulShotViewportHUD")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NoSystemBackground, True)
        # Regular child widget inside the SceneViewer pane tab; never float as an OS top-level window.
        self.setFont(QtGui.QFont("Segoe UI", 9))
        self._cached_width = 300
        self._cached_height = 26
        self.setFixedHeight(26)
        self._data = None

        # Pre-cached styling pens, brushes, and fonts for zero-allocation paintEvent
        self._bold_font = QtGui.QFont(self.font())
        self._bold_font.setBold(True)
        self._pen_border = QtGui.QPen(QtGui.QColor(255, 255, 255, 28), 1.0)
        self._brush_bg = QtGui.QBrush(QtGui.QColor(17, 19, 24, 220))
        self._pen_status_text = QtGui.QPen(QtGui.QColor(200, 205, 215))
        self._pen_sep = QtGui.QPen(QtGui.QColor(255, 255, 255, 45))
        self._pen_shot_name = QtGui.QPen(QtGui.QColor(255, 255, 255))
        self._pen_range = QtGui.QPen(QtGui.QColor(180, 185, 195))
        self._pen_cam = QtGui.QPen(QtGui.QColor(160, 170, 185))

        # Track parent moves/resizes to stay positioned at bottom-center of the viewport
        parent_widget.installEventFilter(self)
        try:
            parent_widget.destroyed.connect(self._on_parent_destroyed)
        except Exception:
            pass

        # Watchdog timer to ensure visibility and position inside the viewport
        self._poll_timer = QtCore.QTimer(self)
        self._poll_timer.setInterval(1500)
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
            if self.isVisible():
                self.hide()

    def eventFilter(self, watched, event):
        t = event.type()
        if t in (QtCore.QEvent.Type.Move, QtCore.QEvent.Type.Resize):
            self._update_position()
        elif t == QtCore.QEvent.Type.Hide:
            self.hide()
        elif t == QtCore.QEvent.Type.Show:
            if self._data:
                self._update_position()
                self.show()
                self.raise_()
        return super().eventFilter(watched, event)

    def _update_position(self):
        parent = self.parentWidget()
        if parent is None:
            return
        if not parent.isVisible():
            if self.isVisible():
                self.hide()
            return
        pw = parent.width()
        ph = parent.height()
        if pw <= 0 or ph <= 0:
            return
        # Position centered at the bottom of the viewport (24px above bottom edge)
        local_x = max(10, (pw - self._cached_width) // 2)
        local_y = max(10, ph - self._cached_height - 24)
        g = self.geometry()
        if g.x() != local_x or g.y() != local_y or g.width() != self._cached_width or g.height() != self._cached_height:
            self.setGeometry(local_x, local_y, self._cached_width, self._cached_height)

    def refresh(self):
        try:
            root = h.scene_root()
            if root is None:
                self._data = None
                self.hide()
                return
            if h.scene_loading():
                return
            project = h._read(root)
            if not project.shots or not project.active:
                self._data = None
                self.hide()
                return
            shot = project.shot(project.active)
            if shot is None:
                self._data = None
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

            if self._data == new_data and self.isVisible():
                self._update_position()
                return

            self._data = new_data

            # Measure text width cleanly with font metrics
            fm = self.fontMetrics()
            dot_space = 14
            status_w = fm.horizontalAdvance(status_str) + 8
            shot_w = fm.horizontalAdvance(shot.name) + 6
            range_w = fm.horizontalAdvance(self._data['range']) + 6
            cam_w = fm.horizontalAdvance(self._data['cam']) + 6
            separators = 3 * 16

            total_w = 16 + dot_space + status_w + shot_w + range_w + cam_w + separators + 16
            self._cached_width = max(220, total_w)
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
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)

        rect = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        radius = rect.height() / 2.0

        # Background rounded pill with subtle studio border
        painter.setPen(self._pen_border)
        painter.setBrush(self._brush_bg)
        painter.drawRoundedRect(rect, radius, radius)

        fm = self.fontMetrics()
        y_text = rect.center().y() + fm.ascent() / 2.0 - 1
        x = 14.0

        # Status dot
        st_color = self._data['status_color']
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(st_color)
        painter.drawEllipse(QtCore.QPointF(x + 3.5, rect.center().y()), 3.5, 3.5)
        x += 13.0

        # Status text
        painter.setFont(self.font())
        painter.setPen(self._pen_status_text)
        st_text = self._data['status']
        painter.drawText(QtCore.QPointF(x, y_text), st_text)
        x += fm.horizontalAdvance(st_text) + 8.0

        # Separator dot
        def draw_sep(cur_x):
            painter.setPen(self._pen_sep)
            painter.drawText(QtCore.QPointF(cur_x, y_text), "·")
            return cur_x + 12.0

        x = draw_sep(x)

        # Shot name (bold white)
        painter.setFont(self._bold_font)
        painter.setPen(self._pen_shot_name)
        s_name = self._data['shot_name']
        painter.drawText(QtCore.QPointF(x, y_text), s_name)
        x += fm.horizontalAdvance(s_name) + 8.0

        x = draw_sep(x)

        # Range & Duration
        painter.setFont(self.font())
        painter.setPen(self._pen_range)
        range_str = self._data['range']
        painter.drawText(QtCore.QPointF(x, y_text), range_str)
        x += fm.horizontalAdvance(range_str) + 8.0

        x = draw_sep(x)

        # Camera
        cam_str = self._data['cam']
        painter.setPen(self._pen_cam)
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
    try:
        if h.scene_root() is None:
            uninstall()
            return
    except Exception:
        return
    install()
    for hud in list(_overlays.values()):
        try:
            hud.refresh()
        except Exception:
            pass


def start_keepalive():
    """Maintain an active HUD watchdog across Houdini pane/context transitions."""
    global _keepalive_timer
    try:
        if h.scene_root() is None:
            return
    except Exception:
        return
    if _keepalive_timer is None and hasattr(QtCore, 'QTimer'):
        try:
            _keepalive_timer = QtCore.QTimer()
            _keepalive_timer.setInterval(2000)
            _keepalive_timer.timeout.connect(install)
            _keepalive_timer.start()
        except Exception:
            pass


def install():
    """Install HUD overlay on active SceneViewer pane tabs when a project exists."""
    if not hasattr(hou, 'isUIAvailable') or not hou.isUIAvailable():
        return
    try:
        if h.scene_root() is None:
            uninstall()
            return
    except Exception:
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
