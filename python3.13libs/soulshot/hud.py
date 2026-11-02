"""Subtle viewport HUD overlay for multishot information."""
import hou
from PySide6 import QtCore, QtGui, QtWidgets
from . import houdini as h, status as workflow
from .theme import color as theme_color

_overlays = {}
_playbar_cb_registered = False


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
        )
        self.setFont(QtGui.QFont("Segoe UI", 9))
        self._pill_rect = QtCore.QRectF()
        self._cached_width = 320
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

        h.subscribe(self)
        self.refresh()

    def _on_parent_destroyed(self):
        try:
            h.unsubscribe(self)
        except Exception:
            pass
        self.close()
        self.deleteLater()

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
        elif t == QtCore.QEvent.Type.WindowStateChange:
            if hasattr(watched, 'isMinimized') and watched.isMinimized():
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
        if top is not None and (not top.isVisible() or top.isMinimized()):
            self.hide()
            return
        pw = parent.width()
        ph = parent.height()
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

            curr_frame = int(round(hou.frame())) if hasattr(hou, 'frame') else shot.start
            start_f = shot.start
            end_f = shot.end
            duration = max(1, shot.duration)
            local_f = max(1, min(duration, curr_frame - start_f + 1))
            
            cam_name = 'No Cam'
            if shot.obj_camera:
                cam_name = shot.obj_camera.split('/')[-1]
            elif shot.camera:
                cam_name = shot.camera.split('/')[-1]

            status_str = shot.status or 'Pending'

            self._data = {
                'shot_name': shot.name,
                'status': status_str,
                'status_color': _status_color(status_str),
                'range': f"{start_f}–{end_f}",
                'duration': f"{duration}f",
                'frame': f"F {curr_frame}",
                'local': f"({local_f}/{duration})",
                'cam': cam_name
            }

            # Measure text width
            fm = self.fontMetrics()
            dot_space = 14
            status_w = fm.horizontalAdvance(status_str) + 12
            shot_w = fm.horizontalAdvance(shot.name) + 4
            range_w = fm.horizontalAdvance(f"{start_f}–{end_f} ({duration}f)") + 4
            frame_w = fm.horizontalAdvance(f"F {curr_frame} ({local_f}/{duration})") + 4
            cam_w = fm.horizontalAdvance(f"Cam: {cam_name}") + 4
            separators = 4 * 16

            total_w = 20 + dot_space + status_w + shot_w + range_w + frame_w + cam_w + separators + 20
            self._cached_width = max(260, total_w)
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
        painter.setBrush(QtGui.QColor(18, 20, 24, 210))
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

        # Range
        painter.setFont(self.font())
        painter.setPen(QtGui.QColor(185, 190, 200))
        range_str = f"{self._data['range']} ({self._data['duration']})"
        painter.drawText(QtCore.QPointF(x, y_text), range_str)
        x += fm.horizontalAdvance(range_str) + 10

        x = draw_sep(x)

        # Current frame + local frame
        frame_str = f"{self._data['frame']} {self._data['local']}"
        painter.setPen(QtGui.QColor(220, 225, 235))
        painter.drawText(QtCore.QPointF(x, y_text), frame_str)
        x += fm.horizontalAdvance(frame_str) + 10

        x = draw_sep(x)

        # Cam
        cam_str = f"Cam: {self._data['cam']}"
        painter.setPen(QtGui.QColor(170, 180, 195))
        painter.drawText(QtCore.QPointF(x, y_text), cam_str)

    def closeEvent(self, event):
        try:
            h.unsubscribe(self)
        except Exception:
            pass
        super().closeEvent(event)


def _on_playbar_event(*args, **kwargs):
    if _overlays:
        for overlay in list(_overlays.values()):
            try:
                overlay.refresh()
            except Exception:
                pass


def install():
    """Install HUD overlay on active SceneViewer pane tabs."""
    global _playbar_cb_registered
    if not hasattr(hou, 'isUIAvailable') or not hou.isUIAvailable():
        return
    try:
        viewers = [p for p in hou.ui.paneTabs() if p.type() == hou.paneTabType.SceneViewer]
        for pane in viewers:
            key = pane.name()
            existing = _overlays.get(key)
            if existing is not None:
                try:
                    if existing.parentWidget() is not None:
                        existing.refresh()
                        continue
                except RuntimeError:
                    pass
            qt_win = getattr(pane, 'qtWindow', lambda: None)()
            if qt_win is not None:
                hud = ViewportHUD(pane, qt_win)
                _overlays[key] = hud

        if not _playbar_cb_registered and hasattr(hou, 'playbar') and hasattr(hou.playbar, 'addEventCallback'):
            try:
                hou.playbar.addEventCallback(_on_playbar_event)
                _playbar_cb_registered = True
            except Exception:
                pass
    except Exception:
        pass


def uninstall():
    global _playbar_cb_registered
    if _playbar_cb_registered and hasattr(hou, 'playbar') and hasattr(hou.playbar, 'removeEventCallback'):
        try:
            hou.playbar.removeEventCallback(_on_playbar_event)
        except Exception:
            pass
        _playbar_cb_registered = False
    for hud in list(_overlays.values()):
        try:
            hud.close()
            hud.deleteLater()
        except Exception:
            pass
    _overlays.clear()
