"""Native Qt panel with narrowly scoped shot-list accents."""
import copy
import os
from pathlib import Path
from dataclasses import replace
from functools import wraps
import traceback
import hou
from PySide6 import QtCore, QtWidgets, QtGui
from shiboken6 import isValid
from .widgets import combo_box, ComboBoxBase
from . import aovs
from .model import Project, Shot, next_shot_name, shot_sort_key, slug
from . import houdini as h, batch, csv_import
from . import ui_style, status as workflow
from .theme import color as theme_color

_SETTINGS_CLIPBOARD = None

from .pipeline import SECTIONS as PIPELINE
RENDER_RANGE_COLUMN = 2
STATUS_COLUMN, DESCRIPTION_COLUMN = 4, 5
NOTES_COLUMN = DESCRIPTION_COLUMN
RENDER_COLUMN, COMP_COLUMN, PREVIEW_COLUMN, EDIT_COLUMN = 6, 7, 8, 9
ACTIVE_ROLE = int(QtCore.Qt.ItemDataRole.UserRole)+1
OMITTED_ROLE = ACTIVE_ROLE + 1
ALT_ROW_ROLE = OMITTED_ROLE + 1


def guarded(fn):
    @wraps(fn)
    def wrapped(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception as exc:
            if hasattr(self,'message') and isValid(self.message):
                self.message.setText(str(exc))
                self.message.setVisible(True)
            dialog = QtWidgets.QMessageBox(self)
            dialog.setWindowTitle("SoulShot")
            dialog.setIcon(QtWidgets.QMessageBox.Icon.Warning)
            dialog.setText(str(exc))
            dialog.setDetailedText(traceback.format_exc())
            with ui_style.modal(dialog):dialog.exec()
    return wrapped


def spin(value, minimum=0, maximum=1000000):
    widget = QtWidgets.QSpinBox()
    widget.setRange(minimum, maximum)
    widget.setValue(value)
    widget.setKeyboardTracking(False)
    ui_style.install_wheel_guard(widget)
    return widget


def button(text, action, layout):
    widget = QtWidgets.QPushButton(text)
    # Discard QPushButton's checked argument explicitly, including for guarded slots.
    widget.clicked.connect(lambda checked=False: action())
    layout.addWidget(widget)
    return widget


def dialog_heading(layout, title, subtitle):
    heading = QtWidgets.QLabel(title)
    font = ui_style.scaled_font(heading.font(),1.35)
    font.setBold(True)
    font.setLetterSpacing(QtGui.QFont.SpacingType.PercentageSpacing, 97)
    heading.setFont(font)
    layout.addWidget(heading)
    hint = QtWidgets.QLabel(subtitle)
    hint.setWordWrap(True)
    hint.setProperty('soulshotText','secondary')
    layout.addWidget(hint)
    return heading


def form_section(layout, title):
    return disclosure_form(layout,title)


class CenteredChecks(QtWidgets.QStyledItemDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.column() in (1,2,3,RENDER_COLUMN,COMP_COLUMN,PREVIEW_COLUMN):
            option.displayAlignment = QtCore.Qt.AlignmentFlag.AlignCenter

    def paint(self,painter,option,index):
        opt=QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(opt,index)
        opt.font.setUnderline(False);opt.font.setStrikeOut(False)
        c=ui_style.colors(opt.widget)
        canvas=c['surface_canvas']
        enabled=bool(index.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled)
        is_active=bool(index.data(ACTIVE_ROLE))
        is_bulk=(index.row()==0)
        is_omitted=bool(index.data(OMITTED_ROLE))
        is_alt=bool(index.data(ALT_ROW_ROLE))

        painter.save()
        painter.fillRect(opt.rect,c['surface_panel'] if is_bulk else canvas)
        if is_active:
            painter.fillRect(opt.rect,c['accent_soft'])
        elif is_bulk:
            painter.setPen(QtGui.QPen(c['border_subtle'],1))
            painter.drawLine(opt.rect.bottomLeft(),opt.rect.bottomRight())
        elif is_alt:
            painter.fillRect(opt.rect,ui_style.mix(canvas,c['text'],.03))

        row_bg=ui_style.mix(canvas,c['accent'],c['accent_soft'].alphaF()) if is_active else (c['surface_panel'] if is_bulk else canvas)
        base_ink=c['text_on_accent_soft'] if is_active else c['field_text']
        dimmed_ink=(ui_style.readable(row_bg,ui_style.mix(base_ink,row_bg,.25),4.5)
                    if is_active else ui_style.mix(base_ink,row_bg,.50))
        ink=c['disabled'] if not enabled else (dimmed_ink if is_omitted else base_ink)

        is_status=index.column()==STATUS_COLUMN and index.data(QtCore.Qt.ItemDataRole.UserRole) is not None
        is_check=index.column() in (RENDER_COLUMN,COMP_COLUMN,PREVIEW_COLUMN)
        if not is_status and not is_check and index.column()!=EDIT_COLUMN and opt.text:
            font=QtGui.QFont(opt.font)
            if (is_active or is_bulk) and index.column()==0:
                font.setBold(True)
            painter.setFont(font)
            painter.setPen(ink)
            if index.column() in (1,2,3):
                text_rect=opt.rect.adjusted(4,0,-4,0)
                align=QtCore.Qt.AlignmentFlag.AlignCenter
            elif index.column()==0:
                text_rect=opt.rect.adjusted(12,0,-6,0)
                align=QtCore.Qt.AlignmentFlag.AlignLeft|QtCore.Qt.AlignmentFlag.AlignVCenter
            else:
                text_rect=opt.rect.adjusted(8,0,-6,0)
                align=QtCore.Qt.AlignmentFlag.AlignLeft|QtCore.Qt.AlignmentFlag.AlignVCenter
            elided=QtGui.QFontMetrics(font).elidedText(opt.text,QtCore.Qt.TextElideMode.ElideRight,max(0,text_rect.width()))
            painter.drawText(text_rect,align,elided)
        if is_check:
            rect=QtCore.QRectF(self.check_rect(option)).adjusted(.5,.5,-.5,-.5)
            state=index.data(QtCore.Qt.ItemDataRole.CheckStateRole)
            checked=state in (QtCore.Qt.CheckState.Checked.value,QtCore.Qt.CheckState.PartiallyChecked.value)
            fill=c['accent'] if checked else canvas
            border_c=c['accent'] if checked else c['border_strong']
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setPen(QtGui.QPen(border_c,1.1))
            painter.setBrush(fill);painter.drawRoundedRect(rect,4.0,4.0)
            if checked:
                chk_ink=ui_style.readable(fill,c['selected_text'])
                pen=QtGui.QPen(chk_ink,1.8);pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                if state==QtCore.Qt.CheckState.PartiallyChecked.value:
                    painter.drawLine(rect.topLeft()+QtCore.QPointF(3,rect.height()/2),rect.topRight()+QtCore.QPointF(-3,rect.height()/2))
                else:
                    path=QtGui.QPainterPath(QtCore.QPointF(rect.left()+rect.width()*.22,rect.top()+rect.height()*.52))
                    path.lineTo(rect.left()+rect.width()*.43,rect.top()+rect.height()*.72)
                    path.lineTo(rect.left()+rect.width()*.8,rect.top()+rect.height()*.28)
                    painter.drawPath(path)
        if is_status:
            painter.setFont(opt.font)
            text=index.data(QtCore.Qt.ItemDataRole.UserRole)
            if workflow.is_omitted(text):
                tint=c['muted']
                fill=ui_style.mix(row_bg,tint,.18)
                pill_border=c['border_subtle']
                status_ink=dimmed_ink
            else:
                tint=QtGui.QColor.fromRgbF(*theme_color(workflow.SECTION.get(text,'layout')))
                fill=ui_style.mix(row_bg,tint,.22)
                pill_border=QtGui.QColor(tint.red(),tint.green(),tint.blue(),95)
                status_ink=ui_style.readable(fill,tint,4.5)
                if ui_style._contrast_ratio(fill,status_ink)<4.5:
                    status_ink=ui_style.readable(fill,base_ink,4.5)
            height=min(max(22,opt.fontMetrics.height()+8),max(16,opt.rect.height()-4))
            width=min(opt.rect.width()-12,opt.fontMetrics.horizontalAdvance(text)+height+20)
            rect=QtCore.QRectF(opt.rect.left()+8,opt.rect.center().y()-height/2,width,height)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setPen(QtGui.QPen(pill_border,1.0));painter.setBrush(fill)
            painter.drawRoundedRect(rect,height/2,height/2)
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush);painter.setPen(QtGui.QPen(status_ink,1.7))
            cx,cy=rect.left()+height/2,rect.center().y()
            if text=='Complete':
                path=QtGui.QPainterPath(QtCore.QPointF(cx-5,cy));path.lineTo(cx-1,cy+4);path.lineTo(cx+6,cy-4);painter.drawPath(path)
            elif text=='In Progress':
                painter.drawLine(QtCore.QPointF(cx-4,cy+4),QtCore.QPointF(cx+4,cy-4))
                painter.drawLine(QtCore.QPointF(cx-2,cy+5),QtCore.QPointF(cx+5,cy-2))
                painter.drawLine(QtCore.QPointF(cx+2,cy-5),QtCore.QPointF(cx+5,cy-2))
            elif text=='Review':
                path=QtGui.QPainterPath(QtCore.QPointF(cx-7,cy))
                path.quadTo(cx,cy-8,cx+7,cy);path.quadTo(cx,cy+8,cx-7,cy)
                painter.drawPath(path);painter.drawEllipse(QtCore.QPointF(cx,cy),2,2)
            elif workflow.is_omitted(text):
                painter.drawEllipse(QtCore.QPointF(cx,cy),5,5)
                painter.drawLine(QtCore.QPointF(cx-3.5,cy+3.5),QtCore.QPointF(cx+3.5,cy-3.5))
            else:painter.drawEllipse(QtCore.QPointF(cx,cy),5,5)
            painter.drawText(rect.adjusted(height,0,-8,0),QtCore.Qt.AlignmentFlag.AlignVCenter,
                             opt.fontMetrics.elidedText(text,QtCore.Qt.TextElideMode.ElideRight,max(0,int(width-height-8))))
        if index.column()==0 and is_active:
            painter.fillRect(QtCore.QRect(option.rect.left(),option.rect.top(),3,option.rect.height()),c['accent'])
        painter.restore()

    @staticmethod
    def check_rect(option):
        style=option.widget.style() if option.widget else QtWidgets.QApplication.style()
        w=style.pixelMetric(QtWidgets.QStyle.PixelMetric.PM_IndicatorWidth)
        h=style.pixelMetric(QtWidgets.QStyle.PixelMetric.PM_IndicatorHeight)
        return QtCore.QRect(option.rect.center().x()-w//2,option.rect.center().y()-h//2,w,h)

    def editorEvent(self,event,model,option,index):
        if index.column() not in (RENDER_COLUMN,COMP_COLUMN,PREVIEW_COLUMN):
            return super().editorEvent(event,model,option,index)
        if not index.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled or not index.flags() & QtCore.Qt.ItemFlag.ItemIsUserCheckable:return False
        mouse=event.type()==QtCore.QEvent.Type.MouseButtonRelease and event.button()==QtCore.Qt.MouseButton.LeftButton and self.check_rect(option).adjusted(-5,-5,5,5).contains(event.position().toPoint())
        keyboard=event.type()==QtCore.QEvent.Type.KeyPress and event.key()==QtCore.Qt.Key.Key_Space
        if mouse or keyboard:
            state=index.data(QtCore.Qt.ItemDataRole.CheckStateRole)
            checked=getattr(state,'value',state)==QtCore.Qt.CheckState.Checked.value
            # QVariant must contain an integer, not a Python CheckState enum.
            # Some bundled PySide builds otherwise convert Checked back to zero.
            value=QtCore.Qt.CheckState.Unchecked.value if checked else QtCore.Qt.CheckState.Checked.value
            return model.setData(index,value,QtCore.Qt.ItemDataRole.CheckStateRole)
        return False


class SceneDialog(QtWidgets.QDialog):
    def __init__(self, parent, editing=False, root=None):
        super().__init__(parent)
        from .settings_ui import SettingsFields
        ui_style.install(self)
        from .settings_houdini import adopt
        self.editing=editing
        self.original=adopt(root) if root is not None else Project('Untitled Scene','$HIP/renders',fps=hou.fps())
        project=self.original
        self.setWindowTitle('Scene Settings' if editing else 'Initialize SoulShot')
        self.resize(550,740)
        layout=ui_style.dialog_layout(self)
        dialog_heading(layout,'Scene Settings' if editing else 'Initialize SoulShot',
                       'Configure project folders, timing, Karma defaults, and AOVs.' if editing
                       else 'Configure SoulShot folders, frame rate, and default Karma settings.')
        scroll=QtWidgets.QScrollArea();scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        content=QtWidgets.QWidget();fields=QtWidgets.QVBoxLayout(content)
        fields.setContentsMargins(0,0,4,0);fields.setSpacing(10)
        scroll.setWidget(content);layout.addWidget(scroll,1)
        general=disclosure_form(fields,'General')
        self.name=QtWidgets.QLineEdit(project.name)
        self.output=QtWidgets.QLineEdit(project.output_root)
        row=QtWidgets.QHBoxLayout();row.setContentsMargins(0,0,0,0);row.addWidget(self.output,1);ui_style.browse_button(button('Browse...',self.browse,row))
        general.addRow('Scene name',self.name);general.addRow('Output folder',row)
        timing=disclosure_form(fields,'Timing')
        self.fps=FPSPicker();self.fps.setValue(project.fps if editing else hou.fps())
        self.start=spin(project.start,-100000)
        timing.addRow('Frames per second',self.fps);timing.addRow('Scene start frame',self.start)
        self.start.setToolTip('Default origin for new shots. Existing shot positions, keys and caches are preserved.')
        self.settings=SettingsFields(project,root)
        fields.addWidget(self.settings);fields.addStretch(1)
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok|QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText('Save Settings' if editing else 'Initialize Scene')
        buttons.accepted.connect(self.check_accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)
        self.name.setFocus()

    def browse(self):
        # Parent the picker to this modal dialog. A separate Houdini file browser
        # can be blocked by Qt's application-modal Project dialog on Windows.
        from pathlib import Path
        try:
            initial = Path(hou.expandString(self.output.text().strip() or '$HIP'))
            while not initial.is_dir() and initial.parent != initial:
                initial = initial.parent
            picker = QtWidgets.QFileDialog(self, 'Render output folder', str(initial))
            picker.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog, True)
            picker.setOption(QtWidgets.QFileDialog.Option.ShowDirsOnly, True)
            picker.setFileMode(QtWidgets.QFileDialog.FileMode.Directory)
            picker.setAcceptMode(QtWidgets.QFileDialog.AcceptMode.AcceptOpen)
            with ui_style.modal(picker):
                if picker.exec() and picker.selectedFiles():
                    from .paths import preserve_alias
                    self.output.setText(preserve_alias(picker.selectedFiles()[0],self.output.text().strip() or '$HIP'))
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, 'Render output folder', str(exc))

    def check_accept(self):
        try:self.project().validate()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self,'Scene Settings',str(exc));return
        self.accept()

    def project(self):
        import copy
        value=copy.deepcopy(self.original)
        value.name=self.name.text().strip();value.output_root=self.output.text()
        value.key=slug(value.name)
        value.fps=self.fps.value();value.start=self.start.value()
        return self.settings.apply_scene(value)


