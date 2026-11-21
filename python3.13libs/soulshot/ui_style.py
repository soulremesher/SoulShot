"""Compact, palette-driven styling and live theme binding for all SoulShot UI."""
import html
from contextlib import contextmanager
import weakref
from PySide6 import QtCore, QtGui, QtWidgets
from . import theme


def scaled_font(font,factor):
    """Preserve Qt's pixel/point sizing mode, including Houdini pixel fonts."""
    result=QtGui.QFont(font)
    if font.pixelSize()>0:result.setPixelSize(max(1,round(font.pixelSize()*factor)))
    elif font.pointSizeF()>0:result.setPointSizeF(font.pointSizeF()*factor)
    return result


@contextmanager
def modal(dialog):
    """Keep values alive through commit, then release the parent-owned dialog."""
    try:yield dialog
    finally:
        if hasattr(dialog,'deleteLater'):dialog.deleteLater()


def escape_tooltip(text):
    """Format plain multiline text safely so QToolTip never parses tags as HTML."""
    if not text:return ''
    if '\n' in text or any(ch in text for ch in '<>&'):
        return '<p style="white-space:pre-wrap; margin:0;">'+html.escape(text)+'</p>'
    return text

def mix(first, second, amount):
    return QtGui.QColor.fromRgbF(*[a+(b-a)*amount for a,b in zip(
        (first.redF(),first.greenF(),first.blueF(),first.alphaF()),
        (second.redF(),second.greenF(),second.blueF(),second.alphaF()))])

def readable(background, preferred, minimum=4.5):
    def luminance(c):
        return sum((v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)*w
                   for v,w in zip((c.redF(),c.greenF(),c.blueF()),(.2126,.7152,.0722)))
    def ratio(a,b):
        lo,hi=sorted((luminance(a),luminance(b)))
        return (hi+.05)/(lo+.05)
    if ratio(background,preferred)>=minimum:return preferred
    # Contrast endpoints are computed, not fixed UI colors. Keep the source hue.
    h,s,_,a=preferred.getHsvF()
    ends=[QtGui.QColor.fromHsvF(max(h,0),s,v,a) for v in (0.,1.)]
    best=max(ends,key=lambda c:ratio(background,c))
    if ratio(background,best)<minimum:
        best=QtGui.QColor.fromRgbF(*theme.contrast_text(
            (background.redF(),background.greenF(),background.blueF())))
    return best

def _host_colors(widget):
    # Read the host palette; a local stylesheet must never become its own input.
    app=QtWidgets.QApplication.instance()
    palette=app.palette() if app else QtGui.QPalette()
    try:
        import hou
        main=getattr(getattr(hou,'qt',None),'mainWindow',lambda:None)()
        if main is not None:palette=main.palette()
    except Exception:pass
    role=QtGui.QPalette.ColorRole
    values={key:palette.color(getattr(role,name)) for key,name in {
        'window':'Window','base':'Base','text':'WindowText','field_text':'Text',
        'button':'Button','button_text':'ButtonText','accent':'Highlight',
        'selected_text':'HighlightedText','border':'Mid','muted':'PlaceholderText'}.items()}
    values['disabled']=palette.color(QtGui.QPalette.ColorGroup.Disabled,role.Text)
    values['surface']=mix(values['window'],values['text'],.045)
    values['hover']=mix(values['button'],values['text'],.08)
    values['danger']=QtGui.QColor.fromRgbF(*theme.color('comp'))
    return values

def colors(widget):
    """Paint-time reads reuse the closest live theme binding's snapshot."""
    current=widget
    while current is not None:
        binding=getattr(current,'_soulshot_theme',None)
        cached=getattr(binding,'palette_values',None)
        if cached is not None:return cached
        current=current.parentWidget()
    return _host_colors(widget)

