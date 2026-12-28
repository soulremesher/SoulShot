"""Subtle in-viewport HUD overlay for multishot information."""
import hou
from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import isValid
from . import houdini as h, status as workflow, ui_style
from .theme import color as theme_color

_overlays = {}
_keepalive_timer = None


def _status_color(status_text):
    if workflow.is_omitted(status_text):
        return QtGui.QColor(150, 150, 155)
    sec = workflow.SECTION.get(status_text, 'layout')
    rgb = theme_color(sec)
    return QtGui.QColor.fromRgbF(*rgb)


class ViewportHUD(QtWidgets.QWidget):
    """Subtle transparent overlay displaying active shot info inside the 3D viewport."""

    def __init__(self, scene_viewer, parent_widget):
        super().__init__(parent_widget)
        self.setObjectName("SoulShotViewportHUD")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        # Child widgets composite over their parent without top-level translucency flags,
        # avoiding native window surface rebuilds (white flash) on SceneViewer.qtWindow().
        self.setAutoFillBackground(False)
        self._base_font = ui_style.scaled_font(parent_widget.font(), 0.9)
        self.setFont(self._base_font)
        self._bold_font = QtGui.QFont(self._base_font)
        self._bold_font.setBold(True)
        self._pad_x = 14.0
        self._dot_w = 13.0
        self._sep_w = 12.0
        self._item_gap = 8.0
        self._cached_width = 300
        self._cached_height = max(24, self.fontMetrics().height() + 10)
        self._mask_size = None
        self._size_key = None
        self.setFixedHeight(self._cached_height)
        self._data = None

        ui_style.install(self, paint_only=True, track_sections=True).changed.connect(self._update_theme)
        self._update_theme()

        # Track parent moves/resizes to stay positioned at bottom-center of the viewport
        parent_widget.installEventFilter(self)
        try:
            parent_widget.destroyed.connect(self._on_parent_destroyed)
        except Exception:
            pass

        # Debounce parent resize/move so the pill never ghosts over the GL/VK viewport
        self._resize_timer = QtCore.QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._finish_resize)

        # Watchdog timer to ensure visibility and position inside the viewport
        self._poll_timer = QtCore.QTimer(self)
        self._poll_timer.setInterval(3000)
        self._poll_timer.timeout.connect(self._on_poll)
        self._poll_timer.start()

        h.subscribe(self)
        self.refresh()

    def _update_theme(self):
        if not isValid(self):
            return
        parent = self.parentWidget()
        if parent is not None and isValid(parent):
            self._base_font = ui_style.scaled_font(parent.font(), 0.9)
            self.setFont(self._base_font)
            self._bold_font = QtGui.QFont(self._base_font)
            self._bold_font.setBold(True)
            self._cached_height = max(24, self.fontMetrics().height() + 10)
            self.setFixedHeight(self._cached_height)
        c = ui_style.colors(self)
        bg = ui_style.mix(c['surface_canvas'], c['surface_panel'], 0.35)
        bg.setAlpha(255)
        ink = ui_style.readable(bg, c['text'])
        muted = ui_style.mix(bg, ink, 0.78)
        muted.setAlpha(255)
        subtle = ui_style.mix(bg, ink, 0.65)
        subtle.setAlpha(255)
        border = ui_style.mix(bg, ink, 0.22)
        border.setAlpha(255)
        sep = ui_style.mix(bg, ink, 0.35)
        sep.setAlpha(255)
        self._bg_color = bg
        self._border_color = border
        self._brush_bg = QtGui.QBrush(bg)
        self._pen_status_text = QtGui.QPen(muted)
        self._pen_sep = QtGui.QPen(sep)
        self._pen_shot_name = QtGui.QPen(ink)
        self._pen_range = QtGui.QPen(muted)
        self._pen_cam = QtGui.QPen(subtle)
        if self._data:
            self._data['status_color'] = ui_style.readable(bg, _status_color(self._data['status']), 3.0)
            self._recalculate_size()
        self._update_mask()
        self.update()

    def _cleanup_registry(self):
        for key in [k for k, v in list(_overlays.items()) if v is self or not isValid(v)]:
            _overlays.pop(key, None)

    def _on_parent_destroyed(self):
        try:
            if hasattr(self, '_resize_timer') and isValid(self._resize_timer) and self._resize_timer.isActive():
                self._resize_timer.stop()
            if hasattr(self, '_poll_timer') and isValid(self._poll_timer) and self._poll_timer.isActive():
                self._poll_timer.stop()
            h.unsubscribe(self)
        except Exception:
            pass
        self._cleanup_registry()
        if isValid(self):
            self.close()
            self.deleteLater()

    def _on_poll(self):
        if not isValid(self):
            return
        if hasattr(self, '_resize_timer') and isValid(self._resize_timer) and self._resize_timer.isActive():
            return
        parent = self.parentWidget()
        if parent is None or not isValid(parent):
            self._on_parent_destroyed()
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

    def _finish_resize(self):
        if not isValid(self) or self._data is None:
            return
        parent = self.parentWidget()
        if parent is None or not isValid(parent) or not parent.isVisible():
            return
        self._update_position()
        self.show()
        self.raise_()
        self.update()

    def eventFilter(self, watched, event):
        if not isValid(self):
            return False
        t = event.type()
        if t in (QtCore.QEvent.Type.Move, QtCore.QEvent.Type.Resize):
            if self.isVisible():
                old_rect = QtCore.QRect(self.geometry())
                self.hide()
                if watched is not None and isValid(watched):
                    watched.update(old_rect)
            if self._data is not None:
                self._resize_timer.start(110)
        elif t == QtCore.QEvent.Type.Hide:
            self.hide()
        elif t == QtCore.QEvent.Type.Show:
            if self._data:
                self._update_position()
                self.show()
                self.raise_()
        return super().eventFilter(watched, event)

    def _recalculate_size(self):
        if not self._data:
            return
        parent = self.parentWidget()
        parent_w = parent.width() if parent is not None and isValid(parent) else 0
        key = (
            self._data['status'],
            self._data['shot_name'],
            self._data['range'],
            self._data['cam'],
            self._base_font.toString(),
            parent_w,
        )
        if key == self._size_key and self.width() == self._cached_width:
            return
        self._size_key = key
        fm = self.fontMetrics()
        bfm = QtGui.QFontMetrics(self._bold_font)
        status_w = fm.horizontalAdvance(self._data['status']) + self._item_gap
        shot_w = bfm.horizontalAdvance(self._data['shot_name']) + self._item_gap
        range_w = fm.horizontalAdvance(self._data['range']) + self._item_gap
        cam_w = fm.horizontalAdvance(self._data['cam']) + 2
        total_w = round(self._pad_x * 2 + self._dot_w + status_w + shot_w + range_w + cam_w + 3 * self._sep_w)
        max_w = max(120, parent_w - 20) if parent_w > 40 else total_w
        self._cached_width = max(min(220, max_w), min(total_w, max_w))
        self.setFixedWidth(self._cached_width)
        self._update_mask()

    def _update_mask(self):
        if not isValid(self):
            return
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0 or (w, h) == self._mask_size:
            return
        self._mask_size = (w, h)
        bitmap = QtGui.QBitmap(w, h)
        bitmap.fill(QtCore.Qt.GlobalColor.color0)
        painter = QtGui.QPainter(bitmap)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtCore.Qt.GlobalColor.color1)
        radius = h / 2.0
        painter.drawRoundedRect(QtCore.QRectF(0.0, 0.0, float(w), float(h)), radius, radius)
        painter.end()
        self.setMask(bitmap)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_mask()

    def _update_position(self):
        if not isValid(self):
            return
        parent = self.parentWidget()
        if parent is None or not isValid(parent):
            return
        if not parent.isVisible():
            if self.isVisible():
                self.hide()
            return
        pw = parent.width()
        ph = parent.height()
        if pw <= 0 or ph <= 0:
            return
        self._recalculate_size()
        # Position centered at the bottom of the viewport (24px above bottom edge)
        local_x = max(10, (pw - self._cached_width) // 2)
        local_y = max(10, ph - self._cached_height - 24)
        g = self.geometry()
        if g.x() != local_x or g.y() != local_y or g.width() != self._cached_width or g.height() != self._cached_height:
            old_rect = QtCore.QRect(g) if self.isVisible() else None
            self.setGeometry(local_x, local_y, self._cached_width, self._cached_height)
            if old_rect is not None:
                parent.update(old_rect)

    def refresh(self):
        if not isValid(self):
            return
        try:
            root = h.scene_root()
            if root is None:
                self._data = None
                self.hide()
                return
            if h.scene_loading():
                return
            project = h._read(root)
            shot = project.find_shot(project.active) if (project.shots and project.active) else None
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
            bg = getattr(self, '_bg_color', ui_style.colors(self)['window'])

            # Static info only (no frame counter) to eliminate redraw lag
            new_data = {
                'shot_name': shot.name,
                'status': status_str,
                'status_color': ui_style.readable(bg, _status_color(status_str), 3.0),
                'range': f"{start_f}-{end_f} ({duration}f)",
                'cam': f"Cam: {cam_name}"
            }

            if self._data == new_data and self.isVisible():
                self._update_position()
                return

            self._data = new_data
            self._recalculate_size()
            self._update_position()
            self.show()
            self.raise_()
            self.update()
        except Exception:
            if not self._data:
                self.hide()

    def paintEvent(self, event):
        if not self._data or not isValid(self):
            return
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)

        # Fill edge-to-edge opaquely so no stale GPU/backing pixels bleed through the mask.
        painter.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), self._border_color)
        painter.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_SourceOver)
        inner = QtCore.QRectF(1.0, 1.0, max(0.0, self.width() - 2.0), max(0.0, self.height() - 2.0))
        inner_r = inner.height() / 2.0
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(self._brush_bg)
        painter.drawRoundedRect(inner, inner_r, inner_r)

        rect = QtCore.QRectF(0.0, 0.0, float(self.width()), float(self.height()))

        fm = self.fontMetrics()
        bfm = QtGui.QFontMetrics(self._bold_font)
        y_text = rect.center().y() + (fm.ascent() - fm.descent()) / 2.0
        x = self._pad_x
        max_right = rect.right() - self._pad_x

        # Status dot
        st_color = self._data['status_color']
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(st_color)
        painter.drawEllipse(QtCore.QPointF(x + 3.5, rect.center().y()), 3.5, 3.5)
        x += self._dot_w

        # Status text
        painter.setFont(self._base_font)
        painter.setPen(self._pen_status_text)
        st_text = self._data['status']
        painter.drawText(QtCore.QPointF(x, y_text), st_text)
        x += fm.horizontalAdvance(st_text) + self._item_gap

        def draw_sep(cur_x):
            painter.setFont(self._base_font)
            painter.setPen(self._pen_sep)
            painter.drawText(QtCore.QPointF(cur_x, y_text), "·")
            return cur_x + self._sep_w

        x = draw_sep(x)

        # Shot name (bold)
        painter.setFont(self._bold_font)
        painter.setPen(self._pen_shot_name)
        s_name = self._data['shot_name']
        avail_shot = max(0, int(max_right - x))
        s_name_drawn = bfm.elidedText(s_name, QtCore.Qt.TextElideMode.ElideRight, avail_shot)
        painter.drawText(QtCore.QPointF(x, y_text), s_name_drawn)
        x += bfm.horizontalAdvance(s_name_drawn) + self._item_gap

        if x + self._sep_w >= max_right:
            return
        x = draw_sep(x)

        # Range & Duration
        painter.setFont(self._base_font)
        painter.setPen(self._pen_range)
        range_str = fm.elidedText(self._data['range'], QtCore.Qt.TextElideMode.ElideRight, max(0, int(max_right - x)))
        painter.drawText(QtCore.QPointF(x, y_text), range_str)
        x += fm.horizontalAdvance(range_str) + self._item_gap

        if x + self._sep_w >= max_right:
            return
        x = draw_sep(x)

        # Camera
        cam_str = fm.elidedText(self._data['cam'], QtCore.Qt.TextElideMode.ElideRight, max(0, int(max_right - x)))
        painter.setPen(self._pen_cam)
        painter.drawText(QtCore.QPointF(x, y_text), cam_str)

    def closeEvent(self, event):
        try:
            parent = self.parentWidget()
            if parent is not None and isValid(parent):
                parent.removeEventFilter(self)
        except Exception:
            pass
        try:
            if hasattr(self, '_resize_timer') and isValid(self._resize_timer) and self._resize_timer.isActive():
                self._resize_timer.stop()
            if hasattr(self, '_poll_timer') and isValid(self._poll_timer) and self._poll_timer.isActive():
                self._poll_timer.stop()
            h.unsubscribe(self)
        except Exception:
            pass
        self._cleanup_registry()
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
            if isValid(hud):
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
    if (_keepalive_timer is None or not isValid(_keepalive_timer)) and hasattr(QtCore, 'QTimer'):
        try:
            app = QtWidgets.QApplication.instance()
            _keepalive_timer = QtCore.QTimer(app)
            _keepalive_timer.setInterval(5000)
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
            if qt_win is None or not isValid(qt_win):
                continue
            existing = _overlays.get(key)
            if existing is not None and isValid(existing):
                try:
                    if existing.parentWidget() is qt_win:
                        continue
                    existing.close()
                    existing.deleteLater()
                except Exception:
                    pass
            _overlays.pop(key, None)
            hud = ViewportHUD(pane, qt_win)
            _overlays[key] = hud

        for key in list(_overlays.keys()):
            existing = _overlays.get(key)
            if key not in active_keys or existing is None or not isValid(existing):
                if existing is not None and isValid(existing):
                    try:
                        existing.close()
                        existing.deleteLater()
                    except Exception:
                        pass
                _overlays.pop(key, None)
    except Exception:
        pass


def uninstall():
    global _keepalive_timer
    if _keepalive_timer is not None:
        try:
            if isValid(_keepalive_timer):
                _keepalive_timer.stop()
                _keepalive_timer.deleteLater()
        except Exception:
            pass
        _keepalive_timer = None
    for hud in list(_overlays.values()):
        try:
            if isValid(hud):
                hud.close()
                hud.deleteLater()
        except Exception:
            pass
    _overlays.clear()