class FPSPicker(ComboBoxBase):
    """Common frame rates with an explicit editable custom value."""
    def __init__(self):
        super().__init__()
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,QtWidgets.QSizePolicy.Policy.Fixed)
        ui_style.install_wheel_guard(self)
        self.setEditable(True)
        self.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        for value in (12, 15, 23.976, 24, 25, 29.97, 30, 48, 50, 59.94, 60, 120):
            self.addItem(str(value), float(value))
        validator = QtGui.QDoubleValidator(0.001, 1000, 6, self)
        validator.setLocale(QtCore.QLocale.c())
        self.lineEdit().setValidator(validator)
        self.setToolTip('Choose a frame rate, or type a custom FPS.')

    def value(self):
        text=self.currentText().strip()
        if not text:raise ValueError('Enter a valid frames-per-second value.')
        try:return float(text)
        except ValueError as exc:raise ValueError('Enter a valid frames-per-second value.') from exc

    def setValue(self, value):
        self.setEditText(format(value, '.12g'))


class DescriptionDialog(QtWidgets.QDialog):
    """Themed multiline description editor replacing unstyled QInputDialog."""
    def __init__(self, parent, shot):
        super().__init__(parent)
        ui_style.install(self)
        self.setWindowTitle('Shot Description - ' + shot.name)
        self.resize(460, 260)
        layout = ui_style.dialog_layout(self)
        dialog_heading(layout, shot.name, 'Edit shot description.')
        self.edit = QtWidgets.QPlainTextEdit(shot.description)
        self.edit.setPlaceholderText('Description of this shot...')
        self.edit.setTabChangesFocus(True)
        layout.addWidget(self.edit, 1)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Save |
            QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)
        self.edit.setFocus()

    def text(self):
        return self.edit.toPlainText()


class CSVImportDialog(QtWidgets.QDialog):
    """Preview parsed SoulStory CSV shots, continuous grouping, and existing-shot conflicts."""
    def __init__(self, parent, root, parsed):
        super().__init__(parent)
        self.root = root
        self.parsed = parsed
        self.project = h.load(root)
        ui_style.install(self)
        self.setWindowTitle('Import SoulStory CSV')
        self.resize(760, 520)
        layout = ui_style.dialog_layout(self)
        scene_parts = [p for p in (parsed.scene, parsed.scene_title) if p]
        count_summary = (f'{len(parsed.shots)} shots'
                         if parsed.row_count == len(parsed.shots)
                         else f'{parsed.row_count} rows -> {len(parsed.shots)} shots')
        subtitle = ('Scene: ' + ' - '.join(scene_parts) + f'  ({count_summary})'
                    if scene_parts else
                    (f'{len(parsed.shots)} SoulShot entries' if parsed.row_count == len(parsed.shots)
                     else f'{parsed.row_count} CSV rows grouped into {len(parsed.shots)} SoulShot entries'))
        dialog_heading(layout, 'Import Shots from CSV', subtitle)

        if parsed.warnings:
            warn = QtWidgets.QLabel('\n'.join(parsed.warnings))
            warn.setWordWrap(True)
            warn.setProperty('soulshotText', 'secondary')
            layout.addWidget(warn)

        toolbar = QtWidgets.QHBoxLayout()
        button('Select All', lambda: self._set_all(True), toolbar)
        button('Deselect All', lambda: self._set_all(False), toolbar)
        toolbar.addStretch(1)
        self.update_durations = QtWidgets.QCheckBox('Update durations')
        self.update_durations.setChecked(True)
        self.update_durations.toggled.connect(self._refresh_actions)
        toolbar.addWidget(self.update_durations)
        self.update_descriptions = QtWidgets.QCheckBox('Update descriptions')
        self.update_descriptions.setChecked(True)
        self.update_descriptions.toggled.connect(self._refresh_actions)
        toolbar.addWidget(self.update_descriptions)
        layout.addLayout(toolbar)

        self.table = QtWidgets.QTreeWidget()
        self.table.setHeaderLabels(['Shot Name', 'Parts', 'Frames', 'Action', 'Description'])
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setUniformRowHeights(True)
        existing_names = {s.name.casefold(): s for s in self.project.shots}
        existing_slugs = {s.key.casefold(): s for s in self.project.shots}
        self._items = []
        for entry in parsed.shots:
            sources_text = ' + '.join(entry.source_shots)
            if entry.continuous_count > 1:
                sources_text += f' ({entry.continuous_count} parts)'
            desc_single = ' '.join(entry.description.splitlines())
            item = QtWidgets.QTreeWidgetItem([entry.name, sources_text, '', '', desc_single])
            item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, QtCore.Qt.CheckState.Checked)
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, entry)
            match = existing_names.get(entry.name.casefold()) or existing_slugs.get(slug(entry.name).casefold())
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole + 1, match)
            self.table.addTopLevelItem(item)
            self._items.append(item)
        header = self.table.header()
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(lambda *_: self._refresh_actions())
        layout.addWidget(self.table, 1)

        self.summary_label = QtWidgets.QLabel()
        self.summary_label.setWordWrap(True)
        self.summary_label.setProperty('soulshotText', 'secondary')
        layout.addWidget(self.summary_label)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok |
            QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        self.import_btn = buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        self.import_btn.setText('Import Shots')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)
        self._refresh_actions()

    def _set_all(self, checked):
        state = QtCore.Qt.CheckState.Checked if checked else QtCore.Qt.CheckState.Unchecked
        with QtCore.QSignalBlocker(self.table):
            for item in self._items:
                item.setCheckState(0, state)
        self._refresh_actions()

    def _refresh_actions(self):
        create_count = 0
        update_count = 0
        skip_count = 0
        dur_flag = self.update_durations.isChecked()
        desc_flag = self.update_descriptions.isChecked()
        with QtCore.QSignalBlocker(self.table):
            for item in self._items:
                checked = item.checkState(0) == QtCore.Qt.CheckState.Checked
                entry = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
                existing = item.data(0, QtCore.Qt.ItemDataRole.UserRole + 1)
                default_frames = (str(entry.duration)
                                  if entry.duration is not None
                                  else f'{csv_import.DEFAULT_SHOT_DURATION} (default)')
                if not checked:
                    item.setText(2, default_frames)
                    item.setText(3, 'Excluded')
                    item.setToolTip(4, ui_style.escape_tooltip(entry.description) if entry.description else '')
                elif existing is None:
                    dur = entry.duration if entry.duration is not None else csv_import.DEFAULT_SHOT_DURATION
                    item.setText(2, default_frames)
                    item.setText(3, f'Create ({dur}f, Pending)')
                    item.setToolTip(4, ui_style.escape_tooltip(entry.description) if entry.description else '')
                    create_count += 1
                else:
                    desc_changed = bool(desc_flag and entry.description and existing.description != entry.description)
                    dur_changed = bool(dur_flag and entry.duration is not None and existing.duration != entry.duration)
                    item.setText(2, f'{existing.duration} \u2192 {entry.duration}' if dur_changed else default_frames)
                    if desc_changed:
                        old_desc = existing.description or '(empty)'
                        item.setToolTip(4, ui_style.escape_tooltip(f'Current: {old_desc}\n\nNew: {entry.description}'))
                    else:
                        item.setToolTip(4, ui_style.escape_tooltip(entry.description) if entry.description else '')
                    if desc_changed and dur_changed:
                        item.setText(3, f'Update ({existing.duration}f \u2192 {entry.duration}f, desc)')
                        update_count += 1
                    elif dur_changed:
                        item.setText(3, f'Update duration ({existing.duration}f \u2192 {entry.duration}f)')
                        update_count += 1
                    elif desc_changed:
                        item.setText(3, 'Update description')
                        update_count += 1
                    else:
                        item.setText(3, 'Skip (exists)')
                        skip_count += 1
        parts = [f'{create_count} to create']
        if update_count:
            parts.append(f'{update_count} shot update(s)')
        if skip_count:
            parts.append(f'{skip_count} existing skipped')
        has_frames = any(entry.duration is not None for entry in self.parsed.shots)
        dur_note = (f'CSV Frames duration (default {csv_import.DEFAULT_SHOT_DURATION}f if blank)'
                    if has_frames else f'duration {csv_import.DEFAULT_SHOT_DURATION}')
        self.summary_label.setText(', '.join(parts) + f'. New shots start at frame {self.project.start} with {dur_note} and status Pending.')
        if create_count > 0 and update_count > 0:
            self.import_btn.setText('Import & Update')
        elif update_count > 0:
            self.import_btn.setText('Update Shots')
        else:
            self.import_btn.setText('Import Shots')
        self.import_btn.setEnabled((create_count + update_count) > 0)

    def selected_names(self):
        return [
            item.data(0, QtCore.Qt.ItemDataRole.UserRole).name
            for item in self._items
            if item.checkState(0) == QtCore.Qt.CheckState.Checked
        ]

    def apply(self):
        return csv_import.apply_import_plan(
            self.root,
            self.parsed,
            selected_names=self.selected_names(),
            update_existing_descriptions=self.update_descriptions.isChecked(),
            update_existing_durations=self.update_durations.isChecked(),
        )