def stylesheet(widget,c):
    unit=max(1.,widget.fontMetrics().height()/15.)
    p=lambda n:max(1,round(n*unit))
    v={k:q.name() for k,q in c.items()}
    v['primary_text']=readable(c['accent'],c['selected_text']).name()
    v['primary_pressed']=mix(c['accent'],c['window'],.15).name()
    v['danger_text']=readable(c['window'],c['danger']).name()
    v['danger_hover']=mix(c['button'],c['danger'],.14).name()
    return f'''
    QWidget[soulshotRoot="true"] {{ background-color: {v['window']}; color: {v['text']}; }}
    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QTabWidget::pane {{ border: none; }}
    QTabBar::tab {{ padding: {p(7)}px {p(11)}px; border: none;
        color: {v['muted']}; }}
    QTabBar::tab:selected {{ color: {v['text']}; background: {v['surface']};
        border-radius: {p(3)}px; }}
    QTabBar::tab:hover {{ color: {v['text']}; }}
    QGroupBox {{ border: 1px solid {v['border']}; border-radius: {p(5)}px;
        margin-top: {p(10)}px; padding-top: {p(8)}px; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: {p(10)}px;
        padding: 0 {p(4)}px; }}
    QWidget[soulshotSection="true"] {{ border: 1px solid {v['border']};
        border-radius: {p(5)}px; background-color: {v['window']}; }}
    QPushButton, QToolButton#soulshotEdit {{ padding: {p(5)}px {p(10)}px;
        border: 1px solid {v['border']}; border-radius: {p(4)}px;
        background-color: {v['button']}; color: {v['button_text']}; }}
    QPushButton[soulshotButton="compact"] {{ padding: {p(4)}px {p(6)}px; }}
    QPushButton:hover, QToolButton#soulshotEdit:hover {{ background-color: {v['hover']}; }}
    QPushButton:pressed, QToolButton#soulshotEdit:pressed {{ background-color: {v['surface']}; }}
    QPushButton[soulshotAction="primary"] {{ background-color: {v['accent']};
        color: {v['primary_text']}; border-color: {v['accent']}; }}
    QPushButton[soulshotAction="primary"]:hover {{ background-color: {mix(c['accent'],c['text'],.08).name()}; }}
    QPushButton[soulshotAction="primary"]:pressed {{ background-color: {v['primary_pressed']}; }}
    QPushButton[soulshotAction="primary"]:disabled {{ background-color: {v['surface']};
        color: {v['disabled']}; border-color: {v['border']}; }}
    QPushButton[soulshotAction="danger"] {{ color: {v['danger_text']}; }}
    QPushButton[soulshotAction="danger"]:hover {{ background-color: {v['danger_hover']};
        border-color: {v['danger_text']}; }}
    QPushButton[soulshotAction="danger"]:disabled {{ color: {v['disabled']};
        border-color: {v['border']}; background-color: {v['surface']}; }}
    QPushButton:disabled, QToolButton:disabled {{ color: {v['disabled']}; background-color: {v['surface']}; }}
    QPushButton:focus, QToolButton:focus {{ border-color: {v['accent']}; }}
    QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{ border: 1px solid {v['border']};
        border-radius: {p(3)}px; background-color: {v['base']};
        color: {v['field_text']}; padding: {p(3)}px; }}
    QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
        border-color: {v['accent']}; }}
    QLineEdit:disabled, QPlainTextEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
        color: {v['disabled']}; background-color: {v['surface']}; }}
    QLineEdit:read-only, QPlainTextEdit:read-only {{ background-color: {v['surface']};
        color: {v['muted']}; }}
    QTreeWidget, QTableWidget, QListWidget {{ border: 1px solid {v['border']};
        border-radius: {p(4)}px; background-color: {v['base']};
        alternate-background-color: {v['surface']}; color: {v['field_text']};
        selection-background-color: {v['accent']}; selection-color: {v['selected_text']}; }}
    QHeaderView::section {{ background-color: {v['surface']}; color: {v['text']};
        border: none; border-bottom: 1px solid {v['border']}; padding: {p(7)}px {p(8)}px; }}
    QLabel[soulshotText="secondary"] {{ color: {v['muted']}; }}
    QLabel[soulshotText="footer"] {{ color: {v['muted']}; padding-top: {p(8)}px; border: none; }}
    '''

