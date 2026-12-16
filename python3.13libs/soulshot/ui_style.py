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

def _rgba(c):
    if c.alpha() < 255:
        return f'rgba({c.red()},{c.green()},{c.blue()},{c.alpha()})'
    return c.name()


def _blend_over(fg, bg):
    a = fg.alphaF()
    inv = 1.0 - a
    return QtGui.QColor(
        round(fg.red() * a + bg.red() * inv),
        round(fg.green() * a + bg.green() * inv),
        round(fg.blue() * a + bg.blue() * inv),
        255,
    )


def _contrast_ratio(a, b):
    def _lum(c):
        return sum((v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4) * w
                   for v, w in zip((c.redF(), c.greenF(), c.blueF()), (.2126, .7152, .0722)))
    lo, hi = sorted((_lum(a), _lum(b)))
    return (hi + .05) / (lo + .05)


def _host_colors(widget):
    # Read the host palette; a local stylesheet must never become its own input.
    app=QtWidgets.QApplication.instance()
    palette=app.palette() if app else QtGui.QPalette()
    pluto_hl=None
    try:
        import hou
        main=getattr(getattr(hou,'qt',None),'mainWindow',lambda:None)()
        if main is not None:
            palette=main.palette()
            try:
                from hutil.qt.pluto import themes as _pluto_themes
                mgr=_pluto_themes.globalThemeManager()
                hl=getattr(getattr(mgr,'appTheme',None),'highlight',None)
                if hl is not None and isinstance(hl,QtGui.QColor) and hl.isValid() and hl.name() not in ('#000000','#ffffff'):
                    pluto_hl=hl
            except Exception:
                pass
    except Exception:pass
    role=QtGui.QPalette.ColorRole
    values={key:palette.color(getattr(role,name)) for key,name in {
        'window':'Window','base':'Base','text':'WindowText','field_text':'Text',
        'button':'Button','button_text':'ButtonText','accent':'Highlight',
        'selected_text':'HighlightedText','border':'Mid','muted':'PlaceholderText'}.items()}
    if pluto_hl is not None:
        values['accent']=pluto_hl
    values['disabled']=palette.color(QtGui.QPalette.ColorGroup.Disabled,role.Text)

    win=values['window']
    btn=values['button']
    acc=values['accent']
    is_light=win.lightnessF()>0.5

    # SoulStory-aligned dynamic Houdini 4-tier luminance ramp
    surface_canvas=win.darker(118 if not is_light else 105)
    surface_panel=QtGui.QColor(win)
    if (not is_light and btn.lightnessF()>win.lightnessF()) or (is_light and btn.lightnessF()<win.lightnessF()):
        surface_elevated=QtGui.QColor(btn)
    else:
        surface_elevated=win.lighter(116) if not is_light else win.darker(108)
    surface_hover=surface_elevated.darker(106) if is_light else surface_elevated.lighter(110)

    border_subtle=QtGui.QColor(0,0,0,28) if is_light else QtGui.QColor(255,255,255,24)
    border_strong=QtGui.QColor(0,0,0,56) if is_light else QtGui.QColor(255,255,255,48)
    surface_top_edge=QtGui.QColor(255,255,255,90) if is_light else QtGui.QColor(255,255,255,20)
    accent_soft=QtGui.QColor(acc.red(),acc.green(),acc.blue(),56 if is_light else 72)
    accent_border_soft=QtGui.QColor(acc.red(),acc.green(),acc.blue(),140 if is_light else 155)

    values['surface_canvas']=surface_canvas
    values['surface_panel']=surface_panel
    values['surface_elevated']=surface_elevated
    values['surface_hover']=surface_hover
    values['border_subtle']=border_subtle
    values['border_strong']=border_strong
    values['surface_top_edge']=surface_top_edge
    values['accent_soft']=accent_soft
    values['accent_border_soft']=accent_border_soft

    # Ensure readable contrast across arbitrary Houdini palettes (including dark-purple / bright themes)
    values['text']=readable(surface_panel,values['text'],4.5)
    if _contrast_ratio(surface_canvas,values['text'])<4.5:
        values['text']=readable(surface_canvas,values['text'],4.5)
    values['field_text']=readable(surface_canvas,values['field_text'],4.5)
    values['button_text']=readable(surface_elevated,values['button_text'],4.5)

    # High-contrast inverted pill tokens (SoulStory DESIGN.MD v2.0)
    contrast_pill_bg=QtGui.QColor(values['text'])
    contrast_pill_fg=readable(contrast_pill_bg,surface_canvas,7.0)
    contrast_pill_hover=mix(contrast_pill_bg,surface_panel,.12)
    values['contrast_pill_bg']=contrast_pill_bg
    values['contrast_pill_fg']=contrast_pill_fg
    values['contrast_pill_hover']=contrast_pill_hover

    # Derive muted text targeting >= 4.5 contrast against both panel and canvas
    muted=mix(surface_panel,values['text'],.65)
    if min(_contrast_ratio(muted,surface_panel),_contrast_ratio(muted,surface_canvas))<4.5:
        muted=mix(surface_panel,values['text'],.82)
    values['muted']=muted

    accent_soft_comp=_blend_over(accent_soft,surface_canvas)
    values['text_on_accent_soft']=readable(accent_soft_comp,values['text'],4.5)

    # Legacy keys mapped cleanly onto the unified ramp
    values['surface']=surface_panel
    values['hover']=surface_hover
    values['border']=border_subtle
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
    r_sm,r_md,r_lg,r_btn,r_compact=p(5),p(8),p(10),p(10),p(9)
    v={k:_rgba(q) for k,q in c.items()}
    v['primary_text']=readable(c['accent'],c['selected_text']).name()
    v['primary_hover']=mix(c['accent'],c['text'],.12).name()
    v['primary_pressed']=mix(c['accent'],c['window'],.18).name()
    v['danger_text']=readable(c['window'],c['danger']).name()
    v['danger_hover']=mix(c['button'],c['danger'],.16).name()
    r_vp=max(1,r_md-1)
    return f'''
    QWidget[soulshotRoot="true"] {{ background-color: {v['window']}; color: {v['text']}; }}
    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QSplitter::handle {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 7px; margin: 2px 0; }}
    QScrollBar::handle:vertical {{ background: {v['border_subtle']}; min-height: 24px; border-radius: 3px; }}
    QScrollBar::handle:vertical:hover {{ background: {v['border_strong']}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; height: 0px; }}
    QScrollBar:horizontal {{ background: transparent; height: 7px; margin: 0 2px; }}
    QScrollBar::handle:horizontal {{ background: {v['border_subtle']}; min-width: 24px; border-radius: 3px; }}
    QScrollBar::handle:horizontal:hover {{ background: {v['border_strong']}; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; width: 0px; }}
    QTabWidget::pane {{ border: none; }}
    QTabBar::tab {{ padding: {p(5)}px {p(12)}px; margin: 0 {p(2)}px; border: 1px solid transparent;
        border-radius: {r_btn}px; color: {v['muted']}; }}
    QTabBar::tab:selected {{ color: {v['text_on_accent_soft']}; background: {v['accent_soft']};
        border: 1px solid {v['accent_border_soft']}; border-radius: {r_btn}px; }}
    QTabBar::tab:hover:!selected {{ color: {v['text']}; background: {v['surface_elevated']};
        border: 1px solid {v['border_subtle']}; border-radius: {r_btn}px; }}
    QGroupBox {{ background-color: {v['surface_panel']}; border: 1px solid {v['border_subtle']};
        border-radius: {r_lg}px; margin-top: {p(12)}px; padding: {p(14)}px {p(10)}px {p(10)}px {p(10)}px; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: {p(14)}px;
        padding: 0 {p(6)}px; color: {v['muted']}; font-weight: 600; }}
    QWidget[soulshotSection="true"] {{ border: 1px solid {v['border_subtle']};
        border-radius: {r_lg}px; background-color: {v['surface_panel']}; }}
    QPushButton {{ padding: {p(5)}px {p(14)}px;
        border: 1px solid {v['border_subtle']}; border-radius: {r_btn}px;
        background-color: {v['surface_elevated']}; color: {v['button_text']}; }}
    QToolButton#soulshotEdit {{ padding: {p(3)}px {p(12)}px;
        border: 1px solid {v['border_subtle']}; border-radius: {r_btn}px;
        background-color: {v['surface_elevated']}; color: {v['button_text']}; }}
    QPushButton[soulshotButton="compact"] {{ padding: 0px;
        border-radius: {r_compact}px; }}
    QPushButton:hover, QToolButton#soulshotEdit:hover {{
        background-color: {v['surface_hover']}; border-color: {v['border_strong']}; color: {v['text']}; }}
    QPushButton:pressed, QToolButton#soulshotEdit:pressed {{ background-color: {v['surface_canvas']}; }}
    QPushButton[soulshotAction="primary"] {{ background-color: {v['accent']};
        color: {v['primary_text']}; border-color: {v['accent']}; border-radius: {r_btn}px; font-weight: bold; }}
    QPushButton[soulshotAction="primary"]:hover {{ background-color: {v['primary_hover']}; }}
    QPushButton[soulshotAction="primary"]:pressed {{ background-color: {v['primary_pressed']}; }}
    QPushButton[soulshotAction="primary"]:disabled {{ background-color: {v['surface_canvas']};
        color: {v['disabled']}; border-color: {v['border_subtle']}; }}
    QPushButton[soulshotAction="contrast"] {{ background-color: {v['contrast_pill_bg']};
        color: {v['contrast_pill_fg']}; border-color: {v['contrast_pill_bg']}; border-radius: {r_btn}px; font-weight: 600; }}
    QPushButton[soulshotAction="contrast"]:hover {{ background-color: {v['contrast_pill_hover']};
        border-color: {v['contrast_pill_hover']}; color: {v['contrast_pill_fg']}; }}
    QPushButton[soulshotAction="contrast"]:pressed {{ background-color: {v['surface_elevated']};
        border-color: {v['border_strong']}; color: {v['text']}; }}
    QPushButton[soulshotAction="contrast"]:disabled {{ background-color: {v['surface_canvas']};
        color: {v['disabled']}; border-color: {v['border_subtle']}; }}
    QPushButton[soulshotAction="danger"] {{ color: {v['danger_text']}; border-radius: {r_btn}px; }}
    QPushButton[soulshotAction="danger"]:hover {{ background-color: {v['danger_hover']};
        border-color: {v['danger_text']}; }}
    QPushButton[soulshotAction="danger"]:disabled {{ color: {v['disabled']};
        border-color: {v['border_subtle']}; background-color: {v['surface_canvas']}; }}
    QPushButton:disabled, QToolButton:disabled {{
        color: {v['disabled']}; background-color: {v['surface_canvas']}; border-color: {v['border_subtle']}; }}
    QPushButton:focus, QToolButton:focus {{ border-color: {v['accent']}; }}
    QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{ border: 1px solid {v['border_subtle']};
        border-radius: {r_md}px; background-color: {v['surface_canvas']};
        color: {v['field_text']}; padding: {p(5)}px {p(10)}px; min-height: {p(20)}px; }}
    QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
        border-color: {v['accent']}; }}
    QLineEdit:disabled, QPlainTextEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
        color: {v['disabled']}; background-color: {v['surface_panel']}; }}
    QLineEdit:read-only, QPlainTextEdit:read-only {{ background-color: {v['surface_panel']};
        color: {v['muted']}; }}
    QCheckBox {{ spacing: {p(6)}px; color: {v['text']}; background: transparent; }}
    QCheckBox::indicator {{ width: {p(14)}px; height: {p(14)}px; border-radius: {p(4)}px;
        border: 1px solid {v['border_strong']}; background-color: {v['surface_canvas']}; }}
    QCheckBox::indicator:hover {{ border-color: {v['accent']}; }}
    QCheckBox::indicator:checked {{ background-color: {v['accent']}; border-color: {v['accent']}; }}
    QTreeWidget, QTableWidget, QListWidget {{ border: 1px solid {v['border_subtle']};
        border-radius: {r_md}px; background-color: {v['surface_canvas']};
        alternate-background-color: transparent; color: {v['field_text']};
        outline: none;
        selection-background-color: {v['accent_soft']}; selection-color: {v['text_on_accent_soft']}; }}
    QTreeWidget::viewport, QTableWidget::viewport, QListWidget::viewport {{
        background-color: {v['surface_canvas']}; border: none;
        border-bottom-left-radius: {r_vp}px; border-bottom-right-radius: {r_vp}px; }}
    QTableCornerButton::section {{ background-color: {v['surface_panel']}; border: none; }}
    QTreeWidget::item, QTableWidget::item, QListWidget::item {{
        padding: {p(4)}px {p(6)}px; border-radius: {r_sm}px; color: {v['field_text']}; }}
    QTreeWidget::item:hover:!selected, QTableWidget::item:hover:!selected, QListWidget::item:hover:!selected {{
        background-color: {v['surface_elevated']}; }}
    QTreeWidget::item:selected, QTableWidget::item:selected, QListWidget::item:selected {{
        background-color: {v['accent_soft']}; color: {v['text_on_accent_soft']}; }}
    QHeaderView {{ background: transparent; border: none;
        border-top-left-radius: {r_vp}px; border-top-right-radius: {r_vp}px; }}
    QHeaderView::section {{ background-color: {v['surface_panel']}; color: {v['muted']};
        font-weight: 600;
        border: none; border-bottom: 1px solid {v['border_subtle']};
        border-right: 1px solid {v['border_subtle']}; padding: {p(8)}px {p(10)}px; }}
    QHeaderView::section:first {{ border-top-left-radius: {r_vp}px; }}
    QHeaderView::section:last {{ border-top-right-radius: {r_vp}px; border-right: none; }}
    QLabel[soulshotText="secondary"] {{ color: {v['muted']}; }}
    QLabel[soulshotText="footer"] {{ color: {v['muted']}; padding-top: {p(8)}px; border: none; }}
    '''