class RenderRangeDialog(QtWidgets.QDialog):
    """Edit only the final-render interval, independent of shot timing."""
    def __init__(self,parent,shot):
        super().__init__(parent)
        self.original=shot
        ui_style.install(self)
        self.setWindowTitle('Render range - '+shot.name)
        self.resize(400,220)
        layout=ui_style.dialog_layout(self)
        dialog_heading(layout,shot.name,'Choose the inclusive frame interval to render and comp.')
        self.full_render_range=QtWidgets.QCheckBox('Use full shot range')
        self.full_render_range.setToolTip('Follow the entire shot duration, including any configured handles.')
        self.full_render_range.setChecked(shot.render_start is None)
        layout.addWidget(self.full_render_range)
        form=QtWidgets.QFormLayout();ui_style.configure_form(form)
        self.render_start,self.render_end=(spin(value,-100000) for value in shot.render_range)
        form.addRow('Start',self.render_start);form.addRow('End',self.render_end)
        layout.addLayout(form)
        self.full_render_range.toggled.connect(self.sync_range)
        self.sync_range()
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Save |
                                           QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.check_accept);buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)
        self.full_render_range.setFocus()

    def sync_range(self):
        full=self.full_render_range.isChecked()
        self.render_start.setEnabled(not full);self.render_end.setEnabled(not full)
        if full:
            self.render_start.setValue(self.original.full_range[0])
            self.render_end.setValue(self.original.full_range[1])

    def range_values(self):
        if self.full_render_range.isChecked():return None,None
        return self.render_start.value(),self.render_end.value()

    @guarded
    def check_accept(self):
        start,end=self.range_values()
        replace(self.original,render_start=start,render_end=end).validate()
        self.accept()


class CameraExportDialog(QtWidgets.QDialog):
    """Batch export cameras from /obj for selected shots using Filmbox FBX."""
    def __init__(self, parent, root):
        super().__init__(parent)
        self.root = root
        self.project = h.load(root)
        self.exported_count = 0
        self.exported_dir = ''
        ui_style.install(self)
        self.setWindowTitle('Export FBX Cameras')
        self.resize(520, 480)
        layout = ui_style.dialog_layout(self)
        dialog_heading(layout, 'Export FBX Cameras',
                       'Export camera animations from /obj to FBX files for external 3D software.')

        dir_section = DisclosureSection('Export directory')
        dir_layout = QtWidgets.QHBoxLayout()
        dir_layout.setContentsMargins(0, 0, 0, 0)
        default_dir = os.path.join(self.project.output_root or '$HIP', 'export', 'cameras').replace('\\', '/')
        self.directory = QtWidgets.QLineEdit(default_dir)
        dir_layout.addWidget(self.directory, 1)
        ui_style.browse_button(button('Browse...', self.browse_folder, dir_layout))
        dir_section.fields.addLayout(dir_layout)
        layout.addWidget(dir_section)

        shots_section = DisclosureSection('Select shots to export')
        btn_bar = QtWidgets.QHBoxLayout()
        button('Select All', self.select_all, btn_bar)
        button('Deselect All', self.deselect_all, btn_bar)
        btn_bar.addStretch(1)
        shots_section.fields.addLayout(btn_bar)

        self.shot_list = QtWidgets.QTreeWidget()
        self.shot_list.setHeaderLabels(['Shot', 'Frames', 'Source Camera'])
        self.shot_list.setRootIsDecorated(False)
        self.shot_list.setAlternatingRowColors(True)
        self.shot_list.setUniformRowHeights(True)
        for shot in sorted(self.project.shots, key=shot_sort_key):
            cam_src = shot.obj_camera if shot.obj_camera else (shot.camera or 'LOP default')
            frames_str = f"{shot.start} - {shot.end} ({shot.duration}f)"
            item = QtWidgets.QTreeWidgetItem([shot.name, frames_str, cam_src])
            item.setToolTip(2, cam_src)
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, shot.id)
            item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, QtCore.Qt.CheckState.Checked)
            self.shot_list.addTopLevelItem(item)
        self.shot_list.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.shot_list.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.shot_list.header().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        shots_section.fields.addWidget(self.shot_list)
        layout.addWidget(shots_section, 1)

        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        self.message.setProperty('soulshotText', 'secondary')
        self.message.hide()
        layout.addWidget(self.message)

        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok |
                                             QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText('Export FBX')
        buttons.accepted.connect(self.do_export)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)

    def _set_message(self, text):
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def select_all(self):
        for i in range(self.shot_list.topLevelItemCount()):
            self.shot_list.topLevelItem(i).setCheckState(0, QtCore.Qt.CheckState.Checked)

    def deselect_all(self):
        for i in range(self.shot_list.topLevelItemCount()):
            self.shot_list.topLevelItem(i).setCheckState(0, QtCore.Qt.CheckState.Unchecked)

    def browse_folder(self):
        picker = QtWidgets.QFileDialog(self, 'Select export directory')
        picker.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog, True)
        picker.setOption(QtWidgets.QFileDialog.Option.ShowDirsOnly, True)
        picker.setFileMode(QtWidgets.QFileDialog.FileMode.Directory)
        expand = getattr(hou, 'expandString', lambda s: os.path.expandvars(s))
        curr = expand(self.directory.text().strip())
        if curr and os.path.exists(curr):
            picker.setDirectory(curr)
        with ui_style.modal(picker):
            if picker.exec() and picker.selectedFiles():
                from .paths import preserve_alias
                chosen = picker.selectedFiles()[0]
                self.directory.setText(preserve_alias(chosen, self.directory.text().strip() or '$HIP'))

    def do_export(self):
        selected_ids = []
        for i in range(self.shot_list.topLevelItemCount()):
            item = self.shot_list.topLevelItem(i)
            if item.checkState(0) == QtCore.Qt.CheckState.Checked:
                selected_ids.append(item.data(0, QtCore.Qt.ItemDataRole.UserRole))
        if not selected_ids:
            self._set_message('Please select at least one shot to export.')
            return

        raw_dir = self.directory.text().strip()
        if not raw_dir:
            self._set_message('Please specify an export directory.')
            return
        expand = getattr(hou, 'expandString', lambda s: os.path.expandvars(s))
        out_dir = expand(raw_dir)
        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError as exc:
            self._set_message(f"Cannot create directory: {exc}")
            return

        from . import obj_workspace
        try:
            obj_workspace.sync(self.root)
        except Exception as exc:
            self._set_message(f"Cannot prepare OBJ cameras: {exc}")
            return
        out = hou.node('/out')
        if out is None:
            self._set_message("Houdini /out network is unavailable.")
            return

        exported = 0
        errors = []
        for sid in selected_ids:
            shot = self.project.find_shot(sid)
            if shot is None:
                continue
            try:
                cam = obj_workspace.camera_for_shot(self.root, shot.id)
                out_path = os.path.join(out_dir, f"{slug(shot.name)}_cam.fbx").replace('\\', '/')
                rop = out.createNode('filmboxfbx', f'fbx_cam_{slug(shot.name)}')
                try:
                    rop.parm('startnode').set(cam.path())
                    rop.parm('sopoutput').set(out_path)
                    rop.parm('trange').set(1)
                    rop.parm('f1').set(shot.start)
                    rop.parm('f2').set(shot.end)
                    rop.render(frame_range=(shot.start, shot.end), verbose=False)
                    exported += 1
                finally:
                    try:
                        rop.destroy()
                    except Exception:
                        pass
            except Exception as exc:
                errors.append(f"{shot.name}: {exc}")

        self.exported_count = exported
        self.exported_dir = raw_dir
        if errors:
            self._set_message(f"Exported {exported} camera(s) with errors:\n" + "\n".join(errors[:4]))
        else:
            self.accept()


class CameraChooserDialog(QtWidgets.QDialog):
    """Qt-native OBJ camera picker that avoids Houdini modal-grab deadlocks."""
    def __init__(self, parent, current_path=""):
        super().__init__(parent)
        self.selected_path = None
        ui_style.install(self)
        self.setWindowTitle("Select OBJ Camera")
        self.resize(500, 420)
        layout = ui_style.dialog_layout(self)

        dialog_heading(layout, "Select Camera", "Choose an OBJ camera node from /obj.")

        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Filter cameras by name or path...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter_cameras)
        layout.addWidget(self.search)

        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["Camera", "Path", "Type"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        self.tree.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.tree, 1)

        self.info_label = QtWidgets.QLabel()
        self.info_label.setWordWrap(True)
        self.info_label.setProperty('soulshotText', 'secondary')
        self.info_label.hide()
        layout.addWidget(self.info_label)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_btn = buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        self.ok_btn.setText("Select Camera")
        self.ok_btn.setEnabled(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)

        self._populate(current_path)
        self.search.setFocus()

    def _populate(self, current_path):
        self.tree.clear()
        obj = hou.node('/obj')
        cameras = []
        if obj is not None:
            candidates = list(obj.allSubChildren()) if hasattr(obj, 'allSubChildren') else list(obj.children())
            for n in candidates:
                try:
                    category = n.type().category() if hasattr(n.type(), 'category') else None
                    is_obj = category == hou.objNodeTypeCategory() if hasattr(hou, 'objNodeTypeCategory') else True
                    if is_obj:
                        has_focal = n.parm('focal') is not None
                        has_aperture = n.parm('aperture') is not None
                        tname = n.type().name().lower() if hasattr(n.type(), 'name') else ''
                        if (tname == 'cam' or (has_focal and has_aperture)) and 'lopimport' not in tname:
                            cameras.append(n)
                except Exception:
                    continue

        cameras.sort(key=lambda c: c.path() if hasattr(c, 'path') else c.name())

        if not cameras:
            self.info_label.setText("No cameras found under /obj. Create an OBJ Camera node first.")
            self.info_label.show()
            return

        selected_item = None
        for cam in cameras:
            cpath = cam.path() if hasattr(cam, 'path') else f"/obj/{cam.name()}"
            tname = cam.type().name() if hasattr(cam.type(), 'name') else 'cam'
            item = QtWidgets.QTreeWidgetItem([cam.name(), cpath, tname])
            item.setToolTip(1, cpath)
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, cpath)
            self.tree.addTopLevelItem(item)
            if cpath == current_path:
                selected_item = item

        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)

        if selected_item:
            self.tree.setCurrentItem(selected_item)
            self.ok_btn.setEnabled(True)
            self.selected_path = selected_item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        elif self.tree.topLevelItemCount() > 0:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
            self.ok_btn.setEnabled(True)
            self.selected_path = self.tree.topLevelItem(0).data(0, QtCore.Qt.ItemDataRole.UserRole)

    def _filter_cameras(self, text):
        query = text.strip().lower()
        first_visible = None
        visible_count = 0
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            matches = query in item.text(0).lower() or query in item.text(1).lower()
            item.setHidden(not matches)
            if matches:
                visible_count += 1
                if first_visible is None:
                    first_visible = item
        current = self.tree.currentItem()
        if current is None or current.isHidden():
            if first_visible is not None:
                self.tree.setCurrentItem(first_visible)
            else:
                self.tree.clearSelection()
                self.selected_path = None
                self.ok_btn.setEnabled(False)
        if self.tree.topLevelItemCount() > 0:
            if visible_count == 0:
                self.info_label.setText("No matching cameras.")
                self.info_label.show()
            else:
                self.info_label.clear()
                self.info_label.hide()

    def _on_selection_changed(self):
        items = self.tree.selectedItems()
        if items and not items[0].isHidden():
            self.selected_path = items[0].data(0, QtCore.Qt.ItemDataRole.UserRole)
            self.ok_btn.setEnabled(True)
        else:
            self.selected_path = None
            self.ok_btn.setEnabled(False)

    def _on_item_clicked(self, item, column):
        if item and not item.isHidden():
            self.selected_path = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
            self.ok_btn.setEnabled(True)

    def _on_double_click(self, item, column):
        if item and not item.isHidden():
            self.selected_path = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
            self.accept()