def radial_colors(widget):
    """Neutral wheel surfaces share the host resolver, not section accents."""
    c=colors(widget)
    background=c['surface']
    return {'slice':background,'hub':mix(c['window'],c['base'],.65),
            'border':mix(background,c['text'],.18),
            'text':readable(background,c['text']),
            'hover':mix(background,c['text'],.06),
            'accent':c['accent'],'disabled':c['disabled']}

class ThemeBinding(QtCore.QObject):
    changed=QtCore.Signal()
    def __init__(self,widget,paint_only=False,track_sections=False):
        # QObject parenting can synchronously deliver virtual events in Houdini.
        self.applying=True;self.widget=widget;self.signature=None
        self.palette_values=None;self.track_sections=track_sections
        self.paint_only=paint_only
        super().__init__(widget)
        self.debounce=QtCore.QTimer(self);self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.refresh)
        self.timer=QtCore.QTimer(self);self.timer.setInterval(1500)
        self.timer.timeout.connect(self.refresh)
        if not paint_only:widget.setProperty('soulshotRoot',True)
        widget.installEventFilter(self)
        self.applying=False
        if widget.isVisible():self.timer.start()
        self.refresh(force=True)

    def eventFilter(self,watched,event):
        if getattr(self,'applying',True):return False
        if event.type()==QtCore.QEvent.Type.Hide:
            self.timer.stop();self.debounce.stop()
        elif event.type()==QtCore.QEvent.Type.Show:
            self.timer.start();self.debounce.start(0)
        elif event.type() in (QtCore.QEvent.Type.ApplicationPaletteChange,
                QtCore.QEvent.Type.PaletteChange,QtCore.QEvent.Type.StyleChange,
                QtCore.QEvent.Type.FontChange):
            if not self.debounce.isActive():self.debounce.start(0)
        return False

    def refresh(self,force=False):
        from shiboken6 import isValid
        if not isValid(self) or not isValid(self.widget):return
        if getattr(self,'applying',True):return
        if not force and not self.widget.isVisible():return
        c=_host_colors(self.widget)
        signature=(tuple((k,v.rgba()) for k,v in c.items()),
                   tuple((k,theme.color(k)) for k in theme._RESOURCES) if self.track_sections else (),self.widget.font().toString())
        if signature==self.signature:return
        self.signature=signature;self.palette_values=c;self.applying=True
        try:
            if not self.paint_only:self.widget.setStyleSheet(stylesheet(self.widget,c))
            self.widget.update()
        finally:self.applying=False
        self.changed.emit()

def install(widget,paint_only=False,track_sections=False):
    binding=getattr(widget,'_soulshot_theme',None)
    if binding is None:
        binding=widget._soulshot_theme=ThemeBinding(widget,paint_only=paint_only,track_sections=track_sections)
    return binding

def primary(button,dialog_default=False,hero=False):
    button.setProperty('soulshotAction','primary')
    if dialog_default and hasattr(button,'setDefault'):button.setDefault(True)
    if hero:
        button.setMinimumHeight(max(32,button.fontMetrics().height()+14))
        font=button.font();font.setBold(True);button.setFont(font)
    button.style().unpolish(button);button.style().polish(button)
    return button


def danger(button):
    button.setProperty('soulshotAction','danger')
    button.style().unpolish(button);button.style().polish(button)
    return button


def compact_button(button):
    button.setProperty('soulshotButton','compact')
    button.setFixedWidth(max(28,button.fontMetrics().height()+14))
    button.style().unpolish(button);button.style().polish(button)
    return button