def radial_colors(widget):
    """Neutral wheel surfaces share the host resolver, not section accents."""
    c=colors(widget)
    background=c['surface_panel']
    return {'slice':background,'hub':c['surface_canvas'],
            'border':c['border_strong'],
            'text':readable(background,c['text']),
            'hover':c['surface_elevated'],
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
        button.setMinimumHeight(max(34,button.fontMetrics().height()+16))
        font=button.font();font.setBold(True);button.setFont(font)
    button.style().unpolish(button);button.style().polish(button)
    return button


def contrast(button):
    button.setProperty('soulshotAction','contrast')
    button.style().unpolish(button);button.style().polish(button)
    return button


def danger(button):
    button.setProperty('soulshotAction','danger')
    button.style().unpolish(button);button.style().polish(button)
    return button


def compact_button(button):
    button.setProperty('soulshotButton','compact')
    size=max(28,button.fontMetrics().height()+12)
    button.setFixedSize(size,size)
    button.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed,QtWidgets.QSizePolicy.Policy.Fixed)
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
    font.setBold(True)
    font.setLetterSpacing(QtGui.QFont.SpacingType.PercentageSpacing,97)
    label.setFont(font)

def browse_button(button):
    button.setProperty('soulshotButton','compact')
    button.setText('')
    button.setIcon(QtGui.QIcon(FolderIconEngine(button)))
    button.setIconSize(QtCore.QSize(15,15))
    button.setToolTip('Browse for a file or folder')
    button.setAccessibleName('Browse')
    size=max(28,button.fontMetrics().height()+12)
    button.setFixedSize(size,size)
    button.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed,QtWidgets.QSizePolicy.Policy.Fixed)
    button.style().unpolish(button);button.style().polish(button)
    return button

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
    """SoulStory-aligned segmented pill tab bar with live Houdini theme tokens."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setDrawBase(False)
        self.setUsesScrollButtons(False)
        self.setExpanding(False)
    def tabSizeHint(self,index):
        base=super().tabSizeHint(index)
        text_w=self.fontMetrics().horizontalAdvance(self.tabText(index))+16
        return QtCore.QSize(max(base.width()+8,text_w),max(28,self.fontMetrics().height()+10))
    def paintEvent(self,event):
        c=colors(self);painter=QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        base_font=QtGui.QFont(self.font());base_font.setUnderline(False);base_font.setStrikeOut(False)
        for index in range(self.count()):
            rect=self.tabRect(index)
            if not event.region().intersects(rect):continue
            selected=index==self.currentIndex()
            option=QtWidgets.QStyleOptionTab();self.initStyleOption(option,index)
            hovered=bool(option.state & QtWidgets.QStyle.StateFlag.State_MouseOver)
            pill=QtCore.QRectF(rect).adjusted(3,3,-3,-3)
            radius=min(pill.height()/2.0,11.0)
            if selected:
                painter.setPen(QtGui.QPen(c['accent_border_soft'],1))
                painter.setBrush(c['accent_soft'])
                painter.drawRoundedRect(pill,radius,radius)
            elif hovered:
                painter.setPen(QtGui.QPen(c['border_subtle'],1))
                painter.setBrush(c['surface_elevated'])
                painter.drawRoundedRect(pill,radius,radius)
            if selected and self.hasFocus():
                painter.setPen(QtGui.QPen(c['accent'],1));painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(pill.adjusted(0.5,0.5,-0.5,-0.5),radius,radius)
            font=QtGui.QFont(base_font);font.setBold(selected);painter.setFont(font)
            ink=c['disabled'] if not self.isTabEnabled(index) else c['text_on_accent_soft'] if selected else c['text'] if hovered else c['muted']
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