class ShotDialog(QtWidgets.QDialog):
    def __init__(self, parent, root, shot, is_new=False):
        super().__init__(parent)
        ui_style.install(self)
        from .settings_houdini import adopt
        adopted=adopt(root)
        if not is_new:
            found=adopted.find_shot(shot.id)
            if found is None:raise ValueError('This shot no longer exists.')
            shot=found
        self.root, self.original = root, shot
        self.scene_fps=adopted.fps
        self.setWindowTitle('Add Shot' if is_new else 'Shot Details')
        self.resize(560,720)
        layout = ui_style.dialog_layout(self)
        dialog_heading(layout,'Add Shot' if is_new else 'Shot Details',
                       'Set its timing and resolution. A camera is created automatically.' if is_new
                       else 'Adjust timing, render range, description and individual scene-setting overrides.')
        general_page=QtWidgets.QWidget()
        general=QtWidgets.QVBoxLayout(general_page)
        general.setContentsMargins(0,0,4,0)
        general.setSpacing(10)
        scroll=QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidget(general_page)
        layout.addWidget(scroll,1)
        form = form_section(general,'Shot')
        self.name = QtWidgets.QLineEdit(shot.name)
        self.name.setToolTip('Use Shot_01_B to insert a shot between Shot_01_A and Shot_02_A.')
        form.addRow('Name',self.name)
        self.status=combo_box()
        ui_style.install_wheel_guard(self.status)
        for label in workflow.STATES:self.status.addItem(label,label)
        if shot.status not in workflow.STATES:self.status.addItem(workflow.label(shot.status),shot.status)
        self.status.setCurrentIndex(self.status.findData(shot.status))
        form.addRow('Status',self.status)
        timing = form_section(general,'Timing')
        self.start = spin(shot.start,-100000)
        self.duration = spin(shot.duration,1)
        self.end = spin(shot.end,-100000)
        self.seconds = QtWidgets.QLabel()
        self.seconds.setProperty('soulshotText','secondary')
        row = QtWidgets.QHBoxLayout()
        for label,widget in (('Start',self.start),('Duration',self.duration),('End',self.end)):
            column = QtWidgets.QVBoxLayout()
            column.setSpacing(4)
            column.addWidget(QtWidgets.QLabel(label))
            column.addWidget(widget)
            row.addLayout(column,1)
        timing.addRow(row)
        timing.addRow(self.seconds)
        self.before,self.after = spin(shot.handles_before),spin(shot.handles_after)
        handles = QtWidgets.QHBoxLayout()
        handles.setSpacing(8)
        handles.addWidget(self.before,1)
        handles.addWidget(QtWidgets.QLabel('before / after'))
        handles.addWidget(self.after,1)
        timing.addRow('Handles',handles)
        render_form = form_section(general,'Render frame range')
        self.full_render_range = QtWidgets.QCheckBox('Use full shot range')
        self.full_render_range.setToolTip('Render the entire shot, including any handles. Disable to render a specific inclusive interval.')
        self.full_render_range.setChecked(shot.render_start is None)
        render_form.addRow(self.full_render_range)
        self.render_start,self.render_end = (spin(value,-100000) for value in shot.render_range)
        render_row = QtWidgets.QHBoxLayout()
        render_row.setSpacing(8)
        for label,widget in (('Start',self.render_start),('End',self.render_end)):
            render_row.addWidget(QtWidgets.QLabel(label));render_row.addWidget(widget,1)
        render_form.addRow(render_row)
        self.full_render_range.toggled.connect(self.render_timing)
        self.before.valueChanged.connect(self.render_timing)
        self.after.valueChanged.connect(self.render_timing)
        from .settings_ui import SettingsFields
        scene=adopted
        overrides=DisclosureSection('Overrides')
        if not is_new:
            action_row=QtWidgets.QHBoxLayout()
            button('Copy settings',self.copy_settings,action_row)
            self.paste_settings_btn=button('Paste settings',self.paste_settings,action_row)
            self.paste_settings_btn.setEnabled(_SETTINGS_CLIPBOARD is not None)
            button('Copy from shot...',self.copy_render,action_row)
            overrides.fields.addLayout(action_row)
        self.settings=SettingsFields(scene,root,shot)
        overrides.fields.addWidget(self.settings)
        overrides.set_expanded(bool(shot.overrides or shot.width or shot.pixel_aspect))
        general.addWidget(overrides)
        self.description = QtWidgets.QPlainTextEdit(shot.description)
        self.description.setTabChangesFocus(True)
        self.obj_camera = QtWidgets.QLineEdit(shot.obj_camera, self)
        if not is_new:
            camera_form = form_section(general,'Camera source')
            self.obj_camera.setPlaceholderText('Empty = use the LOP camera')
            camera_row = QtWidgets.QHBoxLayout()
            camera_row.setContentsMargins(0,0,0,0)
            camera_row.setSpacing(6)
            camera_row.addWidget(self.obj_camera,1)
            sel_btn = button('Select...',self.browse_obj_camera,camera_row)
            clr_btn = button('Clear',self.obj_camera.clear,camera_row)
            for b in (sel_btn, clr_btn):
                b.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
            camera_form.addRow('OBJ camera',camera_row)
        else:
            self.obj_camera.hide()
        self.description.setPlaceholderText('Description of this shot...')
        self.description.setMaximumHeight(90)
        description_form = form_section(general,'Description')
        description_form.addRow(self.description)
        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        self.message.setProperty('soulshotText','secondary')
        self.message.hide()
        layout.addWidget(self.message)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Save |
                                             QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Save).setText('Add Shot' if is_new else 'Save Changes')
        buttons.accepted.connect(self.check_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)
        general.addStretch(1)
        self.start.valueChanged.connect(self.timing)
        self.duration.valueChanged.connect(self.timing)
        self.end.valueChanged.connect(self.from_end)
        self.timing()
        self.name.setFocus()

    def _set_message(self, text):
        self.message.setText(text)
        self.message.setVisible(bool(text))

    @guarded
    def browse_obj_camera(self):
        curr_text = self.obj_camera.text().strip()
        with ui_style.modal(CameraChooserDialog(self, curr_text)) as dialog:
            if dialog.exec() and dialog.selected_path:
                from .cameras import validate_source
                validate_source(dialog.selected_path)
                self.obj_camera.setText(dialog.selected_path)

    @guarded
    def copy_settings(self):
        global _SETTINGS_CLIPBOARD
        overrides = self.settings.values()
        checked = {k: self.settings.toggles[k].isChecked() for k in self.settings.toggles}
        _SETTINGS_CLIPBOARD = {
            'overrides': copy.deepcopy(overrides),
            'checked': checked,
            'source_name': self.original.name
        }
        self._set_message(f"Copied render settings from {self.original.name}.")
        if hasattr(self, 'paste_settings_btn'):
            self.paste_settings_btn.setEnabled(True)

    @guarded
    def paste_settings(self):
        global _SETTINGS_CLIPBOARD
        if not _SETTINGS_CLIPBOARD:
            return
        overrides = _SETTINGS_CLIPBOARD['overrides']
        checked = _SETTINGS_CLIPBOARD['checked']
        for key, widget in self.settings.controls.items():
            toggle = self.settings.toggles.get(key)
            if toggle is not None and key in checked and toggle.isEnabled():
                toggle.setChecked(checked[key])
            if key in overrides:
                self.settings.set_value(widget, overrides[key])
            elif '.' in key:
                group, name = key.split('.', 1)
                if group in overrides and isinstance(overrides[group], dict) and name in overrides[group]:
                    self.settings.set_value(widget, overrides[group][name])
        self.settings.denoise_state()
        self._set_message(f"Pasted render settings from {_SETTINGS_CLIPBOARD.get('source_name', 'clipboard')}.")

    @guarded
    def copy_render(self):
        project = h.load(self.root)
        shots = [s for s in project.shots if s.id != self.original.id]
        if not shots:
            return
        name, ok = QtWidgets.QInputDialog.getItem(self, 'Copy render settings', 'Source shot', [s.name for s in shots], 0, False)
        if not ok:
            return
        source = next(s for s in shots if s.name == name)
        from .settings import resolve_shot_settings
        effective = resolve_shot_settings(project, source)
        eligible = {'karma.engine', 'karma.samples', 'karma.min_samples', 'karma.variance_threshold',
                    'karma.denoise', 'karma.denoiser', 'crypto.primitives', 'crypto.materials'}
        for key, widget in self.settings.controls.items():
            if not (key in eligible or key.startswith('aovs.')):
                continue
            toggle = self.settings.toggles.get(key)
            should_check = key in source.overrides
            if toggle is not None and toggle.isEnabled():
                toggle.setChecked(should_check)
            if should_check:
                group, prop = key.split('.', 1)
                self.settings.set_value(widget, effective[group][prop])
        self.settings.denoise_state()
        self._set_message(f"Loaded render settings from {source.name}. Click Save Changes to apply.")

    def timing(self):
        with QtCore.QSignalBlocker(self.end):
            self.end.setValue(self.start.value()+self.duration.value()-1)
        self.seconds.setText(f"{self.duration.value()/self.scene_fps:.3f} seconds")
        self.render_timing()

    def render_timing(self):
        full=self.full_render_range.isChecked()
        self.render_start.setEnabled(not full);self.render_end.setEnabled(not full)
        if full:
            self.render_start.setValue(self.start.value()-self.before.value())
            self.render_end.setValue(self.end.value()+self.after.value())

    def from_end(self):
        with QtCore.QSignalBlocker(self.duration):
            self.duration.setValue(max(1,self.end.value()-self.start.value()+1))
        self.timing()

    def value(self):
        overrides=self.settings.values()
        overrides={**self.original.overrides, **overrides}
        for key,toggle in self.settings.toggles.items():
            if not toggle.isChecked():overrides.pop(key,None)
        name=self.name.text().strip()
        try:key=slug(name)
        except ValueError:key=self.original.key
        return replace(self.original, name=name, key=key, start=self.start.value(),
                       duration=self.duration.value(), description=self.description.toPlainText(),
                       status=self.status.currentData(),
                       render_start=None if self.full_render_range.isChecked() else self.render_start.value(),
                       render_end=None if self.full_render_range.isChecked() else self.render_end.value(),
                       handles_before=self.before.value(), handles_after=self.after.value(),
                       width=0,height=0,pixel_aspect=0.0,overrides=overrides,
                       obj_camera=self.obj_camera.text().strip())

    @guarded
    def check_accept(self):
        value=self.value();value.validate()
        from .settings import resolve_shot_settings
        resolve_shot_settings(h.load(self.root),value)
        from .cameras import validate_source
        validate_source(self.obj_camera.text().strip())
        self.accept()


class DisclosureHeader(QtWidgets.QAbstractButton):
    """Paint literal text and an arrow; avoid Houdini's checkable-button skin."""
    def __init__(self,title):
        super().__init__()
        self.setText(title);self.setAccessibleName(title)
        font=self.font();font.setBold(True);self.setFont(font)
        self.setCheckable(True);self.setChecked(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,QtWidgets.QSizePolicy.Policy.Fixed)
        self.toggled.connect(lambda _:self.update())

    def sizeHint(self):
        metrics=self.fontMetrics()
        return QtCore.QSize(metrics.horizontalAdvance(self.text())+76,max(34,metrics.height()+16))

    def paintEvent(self,event):
        painter=QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        colors=ui_style.colors(self)
        color=colors['text']
        if self.underMouse():
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(colors['surface_elevated'])
            painter.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(2,2,-2,-2),8.0,8.0)
        if self.hasFocus():
            painter.setPen(QtGui.QPen(colors['accent'],1))
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(1.5,1.5,-1.5,-1.5),8.0,8.0)
        if self.isChecked():
            painter.setPen(QtGui.QPen(colors['border_subtle'],1))
            painter.drawLine(QtCore.QPointF(10,self.height()-0.5),QtCore.QPointF(self.width()-10,self.height()-0.5))
        painter.setPen(QtCore.Qt.PenStyle.NoPen);painter.setBrush(colors['muted'])
        cy=self.height()/2
        x=self.width()-18
        if self.isChecked():points=[(x,cy-2),(x+8,cy-2),(x+4,cy+3)]
        else:points=[(x+2,cy-4),(x+2,cy+4),(x+7,cy)]
        painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x,y) for x,y in points]))
        ui_style.section_glyph(painter,QtCore.QRectF(11,cy-7,14,14),self.text(),color)
        painter.setPen(color)
        painter.drawText(self.rect().adjusted(34,0,-28,0),QtCore.Qt.AlignmentFlag.AlignLeft|QtCore.Qt.AlignmentFlag.AlignVCenter,self.text())