class _DialogKeyFilter(QtCore.QObject):
    """Consistent Enter-to-accept and Esc-to-close across Houdini dialogs."""
    def __init__(self,dialog,box,primary_btn):
        super().__init__(dialog)
        self.dialog=dialog;self.box=box;self.primary_btn=primary_btn
        self._install(dialog)

    def _install(self,root):
        if root is None:return
        root.installEventFilter(self)
        for child in root.findChildren(QtWidgets.QWidget):
            child.installEventFilter(self)

    @staticmethod
    def _inside_text_edit(widget):
        current=widget
        while current is not None:
            if isinstance(current,(QtWidgets.QPlainTextEdit,QtWidgets.QTextEdit)):
                return True
            if isinstance(current,QtWidgets.QDialog):
                break
            current=current.parentWidget()
        return False

    def _is_non_accept_button(self,widget):
        if not isinstance(widget,QtWidgets.QAbstractButton):return False
        if widget is self.primary_btn:return False
        if self.box is not None and widget in self.box.buttons():
            role=self.box.buttonRole(widget)
            if role in (QtWidgets.QDialogButtonBox.ButtonRole.RejectRole,
                        QtWidgets.QDialogButtonBox.ButtonRole.DestructiveRole):
                return True
        return False

    def _trigger_primary(self):
        focus=self.dialog.focusWidget() if hasattr(self.dialog,'focusWidget') else None
        if isinstance(focus,QtWidgets.QAbstractSpinBox):
            focus.interpretText()
        btn=self.primary_btn
        if btn is not None:
            from shiboken6 import isValid
            if isValid(btn):
                if btn.isEnabled():btn.click()
                return True
        self.dialog.accept()
        return True

    def eventFilter(self,watched,event):
        etype=event.type()
        if etype==QtCore.QEvent.Type.ChildAdded:
            child=event.child() if hasattr(event,'child') else None
            if isinstance(child,QtWidgets.QWidget):
                self._install(child)
            return False
        if etype not in (QtCore.QEvent.Type.ShortcutOverride,QtCore.QEvent.Type.KeyPress):
            return False
        if QtWidgets.QApplication.activePopupWidget() is not None:
            return False
        key=event.key()
        mods=event.modifiers()
        if key==QtCore.Qt.Key.Key_Escape and not (mods & (QtCore.Qt.KeyboardModifier.ControlModifier|QtCore.Qt.KeyboardModifier.AltModifier)):
            event.accept()
            if etype==QtCore.QEvent.Type.KeyPress and not event.isAutoRepeat():
                self.dialog.reject()
            return True
        if key in (QtCore.Qt.Key.Key_Return,QtCore.Qt.Key.Key_Enter):
            focus=self.dialog.focusWidget() if hasattr(self.dialog,'focusWidget') else None
            target=focus or watched
            if self._inside_text_edit(target):
                if not (mods & QtCore.Qt.KeyboardModifier.ControlModifier):
                    return False
                event.accept()
                if etype==QtCore.QEvent.Type.KeyPress and not event.isAutoRepeat():
                    self._trigger_primary()
                return True
            if self._is_non_accept_button(target):
                return False
            if mods & (QtCore.Qt.KeyboardModifier.AltModifier|QtCore.Qt.KeyboardModifier.ShiftModifier):
                return False
            event.accept()
            if etype==QtCore.QEvent.Type.KeyPress and not event.isAutoRepeat():
                self._trigger_primary()
            return True
        return False