class DisclosureSection(QtWidgets.QWidget):
    def __init__(self,title):
        super().__init__()
        self.setProperty('soulshotSection',True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground,True)
        layout=QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        self.header=DisclosureHeader(title)
        self.header.setToolTip('Expand or collapse this section.')
        self.body=QtWidgets.QWidget()
        self.fields=QtWidgets.QVBoxLayout(self.body)
        self.fields.setContentsMargins(14,10,14,14);self.fields.setSpacing(8)
        layout.addWidget(self.header);layout.addWidget(self.body)
        self.header.toggled.connect(self.set_expanded)

    def set_expanded(self,expanded):
        if self.header.isChecked()!=expanded:
            with QtCore.QSignalBlocker(self.header):self.header.setChecked(expanded)
        self.body.setVisible(expanded);self.header.update()


def disclosure_form(layout,title):
    section=DisclosureSection(title);layout.addWidget(section)
    form=QtWidgets.QFormLayout();ui_style.configure_form(form);section.fields.addLayout(form)
    return form


class AOVDialog(QtWidgets.QDialog):
    def __init__(self,parent,root,shot_id=None):
        super().__init__(parent)
        ui_style.install(self)
        project=h.load(root)
        if not project.shots:raise ValueError('Add a shot before configuring project AOVs.')
        shot_id=shot_id or project.active or project.shots[0].id
        self.root,self.shot_id=root,shot_id
        self.setWindowTitle(project.name+' - Project AOVs')
        self.resize(520,620)
        layout=ui_style.dialog_layout(self)
        dialog_heading(layout,project.name+' - Project AOVs','Project AOVs and Cryptomattes apply to every shot and are inherited by new shots.')
        scroll=QtWidgets.QScrollArea();scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        content=QtWidgets.QWidget();fields_layout=QtWidgets.QVBoxLayout(content)
        fields_layout.setContentsMargins(0,0,4,0);fields_layout.setSpacing(10)
        scroll.setWidget(content);layout.addWidget(scroll,1)
        self.fields={}
        groups={}
        native=h.tagged(root,'render_native:'+shot_id)
        aovs.discover(root,shot_id)
        for name,label,on in aovs.available(root,shot_id):
            parm=native.parm(name)
            folders=parm.containingFolders() if hasattr(parm,'containingFolders') else ()
            title=folders[-1] if folders else 'AOVs'
            if title not in groups:
                group=DisclosureSection(title)
                groups[title]=group.fields
                fields_layout.addWidget(group)
            check=QtWidgets.QCheckBox(label);check.setChecked((project.global_aovs or {}).get(name,on))
            check.setToolTip(name)
            groups[title].addWidget(check);self.fields[name]=check
        fields_layout.addStretch(1)
        prim,mat=(aovs.crypto_state(root,shot_id) if project.global_aovs is None else
                  (project.crypto_primitives,project.crypto_materials))
        self.primitives=QtWidgets.QCheckBox('Cryptomatte primitives');self.primitives.setChecked(prim)
        self.materials=QtWidgets.QCheckBox('Cryptomatte materials');self.materials.setChecked(mat)
        layout.addWidget(self.primitives);layout.addWidget(self.materials)
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Save|QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)

    @guarded
    def save(self):
        aovs.apply(self.root,self.shot_id,{k:c.isChecked() for k,c in self.fields.items()},
                   self.primitives.isChecked(),self.materials.isChecked())
        self.accept()


class _FlexibleScrollArea(QtWidgets.QScrollArea):
    """Scrollable sidebar page that lets short docks shrink freely."""
    def __init__(self, content, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)
        self.setWidget(content)

    def minimumSizeHint(self):
        return QtCore.QSize(0, 48)