def dialog_buttons(box):
    primary_btn=None
    for standard in (QtWidgets.QDialogButtonBox.StandardButton.Save,
                     QtWidgets.QDialogButtonBox.StandardButton.Ok,
                     QtWidgets.QDialogButtonBox.StandardButton.Apply):
        button=box.button(standard)
        if button is not None:
            is_default=(standard!=QtWidgets.QDialogButtonBox.StandardButton.Apply)
            primary(button,dialog_default=is_default)
            if primary_btn is None:
                primary_btn=button
    dialog=box.window() if hasattr(box,'window') else None
    if isinstance(dialog,QtWidgets.QDialog):
        if primary_btn is not None:
            primary_btn.setDefault(True)
            primary_btn.setAutoDefault(True)
        for btn in dialog.findChildren(QtWidgets.QPushButton):
            if btn is not primary_btn:
                btn.setAutoDefault(False)
        if getattr(dialog,'_soulshot_key_filter',None) is None:
            dialog._soulshot_key_filter=_DialogKeyFilter(dialog,box,primary_btn)


def dialog_layout(dialog):
    layout=QtWidgets.QVBoxLayout(dialog)
    layout.setContentsMargins(20,20,20,16)
    layout.setSpacing(12)
    return layout


def configure_form(form):
    form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
    form.setHorizontalSpacing(12)
    form.setVerticalSpacing(8)
    form.setContentsMargins(0,0,0,0)
    return form


class _WheelGuard(QtCore.QObject):
    def eventFilter(self,watched,event):
        if event.type()==QtCore.QEvent.Type.Wheel and not watched.hasFocus():
            event.ignore();return True
        return False


def install_wheel_guard(widget):
    guard=getattr(widget,'_soulshot_wheel_guard',None)
    if guard is None:
        guard=widget._soulshot_wheel_guard=_WheelGuard(widget)
        widget.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        widget.installEventFilter(guard)
    return widget


def heading(label):
    font=scaled_font(label.font(),1.18)
    font.setBold(True);label.setFont(font)

def browse_button(button):
    button.setText('')
    button.setIcon(QtGui.QIcon(FolderIconEngine(button)))
    button.setToolTip('Browse for a file or folder')
    button.setAccessibleName('Browse')
    button.setFixedWidth(max(28,button.fontMetrics().height()+14))

class FolderIconEngine(QtGui.QIconEngine):
    """A theme-colored outline folder; no platform icon artwork or shadows."""
    def __init__(self,button=None):
        super().__init__();self.button=weakref.ref(button) if button is not None else lambda:None
    def clone(self):return FolderIconEngine(self.button())
    def paint(self,painter,rect,mode,state):
        from shiboken6 import isValid
        button=self.button()
        c=colors(button) if button is not None and isValid(button) else _host_colors(None)
        ink=c['disabled'] if mode==QtGui.QIcon.Mode.Disabled else c['button_text']
        painter.save();painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        side=min(rect.width(),rect.height())
        painter.translate(rect.center().x()-side/2,rect.center().y()-side/2);painter.scale(side/18,side/18)
        painter.setPen(QtGui.QPen(ink,1.3));painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        path=QtGui.QPainterPath(QtCore.QPointF(2,5));path.lineTo(2,14);path.quadTo(2,15,3,15)
        path.lineTo(15,15);path.quadTo(16,15,16,14);path.lineTo(16,6);path.lineTo(9,6)
        path.lineTo(7,3);path.lineTo(3,3);path.quadTo(2,3,2,5);path.closeSubpath()
        painter.drawPath(path);painter.drawLine(QtCore.QPointF(2,7),QtCore.QPointF(16,7))
        painter.restore()
    def pixmap(self,size,mode,state):
        pixmap=QtGui.QPixmap(size);pixmap.fill(QtCore.Qt.GlobalColor.transparent)
        painter=QtGui.QPainter(pixmap)
        try:self.paint(painter,pixmap.rect(),mode,state)
        finally:painter.end()
        return pixmap