class _SidebarSplitterHandle(QtWidgets.QSplitterHandle):
    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self.setMouseTracking(True)
        self._hovered = False
        self.setToolTip('Drag to resize sidebar — double-click to collapse or expand')

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event):
        splitter = self.splitter()
        if hasattr(splitter, 'toggle_sidebar'):
            splitter.toggle_sidebar()
        event.accept()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        c = ui_style.colors(self)
        grip_h = min(36, max(16, self.height() // 5))
        rect = QtCore.QRectF((self.width() - 3.0) / 2.0, (self.height() - grip_h) / 2.0, 3.0, float(grip_h))
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(c['accent'] if self._hovered else c['border_strong'])
        painter.drawRoundedRect(rect, 1.5, 1.5)


class _SidebarSplitter(QtWidgets.QSplitter):
    def createHandle(self):
        return _SidebarSplitterHandle(self.orientation(), self)

    def toggle_sidebar(self):
        sizes = self.sizes()
        if len(sizes) < 2:
            return
        if sizes[1] > 0:
            self._saved_sidebar_width = sizes[1]
            self.setSizes([sum(sizes), 0])
        else:
            target = getattr(self, '_saved_sidebar_width', None) or getattr(self, '_default_sidebar_width', 280)
            total = max(sum(sizes), target + 200)
            self.setSizes([max(140, total - target), target])


class Panel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty('soulshot_panel', True)
        self.setMinimumSize(0, 0)
        self._refreshing = False
        from .shortcuts import install
        install()
        from .hud import install as install_hud
        install_hud()
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8,8,8,8)
        self.splitter = _SidebarSplitter(QtCore.Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(8)
        layout.addWidget(self.splitter)
        self._editing_checks = False
        self._refresh_pending = False
        sidebar = QtWidgets.QWidget()
        sidebar.setMinimumSize(0, 0)
        side = QtWidgets.QVBoxLayout(sidebar)
        side.setContentsMargins(2,0,0,0)
        side.setSpacing(6)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setTabBar(ui_style.MinimalTabBar(self.tabs))
        self.tabs.setMinimumSize(0, 0)
        self.tabs.setUsesScrollButtons(True)
        side.addWidget(self.tabs,1)
        scene_page = QtWidgets.QWidget()
        scene = QtWidgets.QVBoxLayout(scene_page)
        scene.setContentsMargins(8,8,8,8)
        scene.setSpacing(7)
        self.tabs.addTab(_FlexibleScrollArea(scene_page),'Scene')
        self.scene_name = QtWidgets.QLabel('Not initialized')
        self.scene_name.setWordWrap(True)
        ui_style.heading(self.scene_name)
        scene.addWidget(self.scene_name)
        self.initialize_button = button('Initialize SoulShot',self.initialize_scene,scene)
        ui_style.primary(self.initialize_button,hero=True)
        self.scene_menu = button('Scene settings...',self.scene_settings,scene)
        ui_style.contrast(self.scene_menu)
        maintenance = self.maintenance = QtWidgets.QGroupBox('Scene tools')
        tools = QtWidgets.QVBoxLayout(maintenance)
        tools.setContentsMargins(8,8,8,8)
        tools.setSpacing(6)
        button('Update',self.update_pipeline,tools)
        button('Export FBX cameras...',self.export_fbx_cameras,tools)
        button('Validate scene',self.validate,tools)
        scene.addWidget(maintenance)
        scene.addStretch(1)
        self.delete_project_button = button('Delete Project Data',self.delete_project_data,scene)
        ui_style.danger(self.delete_project_button)
        self.delete_project_button.setToolTip('Reset SoulShot initialization and metadata. Keeps all nodes, connections and files.')
        self.shot_controls = QtWidgets.QWidget()
        controls = QtWidgets.QVBoxLayout(self.shot_controls)
        controls.setContentsMargins(8,8,8,8)
        controls.setSpacing(7)
        self.tabs.addTab(_FlexibleScrollArea(self.shot_controls),'Shots')
        shots_heading = QtWidgets.QLabel('Shots');ui_style.heading(shots_heading);controls.addWidget(shots_heading)
        controls.addWidget(QtWidgets.QLabel('Active shot'))
        activebar = QtWidgets.QHBoxLayout()
        activebar.setContentsMargins(0,0,0,0)
        activebar.setSpacing(6)
        self.active = combo_box()
        self.active.setMinimumWidth(60)
        if hasattr(self.active,'setSizeAdjustPolicy'):
            self.active.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        activebar.addWidget(self.active,1)
        self.prev_button = button('<',lambda: self.step(-1),activebar)
        self.prev_button.setToolTip('Previous shot')
        ui_style.compact_button(self.prev_button)
        self.next_button = button('>',lambda: self.step(1),activebar)
        self.next_button.setToolTip('Next shot')
        ui_style.compact_button(self.next_button)
        controls.addLayout(activebar)
        self.table = QtWidgets.QTreeWidget()
        self.table.setObjectName('soulshotTable')
        self.table.setHeaderLabels(['Shot','Frames','Render range','Duration','Status','Description','Render queue','Comp queue','Preview','Edit'])
        self.bulk_row=QtWidgets.QTreeWidgetItem(['All shots'])
        self.bulk_row.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
        fm = self.table.fontMetrics()
        self.bulk_row.setSizeHint(0,QtCore.QSize(0,max(28,fm.height()+10)+6))
        self.table.addTopLevelItem(self.bulk_row)
        self.table.setItemDelegate(CenteredChecks(self.table))
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.table.setUniformRowHeights(True)
        self.table.header().setStretchLastSection(False)
        self.table.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0,max(120,fm.horizontalAdvance('Shot_000_AAA')+26))
        self.table.setColumnWidth(1,max(84,fm.horizontalAdvance('10000-10100')+18))
        self.table.setColumnWidth(RENDER_RANGE_COLUMN,max(108,fm.horizontalAdvance('Render range')+30))
        self.table.setColumnWidth(3,max(76,fm.horizontalAdvance('Duration')+26))
        self.table.setColumnWidth(STATUS_COLUMN,max(128,fm.horizontalAdvance('In Progress')+44))
        self.table.headerItem().setToolTip(RENDER_RANGE_COLUMN,'Double-click to adjust the inclusive render frame range.')
        self.table.header().setSectionResizeMode(DESCRIPTION_COLUMN,QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.header().setSectionResizeMode(EDIT_COLUMN, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemDoubleClicked.connect(self.edit_cell)
        self.table.setToolTip("Double-click a shot to edit details and description.")
        self.table.itemClicked.connect(self.row_clicked)
        self.table.itemChanged.connect(self.batch_changed)
        check_columns=(RENDER_COLUMN,COMP_COLUMN,PREVIEW_COLUMN)
        width=max(fm.horizontalAdvance(self.table.headerItem().text(c))+28 for c in check_columns)
        for c in check_columns:
            self.table.header().setSectionResizeMode(c,QtWidgets.QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(c,width)
        self.table.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,QtWidgets.QSizePolicy.Policy.Expanding)
        self.table.setMinimumSize(140,0)
        self.splitter.addWidget(self.table)
        add_button=button('Add shot',self.add_shot,controls)
        ui_style.primary(add_button,hero=True)
        self.import_csv_button=button('Import / Update CSV...',self.import_csv,controls)
        ui_style.contrast(self.import_csv_button)
        self.import_csv_button.setToolTip('Import new shots or update existing shot durations and descriptions from a CSV')
        self.restore_defaults_button=button('Restore section defaults...',self.restore_defaults,controls)
        self.edit_shot_button=button('Edit shot',self.edit_shot,controls)
        self.outputs_button=button('Open output folder',self.outputs,controls)
        controls.addStretch(1)
        self.show_omitted=QtWidgets.QCheckBox('Show omitted')
        self.show_omitted.setChecked(True)
        self.show_omitted.setToolTip('Show or hide shots marked Omitted in the shot table')
        self.show_omitted.toggled.connect(lambda *_: self.refresh())
        self.show_omitted.setVisible(False)
        controls.addWidget(self.show_omitted)
        batch_page = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(batch_page)
        bl.setContentsMargins(8,8,8,8)
        bl.setSpacing(7)
        self.tabs.addTab(_FlexibleScrollArea(batch_page),'Batch')
        batch_heading = QtWidgets.QLabel('Batch');ui_style.heading(batch_heading);bl.addWidget(batch_heading)
        render_row=QtWidgets.QHBoxLayout()
        render_row.addWidget(QtWidgets.QLabel('Render mode'))
        self.render_mode=combo_box()
        self.render_mode.addItem('Final','final')
        self.render_mode.addItem('Preview','preview')
        self.render_mode.currentIndexChanged.connect(self.save_render_mode)
        render_row.addWidget(self.render_mode,1)
        bl.addLayout(render_row)
        from . import farm as farm_mod
        from .farm_ui import FarmStatusPoller
        target_row=QtWidgets.QHBoxLayout()
        target_row.addWidget(QtWidgets.QLabel('Target'))
        self.farm_backend=combo_box()
        for key,label in farm_mod.backend_choices():
            self.farm_backend.addItem(label,key)
        self.farm_backend.currentIndexChanged.connect(self.save_farm_backend)
        target_row.addWidget(self.farm_backend,1)
        bl.addLayout(target_row)
        self.farm_summary=QtWidgets.QLabel()
        self.farm_summary.setWordWrap(True)
        self.farm_summary.setProperty('soulshotText','secondary')
        bl.addWidget(self.farm_summary)
        farm_btn_row=QtWidgets.QHBoxLayout()
        self.farm_settings_button=button('Farm Settings...',self.open_farm_settings,farm_btn_row)
        self.cancel_farm_button=button('Cancel Farm Job',self.cancel_farm_job,farm_btn_row)
        self.cancel_farm_button.setVisible(False)
        bl.addLayout(farm_btn_row)
        self.submit_button=button('Submit Render',self.submit,bl)
        ui_style.primary(self.submit_button,hero=True)
        hint = QtWidgets.QLabel('Render and Comp checkboxes determine Final jobs. Preview always runs locally.')
        hint.setWordWrap(True)
        hint.setProperty('soulshotText','secondary')
        bl.addWidget(hint)
        bl.addStretch(1)
        self._farm_receipt=None
        self._farm_poller=FarmStatusPoller(self)
        self._farm_poller.polled.connect(self._on_farm_status)
        from .asset_ui import CharactersPage
        self.characters_page=CharactersPage(self)
        self.tabs.addTab(self.characters_page,'Characters')
        self.tabs.currentChanged.connect(self.asset_tab_changed)
        self.message = QtWidgets.QLabel('Initialize SoulShot to add shots to this HIP.')
        self.message.setWordWrap(True)
        self.message.setProperty('soulshotText','footer')
        self.message.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        side.addWidget(self.message)
        self._sidebar=sidebar
        self.splitter.addWidget(sidebar)
        self.splitter.setCollapsible(0,False)
        self.splitter.setCollapsible(1,True)
        self.splitter.setStretchFactor(0,1)
        self.splitter.setStretchFactor(1,0)
        # Size to the native tab labels, not the largest page's sizeHint.
        self.preview_timer=QtCore.QTimer(self)
        self.preview_timer.setInterval(1000)
        self.preview_timer.timeout.connect(self.preview_progress)
        self.navigation_shortcut = QtGui.QShortcut(QtGui.QKeySequence('Shift+Q'),self)
        self.navigation_shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.navigation_shortcut.activated.connect(self._shortcut_navigation)
        from . import shortcuts
        for seq,slot in (('Alt+Q',shortcuts.open_navigation),('Alt+W',shortcuts.open_shot_wheel),('Alt+E',shortcuts.open_context_wheel)):
            sc=QtGui.QShortcut(QtGui.QKeySequence(seq),self)
            sc.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(slot)
        self.active.currentIndexChanged.connect(self.activate)
        h.subscribe(self)
        ui_style.install(self,track_sections=True).changed.connect(self.theme_changed)
        sidebar_width=self._sync_sidebar_width()
        self.splitter.setSizes([900,sidebar_width])
        self.refresh()

    def _sync_sidebar_width(self):
        ideal=max(250,self.tabs.tabBar().sizeHint().width()+24)
        self._sidebar_ideal_width=ideal
        self.splitter._default_sidebar_width=ideal
        self._sidebar.setMinimumWidth(0)
        self._sidebar.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred,QtWidgets.QSizePolicy.Policy.Expanding)
        return ideal

    def theme_changed(self):
        if not isValid(self):
            return
        self._sync_sidebar_width()
        self.table.viewport().update()
        try:
            root=h.scene_root()
            if root is not None:
                from .theme import sync_project
                sync_project(root)
        except Exception:
            pass

    def asset_tab_changed(self,index):
        if self.tabs.widget(index) is self.characters_page:self.characters_page.refresh()

    def root(self):
        root = h.scene_root()
        if root is None:
            raise ValueError('Initialize SoulShot in this HIP first.')
        return root

    def current(self):
        project = h._read(self.root())
        shot = project.find_shot(self.active.currentData())
        if shot is None:
            raise ValueError('No active shot selected.')
        return shot

    def schedule_refresh(self):
        if self._refresh_pending or not isValid(self):
            return
        self._refresh_pending = True
        def apply():
            if not isValid(self):
                return
            self._refresh_pending = False
            self.refresh()
        QtCore.QTimer.singleShot(0,apply)

    def refresh(self, *_):
        if not isValid(self):
            return
        if self._editing_checks:
            self.schedule_refresh()
            return
        if self._refreshing:
            return
        self._refreshing = True
        try:
            selected = {i.data(0,QtCore.Qt.ItemDataRole.UserRole) for i in self.table.selectedItems()}
            roots = h.projects()
            ready = len(roots) == 1
            root=roots[0] if ready else None
            damaged = False
            view_signature=None
            if ready:
                from . import graph
                try:
                    view_signature=(root.sessionId(),root.userData(h.DATA),root.userData('soulshot.ui_render_mode'),self.show_omitted.isChecked())
                except getattr(hou,'ObjectWasDeleted',RuntimeError):
                    roots = []
                    ready = False
                    root = None
                if view_signature is not None and view_signature==getattr(self,'_view_signature',None):return
                if ready:
                    try:
                        aovs.watch(root);graph.watch(root)
                    except getattr(hou,'ObjectWasDeleted',RuntimeError):
                        roots = []
                        ready = False
                        root = None
            if ready:
                try:
                    project=h._read(root)
                except Exception:
                    ready = False
                    damaged = True
            has_shots = bool(ready and project.shots)
            self.initialize_button.setVisible(not roots)
            self.scene_menu.setVisible(ready)
            self.maintenance.setEnabled(ready)
            self.delete_project_button.setEnabled(bool(roots))
            self.bulk_row.setHidden(not has_shots)
            for idx in (1,2,3):
                self.tabs.setTabEnabled(idx,ready)
            if not ready:
                self.tabs.setCurrentIndex(0)
            self.table.setEnabled(ready)
            self.scene_name.setText(project.name if ready else 'Not initialized')
            if damaged:
                self.scene_name.setText('Project data needs recovery')
                self.message.setText('Use Delete Project Data to reset SoulShot, then initialize again. Your nodes will be kept.')
            elif len(roots) > 1:
                self.scene_name.setText('Multiple legacy scenes')
                self.message.setText(h.LEGACY_SCENES_MESSAGE)
            elif not roots:
                self.message.setText('Initialize SoulShot to add shots to this HIP. Save the HIP to keep your settings and shots.')
            for widget in (self.active,self.prev_button,self.next_button,self.edit_shot_button,
                           self.restore_defaults_button,self.outputs_button,self.submit_button):
                widget.setEnabled(has_shots)
            self.import_csv_button.setEnabled(ready)
            items = {self.table.topLevelItem(i).data(0,QtCore.Qt.ItemDataRole.UserRole):self.table.topLevelItem(i)
                     for i in range(self.table.topLevelItemCount()) if self.table.topLevelItem(i) is not self.bulk_row}
            with QtCore.QSignalBlocker(self.table):
                retained = set()
                bulk_sized = False
                with QtCore.QSignalBlocker(self.active):
                    if not ready:
                        self.active.clear();self._shot_menu_signature=None
                    if ready:
                        ordered=sorted(project.shots,key=shot_sort_key)
                        signature=(root.sessionId(),tuple((shot.name,shot.id) for shot in ordered))
                        if signature!=getattr(self,'_shot_menu_signature',None) or self.active.count()!=len(ordered):
                            self.active.clear()
                            for shot in ordered:self.active.addItem(shot.name,shot.id)
                            self._shot_menu_signature=signature
                        if getattr(self,'_theme_root',None)!=root.sessionId():
                            from .theme import sync_project
                            from . import farm as farm_mod
                            sync_project(root);self._theme_root=root.sessionId()
                            try:
                                saved_receipt=farm_mod.load_receipt(root)
                                if saved_receipt is not None and self._farm_receipt is None:
                                    self._farm_receipt=saved_receipt
                                    self.cancel_farm_button.setVisible(True)
                                    self.preview_timer.setInterval(5000)
                                    self.preview_timer.start()
                            except Exception:
                                pass
                        with QtCore.QSignalBlocker(self.render_mode):
                            self.render_mode.setCurrentIndex(1 if root.userData('soulshot.ui_render_mode')=='preview' else 0)
                        self._sync_farm_controls(project)
                        if self.tabs.currentWidget() is self.characters_page and not self.characters_page.busy:self.characters_page.refresh()
                        omitted_count = sum(1 for s in project.shots if workflow.is_omitted(s.status))
                        self.show_omitted.setText(f'Show omitted ({omitted_count})' if omitted_count else 'Show omitted')
                        self.show_omitted.setVisible(bool(omitted_count))
                        show_omitted = self.show_omitted.isChecked()
                        visible_row = 0
                        for row,shot in enumerate(ordered):
                            item = items.get(shot.id)
                            if item is None:
                                item = QtWidgets.QTreeWidgetItem()
                                item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
                                self.table.insertTopLevelItem(row+1,item)
                            elif self.table.indexOfTopLevelItem(item) != row+1:
                                self.table.takeTopLevelItem(self.table.indexOfTopLevelItem(item))
                                self.table.insertTopLevelItem(row+1,item)
                            retained.add(shot.id)
                            omitted = workflow.is_omitted(shot.status)
                            hidden = omitted and not show_omitted
                            item.setHidden(hidden)
                            if not hidden:
                                is_alt = (visible_row % 2 == 1)
                                visible_row += 1
                            else:
                                is_alt = False
                            if item.data(0, ALT_ROW_ROLE) != is_alt:
                                for column in range(self.table.columnCount()):item.setData(column,ALT_ROW_ROLE,is_alt)
                            for column,text in enumerate((shot.name,f'{shot.start}-{shot.end}',
                                                          f'{shot.render_range[0]}-{shot.render_range[1]}',f'{shot.duration}f')):
                                if item.text(column) != text:
                                    item.setText(column,text)
                            item.setToolTip(RENDER_RANGE_COLUMN,'Double-click to edit. '+('Full shot range' if shot.render_start is None else 'Custom render interval'))
                            item.setToolTip(1,f'Shot: {shot.start}-{shot.end}\nRender: {shot.render_range[0]}-{shot.render_range[1]} (inclusive)')
                            if item.data(0,QtCore.Qt.ItemDataRole.UserRole) != shot.id:
                                item.setData(0,QtCore.Qt.ItemDataRole.UserRole,shot.id)
                            status_label = workflow.label(shot.status)
                            if item.text(STATUS_COLUMN) != status_label:
                                item.setText(STATUS_COLUMN,status_label)
                            if item.data(STATUS_COLUMN,QtCore.Qt.ItemDataRole.UserRole) != status_label:
                                item.setData(STATUS_COLUMN,QtCore.Qt.ItemDataRole.UserRole,status_label)
                            item.setToolTip(STATUS_COLUMN,'Click to change workflow status. Omitting turns off Render/Comp/Preview while keeping nodes and outputs.')
                            cam_info = shot.obj_camera or shot.camera or 'Not assigned'
                            col0_tip = (shot.description.strip() + '\nCamera: ' + cam_info) if shot.description.strip() else ('Camera: ' + cam_info)
                            item.setToolTip(0,ui_style.escape_tooltip(col0_tip))
                            edit_cell=self.table.itemWidget(item,EDIT_COLUMN)
                            if edit_cell is None:
                                edit_cell=QtWidgets.QWidget()
                                edit_layout=QtWidgets.QVBoxLayout(edit_cell)
                                edit_layout.setContentsMargins(6,3,6,3)
                                edit_layout.setSpacing(0)
                                edit_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
                                edit_button=QtWidgets.QToolButton(edit_cell)
                                edit_button.setObjectName('soulshotEdit')
                                edit_button.setText('Edit')
                                edit_button.setAutoRaise(False)
                                edit_button.setMinimumWidth(58)
                                edit_button.setToolTip('Edit shot timing, camera source, resolution and description')
                                font=edit_button.font();font.setBold(True);edit_button.setFont(font)
                                edit_button.clicked.connect(lambda checked=False,sid=shot.id:self.edit_by_id(sid))
                                edit_layout.addWidget(edit_button)
                                self.table.setItemWidget(item,EDIT_COLUMN,edit_cell)
                            else:
                                edit_button=edit_cell.findChild(QtWidgets.QToolButton,'soulshotEdit')
                            # Let the button's font metrics determine a crisp, centered row height.
                            row_height=max(28,edit_button.fontMetrics().height()+10)
                            edit_button.setFixedHeight(row_height)
                            item.setSizeHint(0,QtCore.QSize(0,row_height+6))
                            if not bulk_sized:
                                self.bulk_row.setSizeHint(0,QtCore.QSize(0,row_height+6))
                                bulk_sized=True
                            active=shot.id==project.active
                            if item.data(0, ACTIVE_ROLE) != active:
                                for column in range(self.table.columnCount()):item.setData(column,ACTIVE_ROLE,active)
                            if item.data(0, OMITTED_ROLE) != omitted:
                                for column in range(self.table.columnCount()):item.setData(column,OMITTED_ROLE,omitted)
                            description_text = ' '.join(shot.description.splitlines()).strip()
                            if item.text(DESCRIPTION_COLUMN) != description_text:
                                item.setText(DESCRIPTION_COLUMN,description_text)
                            item.setToolTip(DESCRIPTION_COLUMN,ui_style.escape_tooltip(shot.description) if shot.description else 'Double-click to add a description.')
                            for column,enabled in ((RENDER_COLUMN,shot.render_enabled),(COMP_COLUMN,shot.comp_enabled),(PREVIEW_COLUMN,shot.preview_enabled)):
                                target_state = QtCore.Qt.CheckState.Checked if enabled else QtCore.Qt.CheckState.Unchecked
                                if item.checkState(column) != target_state:
                                    item.setCheckState(column,target_state)
                            item.setToolTip(RENDER_COLUMN,'Include this shot in rendering')
                            item.setToolTip(COMP_COLUMN,'Process this shot in compositing')
                            item.setToolTip(PREVIEW_COLUMN,'Include this shot in the combined Houdini VK scene preview')
                            item.setSelected(shot.id in selected)
                        self.active.setCurrentIndex(self.active.findData(project.active))
                        aov_warn = root.userData('soulshot.aov_warning')
                        if not project.shots:
                            shot_count_text = 'No shots yet — use Add shot or Import / Update CSV...'
                        elif omitted_count:
                            shot_count_text = f"{len(project.shots) - omitted_count} active / {len(project.shots)} shots ({omitted_count} omitted)"
                        else:
                            shot_count_text = f"{len(project.shots)} shots"
                        summary_line = f"{shot_count_text}  -  {project.fps:g} fps  -  {project.output_root}"
                        if aov_warn:
                            summary_line += '\n' + aov_warn
                        self.message.setText(summary_line)
                if not ready:
                    self.show_omitted.setVisible(False)
                for shot_id,item in items.items():
                    if shot_id not in retained:
                        self.table.removeItemWidget(item,EDIT_COLUMN)
                        self.table.takeTopLevelItem(self.table.indexOfTopLevelItem(item))
                bulk_pool = ([s for s in project.shots if not workflow.is_omitted(s.status)] or project.shots) if ready else []
                for column,field in ((RENDER_COLUMN,'render_enabled'),(COMP_COLUMN,'comp_enabled'),(PREVIEW_COLUMN,'preview_enabled')):
                    values=[getattr(shot,field) for shot in bulk_pool]
                    state=(QtCore.Qt.CheckState.Checked if values and all(values) else
                           QtCore.Qt.CheckState.PartiallyChecked if any(values) else QtCore.Qt.CheckState.Unchecked)
                    self.bulk_row.setCheckState(column,state)
                    self.bulk_row.setToolTip(column,'Enable or disable this queue for all shots; individual shots remain editable.')
            self._view_signature=view_signature
        finally:
            self._refreshing = False

    @guarded
    def delete_project_data(self):
        answer = QtWidgets.QMessageBox.warning(
            self, 'Delete SoulShot project data?',
            'Forget all SoulShot shots, settings, IDs and initialization data in this HIP?\n\n'
            'All nodes, connections, network boxes and files will stay in place. '
            'Existing SoulShot switches will keep their current input. '
            'You can delete unwanted nodes manually and initialize a new project afterward.',
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel,
            QtWidgets.QMessageBox.StandardButton.Cancel)
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        h.reset_project_data()
        self.refresh()
        self.message.setText('SoulShot project data deleted. All nodes were kept. Ready to initialize again.')

    @guarded
    def initialize_scene(self):
        if h.scene_root() is not None:
            self.refresh()
            return
        with ui_style.modal(SceneDialog(self)) as dialog:
            if dialog.exec():
                h.create_project(dialog.project(), default_shot=False)
                self.refresh()

    @guarded
    def scene_settings(self):
        root = self.root()
        from .settings_houdini import save_scene
        with ui_style.modal(SceneDialog(self,editing=True,root=root)) as dialog:
            if dialog.exec():
                save_scene(root,dialog.project())
                self.refresh()

    @guarded
    def add_shot(self):
        root = self.root()
        project = h.load(root)
        shot = Shot(name=next_shot_name(project.shots),start=project.start)
        with ui_style.modal(ShotDialog(self,root,shot,is_new=True)) as dialog:
            if dialog.exec():
                value = dialog.value()
                # A new shot's output key follows its initial chosen name.
                value.key = slug(value.name)
                h.add_shot(root,value)

    @guarded
    def import_csv(self):
        root = self.root()
        initial = Path(hou.expandString('$HIP'))
        if not initial.is_dir():
            initial = Path.cwd()
        picker = QtWidgets.QFileDialog(self, 'Import SoulStory Shot List CSV', str(initial))
        picker.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog, True)
        picker.setFileMode(QtWidgets.QFileDialog.FileMode.ExistingFile)
        picker.setNameFilter('CSV files (*.csv);;All files (*)')
        picker.setAcceptMode(QtWidgets.QFileDialog.AcceptMode.AcceptOpen)
        with ui_style.modal(picker):
            if not (picker.exec() and picker.selectedFiles()):
                return
            csv_path = picker.selectedFiles()[0]
        parsed = csv_import.parse_csv(csv_path)
        with ui_style.modal(CSVImportDialog(self, root, parsed)) as dialog:
            if not dialog.exec():
                return
            added, updated = dialog.apply()
        self.refresh()
        self.message.setText(
            f'Imported {len(added)} new shot(s)' + (f', updated {len(updated)} existing shot(s)' if updated else '') + ' from CSV.'
        )

    @guarded
    def edit_shot(self):
        root = self.root()
        with ui_style.modal(ShotDialog(self,root,self.current())) as dialog:
            if dialog.exec():h.update_shot(root,dialog.value())

    @guarded
    def edit_cell(self, item, column):
        if item is None or item is self.bulk_row:return
        sid = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if column==STATUS_COLUMN:
            root=self.root();project=h.load(root)
            shot=project.find_shot(sid)
            if shot is None:return
            choices=list(workflow.STATES)
            if shot.status not in choices:choices.append(shot.status)
            value,ok=QtWidgets.QInputDialog.getItem(self,'Shot status',shot.name,choices,choices.index(shot.status),False)
            if ok and value!=shot.status:
                self._set_shot_status(shot.id,value)
            return
        if column==RENDER_RANGE_COLUMN:
            root=self.root();shot=h.load(root).find_shot(sid)
            if shot is None:return
            with ui_style.modal(RenderRangeDialog(self,shot)) as dialog:
                if dialog.exec():
                    start,end=dialog.range_values()
                    updated_shot=replace(h.load(root).shot(sid),render_start=start,render_end=end)
                    h.update_shot(root,updated_shot)
                    h.notify()
                    self.refresh()
            return
        if column==DESCRIPTION_COLUMN:
            root=self.root();project=h.load(root);shot=project.find_shot(sid)
            if shot is None:return
            with ui_style.modal(DescriptionDialog(self,shot)) as dialog:
                if dialog.exec():
                    with hou.undos.group('Edit SoulShot description'):
                        shot.description=dialog.text();h.save(root,project)
                    h.notify()
                    self.refresh()
            return
        if column >= DESCRIPTION_COLUMN:
            return
        root = self.root()
        shot = h.load(root).find_shot(sid)
        if shot is None:return
        with ui_style.modal(ShotDialog(self,root,shot)) as dialog:
            if dialog.exec():h.update_shot(root,dialog.value())

    def show_status_menu(self, item):
        if item is None or item is self.bulk_row:
            return
        root = self.root()
        project = h.load(root)
        shot_id = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        shot = project.find_shot(shot_id)
        if shot is None:
            return
        with ui_style.modal(QtWidgets.QMenu(self.table)) as menu:
            choices = list(workflow.STATES)
            if shot.status not in choices:
                choices.append(shot.status)
            for st in choices:
                action = menu.addAction(st)
                action.setCheckable(True)
                if st == shot.status:
                    action.setChecked(True)
                action.triggered.connect(lambda checked=False, val=st, sid=shot_id: self._set_shot_status(sid, val))
            menu.exec(QtGui.QCursor.pos())

    @guarded
    def _set_shot_status(self, shot_id, new_status):
        h.set_shot_status(self.root(), shot_id, new_status)
        self.refresh()

    @guarded
    def export_fbx_cameras(self):
        root = self.root()
        project = h.load(root)
        if not project.shots:
            self.message.setText("No shots to export cameras for.")
            return
        with ui_style.modal(CameraExportDialog(self, root)) as dialog:
            if dialog.exec():
                count = getattr(dialog, 'exported_count', 0)
                out_dir = getattr(dialog, 'exported_dir', '')
                self.message.setText(f"Exported {count} FBX camera(s) to {out_dir}.")

    @guarded
    def activate(self,*_):
        if not self._refreshing and self.active.currentData():
            shot_id = self.active.currentData()
            h.activate(self.root(),shot_id)
            with QtCore.QSignalBlocker(self.table):
                for i in range(1,self.table.topLevelItemCount()):
                    row=self.table.topLevelItem(i)
                    active=row.data(0,QtCore.Qt.ItemDataRole.UserRole)==shot_id
                    for column in range(self.table.columnCount()):row.setData(column,ACTIVE_ROLE,active)
            if not getattr(self, '_row_activating', False):
                for index in range(self.table.topLevelItemCount()):
                    item = self.table.topLevelItem(index)
                    if item.data(0,QtCore.Qt.ItemDataRole.UserRole) == shot_id:
                        self.table.scrollToItem(item)
                        break

    @guarded
    def batch_changed(self,item,column):
        if item is None or self._refreshing or column not in (RENDER_COLUMN,COMP_COLUMN,PREVIEW_COLUMN):
            return
        self._editing_checks = True
        try:
            shot_id=item.data(0,QtCore.Qt.ItemDataRole.UserRole)
            field={RENDER_COLUMN:'render_enabled',COMP_COLUMN:'comp_enabled',PREVIEW_COLUMN:'preview_enabled'}[column]
            ids=None if item is self.bulk_row else [shot_id]
            h.set_queue_flags(self.root(),ids,field,item.checkState(column)==QtCore.Qt.CheckState.Checked)
        finally:
            self._editing_checks = False
            self.schedule_refresh()

    def row_clicked(self,item,column):
        if item is None or item is self.bulk_row:
            return
        if column == STATUS_COLUMN:
            self.show_status_menu(item)
            return
        if column in (RENDER_COLUMN, COMP_COLUMN, PREVIEW_COLUMN):
            return
        if column == EDIT_COLUMN:
            shot_id = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
            self.edit_by_id(shot_id)
            return
        if column == 0:
            if not self._refreshing:
                self._row_activating = True
                try:
                    self.active.setCurrentIndex(self.active.findData(item.data(0,QtCore.Qt.ItemDataRole.UserRole)))
                finally:
                    self._row_activating = False

    def step(self,delta):
        if self.active.count():
            self.active.setCurrentIndex((self.active.currentIndex()+delta)%self.active.count())

    @guarded
    def navigate(self,role):
        from .pipeline import navigation_role
        target=navigation_role(role)
        node=h.tagged(self.root(),target+self.current().id if target.endswith(':') else target)
        self.show_node(node,preview=True)

    @guarded
    def show_tops(self):
        self.show_node(h.tagged(self.root(),'all_shots'))

    def _shortcut_navigation(self):
        focus=QtWidgets.QApplication.focusWidget()
        if isinstance(focus,(QtWidgets.QLineEdit,QtWidgets.QPlainTextEdit,QtWidgets.QTextEdit)):
            return
        self.open_navigation()

    @guarded
    def open_navigation(self):
        self.current()
        from .radial import NavigationPie
        actions = [(s.label,lambda key=s.key:self.navigate_pipeline(key)) for s in PIPELINE]
        actions.append(('Organize',self.organize_nodes))
        with ui_style.modal(NavigationPie([label for label,_ in actions],self)) as popup:
            popup.show_at(QtGui.QCursor.pos())
            if popup.exec() == QtWidgets.QDialog.DialogCode.Accepted:
                actions[popup.selected][1]()

    def navigate_pipeline(self,key):
        self.navigate(key)

    def show_node(self,node,preview=False):
        focus_node(node,self.message,preview=preview)

    @guarded
    def edit_by_id(self,shot_id):
        root=self.root()
        shot=h.load(root).find_shot(shot_id)
        if shot is None:return
        with ui_style.modal(ShotDialog(self,root,shot)) as dialog:
            if dialog.exec():h.update_shot(root,dialog.value())

    @guarded
    def edit_aovs(self):
        with ui_style.modal(AOVDialog(self,self.root())) as dialog:dialog.exec()

    @guarded
    def restore_defaults(self):
        section,ok=QtWidgets.QInputDialog.getItem(self,'Restore section defaults','Section',
                                               ['Layout','Shading','Lighting','Render settings'],0,False)
        if ok:
            from .sections import defaults
            with hou.undos.group('Restore SoulShot section defaults'):
                if section=='Render settings':
                    h.ensure_native_settings(self.root(),self.current())
                    h.ensure_cryptomatte(self.root(),self.current())
                else:
                    defaults(self.root(),self.current(),section.lower())
                h.organize(self.root())
            self.refresh()

    def _sync_farm_controls(self, project=None):
        from . import farm as farm_mod
        from .settings import resolve_farm_settings
        preview = self.render_mode.currentData() == 'preview'
        if project is None:
            try:
                project = h._read(self.root())
            except Exception:
                project = None
        cfg = resolve_farm_settings(project) if project is not None else {'backend': 'local'}
        backend = 'local' if preview else cfg['backend']
        with QtCore.QSignalBlocker(self.farm_backend):
            idx = self.farm_backend.findData(backend)
            if idx >= 0:
                self.farm_backend.setCurrentIndex(idx)
        self.farm_backend.setEnabled(not preview)
        self.farm_settings_button.setVisible((not preview) and backend != 'local')
        if preview:
            self.farm_summary.setText('Preview flipbooks always run locally.')
        elif project is not None:
            self.farm_summary.setText(farm_mod.format_summary(project))

    def save_render_mode(self,index):
        preview=self.render_mode.currentData()=='preview'
        if not self._refreshing:
            try:
                root=h.scene_root()
                if root is not None:root.setUserData('soulshot.ui_render_mode','preview' if preview else 'final')
            except Exception:
                pass
        self._sync_farm_controls()

    @guarded
    def save_farm_backend(self, index):
        if self._refreshing:
            return
        root = h.scene_root()
        if root is None:
            return
        backend = self.farm_backend.currentData() or 'local'
        project = h.load(root)
        from .settings import resolve_farm_settings
        cfg = resolve_farm_settings(project)
        if cfg['backend'] != backend:
            cfg['backend'] = backend
            project.farm = cfg
            with hou.undos.group('Change SoulShot Render Target'):
                h.save(root, project)
            h.notify()
        self._sync_farm_controls(project)

    @guarded
    def open_farm_settings(self):
        from .farm_ui import FarmSettingsDialog
        root = self.root()
        with ui_style.modal(FarmSettingsDialog(self, root)) as dialog:
            if dialog.exec():
                h.notify()
                self.refresh()

    @guarded
    def cancel_farm_job(self):
        receipt = getattr(self, '_farm_receipt', None)
        if receipt is None:
            return
        from . import farm as farm_mod
        backend = farm_mod.get_backend(receipt.backend)
        backend.cancel(receipt, farm_mod.load_machine_config())
        self.cancel_farm_button.setVisible(False)
        self.preview_timer.stop()
        self._farm_receipt = None
        self.message.setText(f'{backend.label}: cancellation requested.')

    def _on_farm_status(self, text, running):
        if not isValid(self):
            return
        self.message.setText(text)
        self.cancel_farm_button.setVisible(bool(running and self._farm_receipt is not None))
        if not running:
            self.preview_timer.stop()
            self._farm_receipt = None

    def batch_mode(self):
        return 'preview' if self.render_mode.currentData()=='preview' else 'both'

    def preview_progress(self):
        try:
            if getattr(self,'_farm_receipt',None) is not None:
                from . import farm as farm_mod
                self._farm_poller.poll(self._farm_receipt, farm_mod.load_machine_config())
                return
            if getattr(self,'_final_job',None) is not None:
                text,running=batch.progress(self._final_job)
                self.message.setText(text)
                if not running:self.preview_timer.stop();self._final_job=None
                return
            from . import preview_files
            final=self._preview_job
            manifest=final.userData('soulshot.preview_manifest')
            data=preview_files.load(manifest)
            pdg_node=final.getPDGNode()
            running=pdg_node is not None and (pdg_node.context.cooking or pdg_node.context.canceling)
            if data['status']=='complete':
                self.message.setText('Preview complete: '+data['output']);self.preview_timer.stop();return
            # Query PDG's existing state; never stat every PNG on the UI
            # thread (particularly costly for long runs on a shared drive).
            done=0
            for task in final.parent().children():
                if not (task.userData(h.ROLE) or '').startswith('batch_preview:'):continue
                job=task.getPDGNode()
                items=job.workItems if job is not None else ()
                if items and all(str(item.state).endswith('CookedSuccess') for item in items):done+=1
            self.message.setText('Preview: '+str(done)+'/'+str(len(data['shots']))+' shots; '+data['status']+
                                 (' - '+data['current_shot'] if data.get('current_shot') else '')+
                                 ('. See TOP work-item logs for details.' if not running else ''))
            if not running:
                if data['status'] not in ('failed','complete'):
                    try:
                        preview_files.mark(manifest,'incomplete')
                    except PermissionError:
                        pass
                self.preview_timer.stop()
        except (hou.Error,RuntimeError,ValueError,OSError,AttributeError):
            self.preview_timer.stop()

    def selection(self):
        project=h._read(self.root())
        return [s.id for s in project.shots if (s.preview_enabled if self.batch_mode()=='preview'
                                               else s.render_enabled or s.comp_enabled)]

    @guarded
    def submit(self):
        mode = self.batch_mode()
        root = self.root()
        selected = self.selection()
        from . import farm as farm_mod
        from .settings import resolve_farm_settings
        project = h._read(root)
        backend_name = 'local' if mode == 'preview' else resolve_farm_settings(project)['backend']
        warning_text = ''
        if backend_name != 'local':
            backend_obj = farm_mod.get_backend(backend_name)
            issues = backend_obj.preflight(
                root, project, selected, mode,
                resolve_farm_settings(project), farm_mod.load_machine_config(),
            )
            errors = [i.message for i in issues if i.level == 'error']
            if errors:
                raise ValueError('\n'.join(errors))
            warnings = [i.message for i in issues if i.level == 'warning']
            if warnings:
                warning_text = '\n\nWarnings:\n- ' + '\n- '.join(warnings[:4])
        prompt = (
            "Save the HIP and render a new versioned Houdini VK scene preview?"
            if mode == 'preview' else
            f"Save the current HIP and submit checked shots to {dict(farm_mod.backend_choices()).get(backend_name, backend_name)}?\n\n"
            "A job snapshot is saved. Existing output files may be overwritten."
            + warning_text
        )
        if QtWidgets.QMessageBox.question(
                self, "Submit SoulShot Queue", prompt) != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        submission = batch.submit(root, selected, mode, preflight_checked=(backend_name != 'local'))
        if isinstance(submission, farm_mod.SubmissionResult):
            self._final_job = None
            self._preview_job = None
            self._farm_receipt = submission
            self.cancel_farm_button.setVisible(True)
            self.message.setText(submission.message)
            self.preview_timer.setInterval(5000)
            self.preview_timer.start()
            return
        self._farm_receipt = None
        self.cancel_farm_button.setVisible(False)
        self.preview_timer.setInterval(1000)
        self.show_node(submission)
        self.message.setText(('Preview' if mode=='preview' else 'Final')+" queue submitted. Follow progress in the BATCH TOP network.")
        if mode=='preview':
            self._final_job=None;self._preview_job=submission
        else:self._final_job=submission
        self.preview_timer.start()

    @guarded
    def validate(self):
        errors = h.validate(self.root())
        self.message.setText("\n".join(errors) if errors else "Scene structure and shot metadata are valid. Camera existence is checked when rendering.")

    @guarded
    def outputs(self):
        from PySide6 import QtGui
        from pathlib import Path
        project = h._read(self.root())
        path = Path(hou.expandString(project.output(self.current()))).parent
        if not path.exists():
            raise ValueError("Output folder does not exist yet: " + str(path))
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path)))

    @guarded
    def render_settings(self):
        root = self.root()
        self.show_node(h.tagged(root, 'render_native:'+self.current().id))

    @guarded
    def update_pipeline(self):
        from .migrations import update
        report=update(self.root())
        self.refresh()
        self.message.setText(report)

    @guarded
    def organize_nodes(self):
        with hou.undos.group('Organize SoulShot'):
            h.refresh_project_structure(self.root())
            from . import obj_workspace
            obj_workspace.organize(self.root())
        self.message.setText(self.root().userData('soulshot.warnings') or 'Aligned shot columns and restored section boundaries.')

    def shutdown(self):
        try:
            if hasattr(self,'preview_timer') and isValid(self.preview_timer):
                self.preview_timer.stop()
            if hasattr(self,'_farm_poller') and self._farm_poller is not None:
                self._farm_poller.stop()
        except Exception:
            pass
        h.unsubscribe(self)

    def closeEvent(self,event):
        self.shutdown()
        super().closeEvent(event)


def focus_node(node, message=None,preview=False):
    global _navigation_serial
    _navigation_serial = globals().get('_navigation_serial',0)+1
    serial = _navigation_serial
    def _set_message(text):
        if message is not None:
            try:
                message.setText(text)
            except RuntimeError:
                pass
    editors = [p for p in hou.ui.paneTabs() if p.type() == hou.paneTabType.NetworkEditor]
    visible = [p for p in editors if p.isCurrentTab()]
    hovered = hou.ui.paneTabUnderCursor()
    pane = hovered if hovered in visible else next((p for p in visible if p.pwd() == node.parent()), None)
    pane = pane or (visible[0] if visible else (editors[0] if editors else None))
    if pane is None:
        pane = hou.ui.curDesktop().createFloatingPaneTab(hou.paneTabType.NetworkEditor)
    pane.setIsCurrentTab()
    # Changing PWD reloads the editor even when already in this network.
    # setCurrentNode already selects the destination and updates its parms.
    if pane.pwd()!=node.parent():pane.setPwd(node.parent())
    pane.setCurrentNode(node)
    if preview:
        display=getattr(node,'setDisplayFlag',None)
        if display is not None:display(True)
    def center():
        if serial != _navigation_serial:
            return
        try:
            if pane.pwd() == node.parent():
                position = node.position()
                pane.setVisibleBounds(hou.BoundingRect(position-hou.Vector2((6,4)),
                                                     position+hou.Vector2((6,4))),
                                      transition_time=0.0, max_scale=100.0,
                                      set_center_when_scale_rejected=False)
                # Explicit pan also handles a rejected or unchanged zoom level.
                pane.translate(position - pane.visibleBounds().center())
        except getattr(hou,'Error',RuntimeError) as exc:
            _set_message('Navigation: ' + str(exc))
    center()
    # Network changes can restore old bounds on the next UI event.
    QtCore.QTimer.singleShot(0, center)
    _set_message(node.path())


def create_panel():
    return Panel()