class MinimalTabBar(QtWidgets.QTabBar):
    """Keep native tab interaction while omitting native focus/base line paint."""
    def __init__(self,parent=None):
        super().__init__(parent);self.setDrawBase(False)
    def paintEvent(self,event):
        c=colors(self);painter=QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        radius=max(2,round(3*max(1.,self.fontMetrics().height()/15.)))
        font=QtGui.QFont(self.font());font.setUnderline(False);font.setStrikeOut(False);painter.setFont(font)
        for index in range(self.count()):
            rect=self.tabRect(index)
            if not event.region().intersects(rect):continue
            selected=index==self.currentIndex()
            option=QtWidgets.QStyleOptionTab();self.initStyleOption(option,index)
            hovered=bool(option.state & QtWidgets.QStyle.StateFlag.State_MouseOver)
            if selected or hovered:
                painter.setPen(QtCore.Qt.PenStyle.NoPen);painter.setBrush(c['surface'] if selected else c['hover'])
                painter.drawRoundedRect(QtCore.QRectF(rect).adjusted(1,1,-1,-1),radius,radius)
            if selected and self.hasFocus():
                painter.setPen(QtGui.QPen(c['accent'],1));painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(QtCore.QRectF(rect).adjusted(1.5,1.5,-1.5,-1.5),radius,radius)
            ink=c['disabled'] if not self.isTabEnabled(index) else c['text'] if selected else c['muted']
            painter.setPen(ink)
            painter.drawText(rect,QtCore.Qt.AlignmentFlag.AlignCenter,self.tabText(index))

def section_glyph(painter,rect,title,color):
    """Small vector symbols inherit text color, DPI and the active theme."""
    painter.save();painter.translate(rect.topLeft());painter.scale(rect.width()/14,rect.height()/14)
    painter.setPen(QtGui.QPen(color,1.15));painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    text=title.casefold()
    if 'timing' in text or 'range' in text or 'frame' in text:
        painter.drawEllipse(QtCore.QRectF(1,1,12,12))
        painter.drawLine(QtCore.QPointF(7,3),QtCore.QPointF(7,7))
        painter.drawLine(QtCore.QPointF(7,7),QtCore.QPointF(10,9))
    elif text=='general':
        path=QtGui.QPainterPath(QtCore.QPointF(1,4));path.lineTo(1,12);path.lineTo(13,12)
        path.lineTo(13,4);path.lineTo(7,4);path.lineTo(6,2);path.lineTo(2,2);path.closeSubpath();painter.drawPath(path)
    elif 'camera' in text or 'export directory' in text:
        painter.drawRoundedRect(QtCore.QRectF(1,4,8,7),1.2,1.2)
        poly=QtGui.QPolygonF([QtCore.QPointF(9,6),QtCore.QPointF(13,4),QtCore.QPointF(13,11),QtCore.QPointF(9,9)])
        painter.drawPolygon(poly)
    elif any(word in text for word in ('karma','render')):
        painter.drawEllipse(QtCore.QRectF(2,2,10,10))
        painter.drawEllipse(QtCore.QRectF(5,5,4,4))
    elif any(word in text for word in ('aov','crypto')):
        for y in (2,6,10):
            path=QtGui.QPainterPath(QtCore.QPointF(1,y));path.lineTo(7,y+3);path.lineTo(13,y);painter.drawPath(path)
    elif 'override' in text:
        for x,y in ((3,5),(7,9),(11,4)):
            painter.drawLine(QtCore.QPointF(x,1),QtCore.QPointF(x,13))
            painter.drawEllipse(QtCore.QPointF(x,y),1.8,1.8)
    elif any(word in text for word in ('note','description')):
        painter.drawRoundedRect(QtCore.QRectF(1,1,12,11),1,1)
        for y in (4,7,10):painter.drawLine(QtCore.QPointF(4,y),QtCore.QPointF(10 if y<10 else 7,y))
    else:
        painter.drawRoundedRect(QtCore.QRectF(1,2,12,10),1,1)
        painter.drawLine(QtCore.QPointF(1,5),QtCore.QPointF(13,5))
        for x in (4,10):painter.drawLine(QtCore.QPointF(x,0),QtCore.QPointF(x,3))
    painter.restore()
