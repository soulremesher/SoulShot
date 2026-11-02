"""Native Qt panel with narrowly scoped shot-list accents."""
import copy
import os
from pathlib import Path
from dataclasses import replace
from functools import wraps
import traceback
import hou
from PySide6 import QtCore, QtWidgets, QtGui
from .widgets import combo_box, ComboBoxBase
from . import aovs
from .model import Project, Shot, next_shot_name, shot_sort_key, slug
from . import houdini as h, batch, resolutions
from . import ui_style, status as workflow
from .theme import color as theme_color

_SETTINGS_CLIPBOARD = None

from .pipeline import SECTIONS as PIPELINE
RENDER_RANGE_COLUMN = 2
STATUS_COLUMN, NOTES_COLUMN = 4, 5
RENDER_COLUMN, COMP_COLUMN, PREVIEW_COLUMN, EDIT_COLUMN = 6, 7, 8, 9
ACTIVE_ROLE = int(QtCore.Qt.ItemDataRole.UserRole)+1


def guarded(fn):
    @wraps(fn)
    def wrapped(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception as exc:
            if hasattr(self,'message'):
                self.message.setText(str(exc))
            dialog = QtWidgets.QMessageBox(self)
            dialog.setWindowTitle("Soul Shot")
            dialog.setIcon(QtWidgets.QMessageBox.Icon.Warning)
            dialog.setText(str(exc))
            dialog.setDetailedText(traceback.format_exc())
            with ui_style.modal(dialog):dialog.exec()
    return wrapped


def spin(value, minimum=0, maximum=1000000):
    widget = QtWidgets.QSpinBox()
    widget.setRange(minimum, maximum)
    widget.setValue(value)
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
    heading.setFont(font)
    layout.addWidget(heading)
    hint = QtWidgets.QLabel(subtitle)
    hint.setWordWrap(True)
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
        palette=opt.palette
        opt.state &= ~QtWidgets.QStyle.StateFlag.State_Selected
        opt.state &= ~QtWidgets.QStyle.StateFlag.State_HasFocus
        if index.data(ACTIVE_ROLE):
            opt.backgroundBrush=QtGui.QBrush(ui_style.mix(palette.base().color(),palette.highlight().color(),.20))
        else:
            opt.backgroundBrush=QtGui.QBrush(palette.base().color())
        is_status=index.column()==STATUS_COLUMN and index.data(QtCore.Qt.ItemDataRole.UserRole) is not None
        is_check=index.column() in (RENDER_COLUMN,COMP_COLUMN,PREVIEW_COLUMN)
        if is_status:opt.text=''
        name=opt.text if index.column()==0 else None
        if name is not None:opt.text=''
        if is_check:
            opt.features &= ~QtWidgets.QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        style=opt.widget.style() if opt.widget else QtWidgets.QApplication.style()
        style.drawControl(QtWidgets.QStyle.ControlElement.CE_ItemViewItem,opt,painter,opt.widget)
        painter.save()
        painter.setFont(opt.font)
        if name is not None:
            ink=palette.text().color()
            painter.setPen(ink)
            text_rect=opt.rect.adjusted(12,0,-6,0)
            painter.drawText(text_rect,QtCore.Qt.AlignmentFlag.AlignVCenter,
                opt.fontMetrics.elidedText(name,QtCore.Qt.TextElideMode.ElideRight,max(0,text_rect.width())))
        if is_check:
            rect=QtCore.QRectF(self.check_rect(option)).adjusted(.5,.5,-.5,-.5)
            state=index.data(QtCore.Qt.ItemDataRole.CheckStateRole)
            enabled=bool(index.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled)
            group=QtGui.QPalette.ColorGroup.Active if enabled else QtGui.QPalette.ColorGroup.Disabled
            checked=state in (QtCore.Qt.CheckState.Checked.value,QtCore.Qt.CheckState.PartiallyChecked.value)
            fill=palette.color(group,QtGui.QPalette.ColorRole.Highlight if checked else QtGui.QPalette.ColorRole.Base)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setPen(QtGui.QPen(palette.color(group,QtGui.QPalette.ColorRole.Mid),1))
            painter.setBrush(fill);painter.drawRoundedRect(rect,2,2)
            if checked:
                ink=ui_style.readable(fill,palette.color(group,QtGui.QPalette.ColorRole.HighlightedText))
                pen=QtGui.QPen(ink,1.7);pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                if state==QtCore.Qt.CheckState.PartiallyChecked.value:
                    painter.drawLine(rect.topLeft()+QtCore.QPointF(3,rect.height()/2),rect.topRight()+QtCore.QPointF(-3,rect.height()/2))
                else:
                    path=QtGui.QPainterPath(QtCore.QPointF(rect.left()+rect.width()*.22,rect.top()+rect.height()*.52))
                    path.lineTo(rect.left()+rect.width()*.43,rect.top()+rect.height()*.72)
                    path.lineTo(rect.left()+rect.width()*.8,rect.top()+rect.height()*.28)
                    painter.drawPath(path)
        if is_status:
            text=index.data(QtCore.Qt.ItemDataRole.UserRole)
            tint=QtGui.QColor.fromRgbF(*theme_color(workflow.SECTION.get(text,'layout')))
            fill=ui_style.mix(palette.base().color(),tint,.22)
            ink=ui_style.readable(fill,tint)
            height=max(22,opt.fontMetrics.height()+8)
            width=min(opt.rect.width()-12,opt.fontMetrics.horizontalAdvance(text)+height+20)
            rect=QtCore.QRectF(opt.rect.left()+8,opt.rect.center().y()-height/2,width,height)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setPen(QtCore.Qt.PenStyle.NoPen);painter.setBrush(fill)
            painter.drawRoundedRect(rect,height/2,height/2)
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush);painter.setPen(QtGui.QPen(ink,1.7))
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
            else:painter.drawEllipse(QtCore.QPointF(cx,cy),5,5)
            painter.drawText(rect.adjusted(height,0,-8,0),QtCore.Qt.AlignmentFlag.AlignVCenter,
                             opt.fontMetrics.elidedText(text,QtCore.Qt.TextElideMode.ElideRight,max(0,int(width-height-8))))
        if index.column()==0 and index.data(ACTIVE_ROLE):
            painter.fillRect(QtCore.QRect(option.rect.left(),option.rect.top(),3,option.rect.height()),palette.highlight())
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


class ResolutionPicker(QtWidgets.QWidget):
    """The same Houdini FBres presets for scene defaults and shot overrides."""
    def __init__(self, width, height, aspect, inherit=None):
        super().__init__()
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(8)
        self.inherit = None
        if inherit is not None:
            self.inherit = QtWidgets.QCheckBox('Inherit scene resolution')
            self.inherit.setChecked(inherit)
            layout.addWidget(self.inherit)
        self.fields = QtWidgets.QWidget()
        fields = QtWidgets.QVBoxLayout(self.fields)
        fields.setContentsMargins(0,0,0,0)
        self.presets = combo_box()
        self.presets.addItem('Custom resolution', None)
        try:
            for entry in resolutions.installed():
                if entry is None:
                    self.presets.insertSeparator(self.presets.count())
                else:
                    label, w, h, a = entry
                    self.presets.addItem(f'{label}  ({w} x {h})', (w,h,a))
        except (OSError, hou.Error) as exc:
            self.presets.setToolTip('Houdini presets unavailable; enter a custom size. ' + str(exc))
        fields.addWidget(self.presets)
        row = QtWidgets.QHBoxLayout()
        self.width, self.height = spin(width,1,32768), spin(height,1,32768)
        self.width.setAccessibleName('Width')
        self.height.setAccessibleName('Height')
        row.addWidget(self.width)
        row.addWidget(QtWidgets.QLabel('x'))
        row.addWidget(self.height)
        row.addWidget(QtWidgets.QLabel('px'))
        fields.addLayout(row)
        aspect_row = QtWidgets.QHBoxLayout()
        aspect_row.addWidget(QtWidgets.QLabel('Pixel aspect'))
        self.aspect = QtWidgets.QDoubleSpinBox()
        self.aspect.setRange(0.001,100)
        self.aspect.setDecimals(4)
        self.aspect.setValue(aspect)
        aspect_row.addWidget(self.aspect)
        fields.addLayout(aspect_row)
        layout.addWidget(self.fields)
        self.presets.currentIndexChanged.connect(self.apply_preset)
        for widget in (self.width,self.height,self.aspect):
            widget.valueChanged.connect(self.match_preset)
        if self.inherit is not None:
            self.inherit.toggled.connect(lambda checked: self.fields.setEnabled(not checked))
            self.fields.setEnabled(not inherit)
        self.match_preset()

    def apply_preset(self, *_):
        data = self.presets.currentData()
        if data:
            self.set_resolution(*data)

    def set_resolution(self, width, height, aspect):
        for widget,value in ((self.width,width),(self.height,height),(self.aspect,aspect)):
            with QtCore.QSignalBlocker(widget):
                widget.setMaximum(max(widget.maximum(),value))
                widget.setValue(value)
        self.match_preset()

    def match_preset(self, *_):
        values = (self.width.value(),self.height.value(),self.aspect.value())
        index = next((i for i in range(1,self.presets.count())
                      if self.presets.itemData(i) is not None and
                      tuple(self.presets.itemData(i)) == values),0)
        with QtCore.QSignalBlocker(self.presets):
            self.presets.setCurrentIndex(index)

    def value(self):
        if self.inherit is not None and self.inherit.isChecked():
            return (0,0,0.0)
        return self.width.value(), self.height.value(), self.aspect.value()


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
        layout=QtWidgets.QVBoxLayout(self)
        scroll=QtWidgets.QScrollArea();scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        content=QtWidgets.QWidget();fields=QtWidgets.QVBoxLayout(content)
        scroll.setWidget(content);layout.addWidget(scroll,1)
        general=disclosure_form(fields,'General')
        self.name=QtWidgets.QLineEdit(project.name)
        self.output=QtWidgets.QLineEdit(project.output_root)
        row=QtWidgets.QHBoxLayout();row.addWidget(self.output,1);ui_style.browse_button(button('Browse...',self.browse,row))
        general.addRow('Scene name',self.name);general.addRow('Output folder',row)
        timing=disclosure_form(fields,'Timing')
        self.fps=FPSPicker();self.fps.setValue(hou.fps())
        self.start=spin(project.start,-100000)
        timing.addRow('Frames per second',self.fps);timing.addRow('Scene start frame',self.start)
        self.start.setToolTip('Default origin for new shots. Existing shot positions, keys and caches are preserved.')
        self.settings=SettingsFields(project,root)
        fields.addWidget(self.settings);fields.addStretch(1)
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok|QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText('Save Settings' if editing else 'Initialize Scene')
        buttons.accepted.connect(self.check_accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)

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
            if picker.exec() and picker.selectedFiles():
                from .paths import preserve_alias
                self.output.setText(preserve_alias(picker.selectedFiles()[0],self.output.text().strip() or '$HIP'))
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, 'Render output folder', str(exc))

    def check_accept(self):
        try:self.project().validate()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self,'Scene settings',str(exc));return
        self.accept()

    def project(self):
        import copy
        value=copy.deepcopy(self.original)
        value.name=self.name.text().strip();value.output_root=self.output.text()
        if not self.editing:
            from .model import slug
            value.key=slug(value.name)
        value.fps=self.fps.value();value.start=self.start.value()
        return self.settings.apply_scene(value)


class FPSPicker(ComboBoxBase):
    """Common frame rates with an explicit editable custom value."""
    def __init__(self):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        for value in (12, 15, 23.976, 24, 25, 29.97, 30, 48, 50, 59.94, 60, 120):
            self.addItem(str(value), float(value))
        validator = QtGui.QDoubleValidator(0.001, 1000, 6, self)
        validator.setLocale(QtCore.QLocale.c())
        self.lineEdit().setValidator(validator)
        self.setToolTip('Choose a frame rate, or type a custom FPS.')

    def value(self):
        return float(self.currentText())

    def setValue(self, value):
        self.setEditText(format(value, '.12g'))


class RenderRangeDialog(QtWidgets.QDialog):
    """Edit only the final-render interval, independent of shot timing."""
    def __init__(self,parent,shot):
        super().__init__(parent)
        self.original=shot
        ui_style.install(self)
        self.setWindowTitle('Render range - '+shot.name)
        self.resize(400,220)
        layout=QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20,20,20,16);layout.setSpacing(12)
        dialog_heading(layout,shot.name,'Choose the inclusive frame interval to render and comp.')
        self.full_render_range=QtWidgets.QCheckBox('Use full shot range')
        self.full_render_range.setToolTip('Follow the entire shot duration, including any configured handles.')
        self.full_render_range.setChecked(shot.render_start is None)
        layout.addWidget(self.full_render_range)
        form=QtWidgets.QFormLayout()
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
        self.resize(520, 460)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(12)
        dialog_heading(layout, 'Export FBX Cameras',
                       'Export camera animations from /obj to FBX files for external 3D software.')
        
        dir_box = QtWidgets.QGroupBox('Export directory')
        dir_layout = QtWidgets.QHBoxLayout(dir_box)
        default_dir = os.path.join(self.project.output_root or '$HIP', 'export', 'cameras').replace('\\', '/')
        self.directory = QtWidgets.QLineEdit(default_dir)
        button('Browse...', self.browse_folder, dir_layout)
        dir_layout.insertWidget(0, self.directory, 1)
        layout.addWidget(dir_box)
        
        shots_box = QtWidgets.QGroupBox('Select shots to export')
        shots_layout = QtWidgets.QVBoxLayout(shots_box)
        
        btn_bar = QtWidgets.QHBoxLayout()
        button('Select All', self.select_all, btn_bar)
        button('Deselect All', self.deselect_all, btn_bar)
        btn_bar.addStretch(1)
        shots_layout.addLayout(btn_bar)
        
        self.shot_list = QtWidgets.QTreeWidget()
        self.shot_list.setHeaderLabels(['Shot', 'Frames', 'Source Camera'])
        self.shot_list.setRootIsDecorated(False)
        self.shot_list.setAlternatingRowColors(True)
        from .model import shot_sort_key
        for shot in sorted(self.project.shots, key=shot_sort_key):
            cam_src = shot.obj_camera if shot.obj_camera else (shot.camera or 'LOP default')
            frames_str = f"{shot.start} - {shot.end} ({shot.duration}f)"
            item = QtWidgets.QTreeWidgetItem([shot.name, frames_str, cam_src])
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, shot.id)
            item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, QtCore.Qt.CheckState.Checked)
            self.shot_list.addTopLevelItem(item)
        self.shot_list.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.shot_list.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.shot_list.header().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        shots_layout.addWidget(self.shot_list)
        layout.addWidget(shots_box, 1)
        
        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok |
                                             QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText('Export FBX')
        buttons.accepted.connect(self.do_export)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)

    def select_all(self):
        for i in range(self.shot_list.topLevelItemCount()):
            self.shot_list.topLevelItem(i).setCheckState(0, QtCore.Qt.CheckState.Checked)

    def deselect_all(self):
        for i in range(self.shot_list.topLevelItemCount()):
            self.shot_list.topLevelItem(i).setCheckState(0, QtCore.Qt.CheckState.Unchecked)

    def browse_folder(self):
        picker = QtWidgets.QFileDialog(self, 'Select export directory')
        picker.setFileMode(QtWidgets.QFileDialog.FileMode.Directory)
        expand = getattr(hou, 'expandString', lambda s: os.path.expandvars(s))
        curr = expand(self.directory.text().strip())
        if curr and os.path.exists(curr):
            picker.setDirectory(curr)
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
            self.message.setText('Please select at least one shot to export.')
            return
        
        raw_dir = self.directory.text().strip()
        if not raw_dir:
            self.message.setText('Please specify an export directory.')
            return
        expand = getattr(hou, 'expandString', lambda s: os.path.expandvars(s))
        out_dir = expand(raw_dir)
        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError as exc:
            self.message.setText(f"Cannot create directory: {exc}")
            return
        
        from . import obj_workspace
        obj_workspace.sync(self.root)
        out = hou.node('/out')
        if out is None:
            self.message.setText("Houdini /out network is unavailable.")
            return
        
        exported = 0
        errors = []
        for sid in selected_ids:
            shot = self.project.shot(sid)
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
                    rop.destroy()
            except Exception as exc:
                errors.append(f"{shot.name}: {exc}")
        
        self.exported_count = exported
        self.exported_dir = raw_dir
        if errors:
            self.message.setText(f"Exported {exported} camera(s) with errors:\n" + "\n".join(errors[:4]))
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
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(12)
        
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
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        self.tree.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.tree, 1)
        
        self.info_label = QtWidgets.QLabel()
        self.info_label.setWordWrap(True)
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
            return
            
        selected_item = None
        for cam in cameras:
            cpath = cam.path() if hasattr(cam, 'path') else f"/obj/{cam.name()}"
            tname = cam.type().name() if hasattr(cam.type(), 'name') else 'cam'
            item = QtWidgets.QTreeWidgetItem([cam.name(), cpath, tname])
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
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            matches = query in item.text(0).lower() or query in item.text(1).lower()
            item.setHidden(not matches)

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
        if not is_new:shot=adopted.shot(shot.id)
        self.root, self.original = root, shot
        self.scene_fps=adopted.fps
        self.setWindowTitle('Add Shot' if is_new else 'Shot Details')
        self.resize(560,720)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(24,24,24,20)
        layout.setSpacing(16)
        dialog_heading(layout,'Add a shot' if is_new else 'Shot details',
                       'Set its timing and resolution. A camera is created automatically.' if is_new
                       else 'Adjust timing, render range, notes and individual scene-setting overrides.')
        general_page=QtWidgets.QWidget()
        general=QtWidgets.QVBoxLayout(general_page)
        general.setSpacing(12)
        scroll=QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidget(general_page)
        layout.addWidget(scroll,1)
        sharing=general
        form = form_section(general,'Shot')
        self.name = QtWidgets.QLineEdit(shot.name)
        self.name.setToolTip('Use Shot_01_B to insert a shot between Shot_01_A and Shot_02_A.')
        form.addRow('Name',self.name)
        self.status=combo_box()
        for label in workflow.STATES:self.status.addItem(label,label)
        if shot.status not in workflow.STATES:self.status.addItem(workflow.label(shot.status),shot.status)
        self.status.setCurrentIndex(self.status.findData(shot.status))
        form.addRow('Status',self.status)
        timing = form_section(general,'Timing')
        self.start = spin(shot.start,-100000)
        self.duration = spin(shot.duration,1)
        self.end = spin(shot.end,-100000)
        self.seconds = QtWidgets.QLabel()
        row = QtWidgets.QHBoxLayout()
        for label,widget in (('Start',self.start),('Duration',self.duration),('End',self.end)):
            column = QtWidgets.QVBoxLayout()
            column.addWidget(QtWidgets.QLabel(label))
            column.addWidget(widget)
            row.addLayout(column)
        timing.addRow(row)
        timing.addRow(self.seconds)
        self.before,self.after = spin(shot.handles_before),spin(shot.handles_after)
        handles = QtWidgets.QHBoxLayout()
        handles.addWidget(self.before)
        handles.addWidget(QtWidgets.QLabel('before / after'))
        handles.addWidget(self.after)
        timing.addRow('Handles',handles)
        render_form = form_section(general,'Render frame range')
        self.full_render_range = QtWidgets.QCheckBox('Use full shot range')
        self.full_render_range.setToolTip('Render the entire shot, including any handles. Disable to render a specific inclusive interval.')
        self.full_render_range.setChecked(shot.render_start is None)
        render_form.addRow(self.full_render_range)
        self.render_start,self.render_end = (spin(value,-100000) for value in shot.render_range)
        render_row = QtWidgets.QHBoxLayout()
        for label,widget in (('Start',self.render_start),('End',self.render_end)):
            render_row.addWidget(QtWidgets.QLabel(label));render_row.addWidget(widget,1)
        render_form.addRow(render_row)
        self.full_render_range.toggled.connect(self.render_timing)
        self.before.valueChanged.connect(self.render_timing)
        self.after.valueChanged.connect(self.render_timing)
        from .settings_ui import SettingsFields
        scene=adopted
        overrides=DisclosureSection('Overrides')
        self.settings=SettingsFields(scene,root,shot)
        overrides.fields.addWidget(self.settings)
        overrides.set_expanded(bool(shot.overrides or shot.width or shot.pixel_aspect))
        general.addWidget(overrides)
        self.description = QtWidgets.QPlainTextEdit(shot.description)
        self.obj_camera = QtWidgets.QLineEdit(shot.obj_camera)
        if not is_new:
            camera_form = form_section(general,'Camera source')
            self.obj_camera.setPlaceholderText('Empty = use the LOP camera')
            camera_row = QtWidgets.QHBoxLayout()
            camera_row.addWidget(self.obj_camera,1)
            button('Browse...',self.browse_obj_camera,camera_row)
            button('Clear',self.obj_camera.clear,camera_row)
            camera_form.addRow('OBJ camera',camera_row)
        else:
            self.obj_camera.hide()
        self.description.setPlaceholderText('Notes about this shot...')
        self.description.setMaximumHeight(90)
        notes = form_section(general,'Notes')
        notes.addRow(self.description)
        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Save |
                                             QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Save).setText('Add Shot' if is_new else 'Save Changes')
        buttons.accepted.connect(self.check_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)
        if not is_new:
            action_row=QtWidgets.QHBoxLayout()
            button('Copy settings',self.copy_settings,action_row)
            self.paste_settings_btn=button('Paste settings',self.paste_settings,action_row)
            self.paste_settings_btn.setEnabled(_SETTINGS_CLIPBOARD is not None)
            button('Copy from shot...',self.copy_render,action_row)
            sharing.addLayout(action_row)
        sharing.addStretch(1)
        self.start.valueChanged.connect(self.timing)
        self.duration.valueChanged.connect(self.timing)
        self.end.valueChanged.connect(self.from_end)
        self.timing()

    @guarded
    def browse_obj_camera(self):
        curr_text = self.obj_camera.text().strip()
        dialog = CameraChooserDialog(self, curr_text)
        if dialog.exec() and dialog.selected_path:
            from .cameras import validate_source
            validate_source(dialog.selected_path)
            self.obj_camera.setText(dialog.selected_path)

    def copy_settings(self):
        global _SETTINGS_CLIPBOARD
        overrides = self.settings.values()
        checked = {k: self.settings.toggles[k].isChecked() for k in self.settings.toggles}
        _SETTINGS_CLIPBOARD = {
            'overrides': copy.deepcopy(overrides),
            'checked': checked,
            'source_name': self.original.name
        }
        self.message.setText(f"Copied render settings from {self.original.name}.")
        if hasattr(self, 'paste_settings_btn'):
            self.paste_settings_btn.setEnabled(True)

    def paste_settings(self):
        global _SETTINGS_CLIPBOARD
        if not _SETTINGS_CLIPBOARD:
            return
        overrides = _SETTINGS_CLIPBOARD['overrides']
        checked = _SETTINGS_CLIPBOARD['checked']
        for key, widget in self.settings.controls.items():
            if key in checked:
                self.settings.toggles[key].setChecked(checked[key])
            if key == 'output_root' and key in overrides:
                self.settings.set_value(widget, overrides[key])
            elif '.' in key:
                group, name = key.split('.', 1)
                if group in overrides and name in overrides[group]:
                    self.settings.set_value(widget, overrides[group][name])
        self.settings.denoise_state()
        self.message.setText(f"Pasted render settings from {_SETTINGS_CLIPBOARD.get('source_name', 'clipboard')}.")

    @guarded
    def copy_render(self):
        from .render_settings import copy_render_settings
        shots=[s for s in h.load(self.root).shots if s.id!=self.original.id]
        if not shots: return
        name,ok=QtWidgets.QInputDialog.getItem(self,'Copy render settings','Source shot',[s.name for s in shots],0,False)
        if ok:
            source=next(s for s in shots if s.name==name)
            copy_render_settings(self.root,source.id,self.original.id)
            # Keep the still-open editor aligned with the explicit copy action.
            self.original=h.load(self.root).shot(self.original.id)
            from .settings import resolve_shot_settings
            effective=resolve_shot_settings(h.load(self.root),self.original)
            for key,widget in self.settings.controls.items():
                if key=='output_root':value=effective[key]
                else:
                    group,name=key.split('.',1);value=effective[group][name]
                self.settings.set_value(widget,value)
                self.settings.toggles[key].setChecked(key in self.original.overrides)
            self.settings.denoise_state()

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
        self.duration.setValue(max(1,self.end.value()-self.start.value()+1))
        self.timing()

    def value(self):
        overrides=self.settings.values()
        overrides={**self.original.overrides, **overrides}
        for key,toggle in self.settings.toggles.items():
            if not toggle.isChecked():overrides.pop(key,None)
        return replace(self.original, name=self.name.text().strip(), start=self.start.value(),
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
        return QtCore.QSize(metrics.horizontalAdvance(self.text())+70,max(28,metrics.height()+12))

    def paintEvent(self,event):
        painter=QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        colors=ui_style.colors(self)
        color=colors['text']
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(colors['hover'] if self.underMouse() else colors['surface'])
        painter.drawRoundedRect(self.rect().adjusted(1,1,-1,-1),4,4)
        painter.setPen(QtCore.Qt.PenStyle.NoPen);painter.setBrush(color)
        cy=self.height()/2
        x=self.width()-18
        if self.isChecked():points=[(x,cy-2),(x+8,cy-2),(x+4,cy+3)]
        else:points=[(x+2,cy-4),(x+2,cy+4),(x+7,cy)]
        painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x,y) for x,y in points]))
        ui_style.section_glyph(painter,QtCore.QRectF(11,cy-7,14,14),self.text(),color)
        painter.setPen(color)
        painter.drawText(self.rect().adjusted(34,0,-28,0),QtCore.Qt.AlignmentFlag.AlignLeft|QtCore.Qt.AlignmentFlag.AlignVCenter,self.text())
        if self.hasFocus():
            pen=QtGui.QPen(color);pen.setStyle(QtCore.Qt.PenStyle.DotLine)
            painter.setPen(pen);painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            painter.drawRect(self.rect().adjusted(1,1,-2,-2))


class DisclosureSection(QtWidgets.QWidget):
    def __init__(self,title):
        super().__init__()
        self.setProperty('soulshotSection',True)
        layout=QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0);layout.setSpacing(4)
        self.header=DisclosureHeader(title)
        self.header.setToolTip('Expand or collapse this section.')
        self.body=QtWidgets.QWidget()
        self.fields=QtWidgets.QVBoxLayout(self.body)
        self.fields.setContentsMargins(14,8,14,12);self.fields.setSpacing(6)
        layout.addWidget(self.header);layout.addWidget(self.body)
        self.header.toggled.connect(self.set_expanded)

    def set_expanded(self,expanded):
        if self.header.isChecked()!=expanded:
            with QtCore.QSignalBlocker(self.header):self.header.setChecked(expanded)
        self.body.setVisible(expanded);self.header.update()


def disclosure_form(layout,title):
    section=DisclosureSection(title);layout.addWidget(section)
    form=QtWidgets.QFormLayout();section.fields.addLayout(form)
    form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
    form.setHorizontalSpacing(12);form.setVerticalSpacing(6)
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
        layout=QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20,20,20,20)
        self.resize(520,620)
        scroll=QtWidgets.QScrollArea();scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        content=QtWidgets.QWidget();fields_layout=QtWidgets.QVBoxLayout(content)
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
        prim,mat=(aovs.crypto_state(root,shot_id) if project.global_aovs is None else
                  (project.crypto_primitives,project.crypto_materials))
        self.primitives=QtWidgets.QCheckBox('Cryptomatte primitives');self.primitives.setChecked(prim)
        self.materials=QtWidgets.QCheckBox('Cryptomatte materials');self.materials.setChecked(mat)
        layout.addWidget(self.primitives);layout.addWidget(self.materials)
        note=QtWidgets.QLabel('Project AOVs and Cryptomattes apply to every shot and are inherited by new shots.')
        note.setWordWrap(True);layout.addWidget(note)
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Save|QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)

    @guarded
    def save(self):
        aovs.apply(self.root,self.shot_id,{k:c.isChecked() for k,c in self.fields.items()},
                   self.primitives.isChecked(),self.materials.isChecked())
        self.accept()


class Panel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty('soulshot_panel', True)
        self._refreshing = False
        from .shortcuts import install
        install()
        from .hud import install as install_hud
        install_hud()
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8,8,8,8)
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        layout.addWidget(self.splitter)
        self._editing_checks = False
        self._refresh_pending = False
        sidebar = QtWidgets.QWidget()
        sidebar.setMinimumWidth(230)
        side = QtWidgets.QVBoxLayout(sidebar)
        side.setContentsMargins(4,0,0,0)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setTabBar(ui_style.MinimalTabBar(self.tabs))
        side.addWidget(self.tabs,1)
        scene_page = QtWidgets.QWidget()
        scene = QtWidgets.QVBoxLayout(scene_page)
        scene.setSpacing(12)
        self.tabs.addTab(scene_page,'Scene')
        self.scene_name = QtWidgets.QLabel('Not initialized')
        self.scene_name.setWordWrap(True)
        ui_style.heading(self.scene_name)
        scene.addWidget(self.scene_name)
        self.initialize_button = button('Initialize Soul Shot',self.initialize_scene,scene)
        self.scene_menu = button('Scene settings...',self.scene_settings,scene)
        maintenance = self.maintenance = QtWidgets.QGroupBox('Scene tools')
        tools = QtWidgets.QVBoxLayout(maintenance)
        button('Update',self.update_pipeline,tools)
        button('Export FBX cameras...',self.export_fbx_cameras,tools)
        button('Validate scene',self.validate,tools)
        button('Refresh panel',self.refresh,tools)
        scene.addWidget(maintenance)
        scene.addStretch(1)
        self.delete_project_button = button('Delete Project Data',self.delete_project_data,scene)
        self.delete_project_button.setProperty('soulshotAction','danger')
        self.delete_project_button.setToolTip('Reset Soul Shot initialization and metadata. Keeps all nodes, connections and files.')
        self.shot_controls = QtWidgets.QWidget()
        controls = QtWidgets.QVBoxLayout(self.shot_controls)
        controls.setSpacing(10)
        self.tabs.addTab(self.shot_controls,'Shots')
        controls.addWidget(QtWidgets.QLabel('Active shot'))
        activebar = QtWidgets.QHBoxLayout()
        self.active = combo_box()
        activebar.addWidget(self.active,1)
        previous = button('<',lambda: self.step(-1),activebar)
        previous.setToolTip('Previous shot')
        previous.setFixedWidth(28)
        following = button('>',lambda: self.step(1),activebar)
        following.setToolTip('Next shot')
        following.setFixedWidth(28)
        controls.addLayout(activebar)
        self.table = QtWidgets.QTreeWidget()
        self.table.setHeaderLabels(['Shot','Frames','Render range','Duration','Status','Notes','Render queue','Comp queue','Preview','Edit'])
        from .pipeline import accent
        self.bulk_row=QtWidgets.QTreeWidgetItem(['All shots'])
        self.bulk_row.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
        self.table.addTopLevelItem(self.bulk_row)
        self.table.setItemDelegate(CenteredChecks(self.table))
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.table.setUniformRowHeights(True)
        self.table.header().setStretchLastSection(False)
        self.table.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0,135)
        self.table.setColumnWidth(1,94)
        self.table.setColumnWidth(RENDER_RANGE_COLUMN,110)
        self.table.setColumnWidth(3,max(76,self.table.fontMetrics().horizontalAdvance('Duration')+20))
        self.table.setColumnWidth(STATUS_COLUMN,150)
        self.table.headerItem().setToolTip(RENDER_RANGE_COLUMN,'Double-click to adjust the inclusive render frame range.')
        self.table.header().setSectionResizeMode(NOTES_COLUMN,QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.header().setSectionResizeMode(EDIT_COLUMN, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemDoubleClicked.connect(self.edit_cell)
        self.table.setToolTip("Double-click a shot to edit details and notes.")
        self.table.itemClicked.connect(self.row_clicked)
        self.table.itemChanged.connect(self.batch_changed)
        for column in (RENDER_COLUMN,COMP_COLUMN,PREVIEW_COLUMN,EDIT_COLUMN):
            self.table.header().setSectionResizeMode(column,QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        check_columns=(RENDER_COLUMN,COMP_COLUMN,PREVIEW_COLUMN)
        width=max(self.table.fontMetrics().horizontalAdvance(self.table.headerItem().text(c))+28 for c in check_columns)
        for c in check_columns:
            self.table.header().setSectionResizeMode(c,QtWidgets.QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(c,width)
        self.table.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,QtWidgets.QSizePolicy.Policy.Expanding)
        self.table.setMinimumWidth(240)
        self.splitter.addWidget(self.table)
        add_button=button('Add shot',self.add_shot,controls)
        ui_style.primary(add_button)
        add_button.setMinimumHeight(36)
        font=add_button.font();font.setBold(True);add_button.setFont(font)
        button('Restore section defaults...',self.restore_defaults,controls)
        button('Edit shot',self.edit_shot,controls)
        button('Open output folder',self.outputs,controls)
        controls.addStretch(1)
        batch_page = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(batch_page)
        bl.setSpacing(12)
        self.tabs.addTab(batch_page,'Batch')
        render_row=QtWidgets.QHBoxLayout()
        render_row.addWidget(QtWidgets.QLabel('Render mode'))
        self.render_mode=combo_box()
        self.render_mode.addItem('Final','final')
        self.render_mode.addItem('Preview','preview')
        self.render_mode.currentIndexChanged.connect(self.save_render_mode)
        render_row.addWidget(self.render_mode)
        submit=button('Submit Render',self.submit,render_row)
        ui_style.primary(submit)
        submit.setDefault(True);submit.setMinimumHeight(30)
        submit.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,QtWidgets.QSizePolicy.Policy.Fixed)
        render_row.setStretch(2,1);bl.addLayout(render_row)
        hint = QtWidgets.QLabel('Render and Comp checkboxes determine Final jobs. Preview uses the Preview checkboxes.')
        hint.setWordWrap(True)
        hint.setProperty('soulshotText','secondary')
        bl.addWidget(hint)
        bl.addStretch(1)
        from .asset_ui import CharactersPage,LinkedAssetsPage
        self.characters_page=CharactersPage(self)
        self.linked_assets_page=LinkedAssetsPage(self)
        self.tabs.addTab(self.characters_page,'Characters')
        self.tabs.addTab(self.linked_assets_page,'Linked Assets')
        self.tabs.currentChanged.connect(self.asset_tab_changed)
        self.message = QtWidgets.QLabel('Initialize Soul Shot to add shots to this HIP.')
        self.message.setWordWrap(True)
        self.message.setProperty('soulshotText','footer')
        self.message.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        side.addWidget(self.message)
        self.splitter.addWidget(sidebar)
        self.splitter.setStretchFactor(0,1)
        self.splitter.setStretchFactor(1,0)
        # Size to the native tab labels, not the largest page's sizeHint.
        sidebar_width=max(230,self.tabs.tabBar().sizeHint().width()+12)
        sidebar.setMinimumWidth(sidebar_width)
        sidebar.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred,QtWidgets.QSizePolicy.Policy.Expanding)
        self.splitter.setSizes([900,sidebar_width])
        self.preview_timer=QtCore.QTimer(self)
        self.preview_timer.setInterval(1000)
        self.preview_timer.timeout.connect(self.preview_progress)
        self.navigation_shortcut = QtGui.QShortcut(QtGui.QKeySequence('Shift+Q'),self)
        self.navigation_shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.navigation_shortcut.activated.connect(self.open_navigation)
        self.active.currentIndexChanged.connect(self.activate)
        h.subscribe(self)
        ui_style.install(self,track_sections=True).changed.connect(self.theme_changed)
        self.refresh()

    def theme_changed(self):
        self.table.viewport().update()
        root=h.scene_root()
        if root is not None:
            from .theme import sync_project
            sync_project(root)

    def asset_tab_changed(self,index):
        if self.tabs.widget(index) is self.linked_assets_page:self.linked_assets_page.ensure_scanned()
        elif self.tabs.widget(index) is self.characters_page:self.characters_page.refresh()

    def root(self):
        root = h.scene_root()
        if root is None:
            raise ValueError('Initialize Soul Shot in this HIP first.')
        return root

    def current(self):
        return h._read(self.root()).shot(self.active.currentData())

    def schedule_refresh(self):
        if self._refresh_pending:
            return
        self._refresh_pending = True
        def apply():
            self._refresh_pending = False
            self.refresh()
        QtCore.QTimer.singleShot(0,apply)

    def refresh(self, *_):
        if self._editing_checks:
            self.schedule_refresh()
            return
        if self._refreshing:
            return
        self._refreshing = True
        try:
            selected = {i.data(0,QtCore.Qt.ItemDataRole.UserRole) for i in self.table.selectedItems()}
            roots = h.projects()
            token=tuple(root.sessionId() for root in roots)
            if token!=getattr(self,'_asset_scene_token',None):
                self._asset_scene_token=token;self.linked_assets_page.invalidate()
                if self.tabs.currentWidget() is self.linked_assets_page:QtCore.QTimer.singleShot(0,self.linked_assets_page.scan)
            ready = len(roots) == 1
            root=roots[0] if ready else None
            damaged = False
            view_signature=None
            if ready:
                from . import graph
                aovs.watch(root);graph.watch(root)
                view_signature=(root.sessionId(),root.userData(h.DATA),root.userData('soulshot.ui_render_mode'))
                if view_signature==getattr(self,'_view_signature',None):return
            if ready:
                try:
                    project=h._read(root)
                except Exception:
                    ready = False
                    damaged = True
            self.initialize_button.setVisible(not roots)
            self.scene_menu.setVisible(ready)
            self.maintenance.setEnabled(ready)
            self.delete_project_button.setEnabled(bool(roots))
            self.bulk_row.setHidden(not ready)
            self.tabs.setTabEnabled(1,ready)
            self.tabs.setTabEnabled(2,ready)
            self.tabs.setTabEnabled(3,ready)
            self.tabs.setTabEnabled(4,ready)
            if not ready:
                self.tabs.setCurrentIndex(0)
            self.table.setEnabled(ready)
            self.scene_name.setText(project.name if ready else 'Not initialized')
            if damaged:
                self.scene_name.setText('Project data needs recovery')
                self.message.setText('Use Delete Project Data to reset Soul Shot, then initialize again. Your nodes will be kept.')
            elif len(roots) > 1:
                self.scene_name.setText('Multiple legacy scenes')
                self.message.setText(h.LEGACY_SCENES_MESSAGE)
            elif not roots:
                self.message.setText('Initialize Soul Shot to add shots to this HIP. Save the HIP to keep your settings and shots.')
            items = {self.table.topLevelItem(i).data(0,QtCore.Qt.ItemDataRole.UserRole):self.table.topLevelItem(i)
                     for i in range(self.table.topLevelItemCount()) if self.table.topLevelItem(i) is not self.bulk_row}
            table_blocker = QtCore.QSignalBlocker(self.table)
            retained = set()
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
                        sync_project(root);self._theme_root=root.sessionId()
                    with QtCore.QSignalBlocker(self.render_mode):
                        self.render_mode.setCurrentIndex(1 if root.userData('soulshot.ui_render_mode')=='preview' else 0)
                    if self.tabs.currentWidget() is self.characters_page and not self.characters_page.busy:self.characters_page.refresh()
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
                        item.setToolTip(STATUS_COLUMN,'Double-click to change workflow status. This is independent of render completion.')
                        item.setToolTip(0,shot.description + '\nCamera: ' + (shot.camera or 'Not assigned'))
                        edit_cell=self.table.itemWidget(item,EDIT_COLUMN)
                        if edit_cell is None:
                            edit_cell=QtWidgets.QWidget()
                            edit_layout=QtWidgets.QVBoxLayout(edit_cell)
                            edit_layout.setContentsMargins(0,3,0,3)
                            edit_layout.setSpacing(0)
                            edit_button=QtWidgets.QToolButton(edit_cell)
                            edit_button.setObjectName('soulshotEdit')
                            edit_button.setText('Edit')
                            edit_button.setAutoRaise(False)
                            edit_button.setMinimumSize(58,28)
                            edit_button.setToolTip('Edit shot timing, camera source, resolution and notes')
                            font=edit_button.font();font.setBold(True);edit_button.setFont(font)
                            edit_button.clicked.connect(lambda checked=False,sid=shot.id:self.edit_by_id(sid))
                            edit_layout.addWidget(edit_button)
                            self.table.setItemWidget(item,EDIT_COLUMN,edit_cell)
                        else:
                            edit_button=edit_cell.findChild(QtWidgets.QToolButton,'soulshotEdit')
                        # Let the native button's font/style metrics determine the row height.
                        row_height=max(28,edit_button.minimumSizeHint().height(),edit_button.sizeHint().height())
                        edit_button.setFixedHeight(row_height)
                        item.setSizeHint(0,QtCore.QSize(0,row_height+6))
                        self.bulk_row.setSizeHint(0,QtCore.QSize(0,row_height+6))
                        active=shot.id==project.active
                        if item.data(0, ACTIVE_ROLE) != active:
                            for column in range(self.table.columnCount()):item.setData(column,ACTIVE_ROLE,active)
                        notes_text = shot.description.replace('\n',' ')
                        if item.text(NOTES_COLUMN) != notes_text:
                            item.setText(NOTES_COLUMN,notes_text)
                        item.setToolTip(NOTES_COLUMN,shot.description)
                        for column,enabled in ((RENDER_COLUMN,shot.render_enabled),(COMP_COLUMN,shot.comp_enabled),(PREVIEW_COLUMN,shot.preview_enabled)):
                            target_state = QtCore.Qt.CheckState.Checked if enabled else QtCore.Qt.CheckState.Unchecked
                            if item.checkState(column) != target_state:
                                item.setCheckState(column,target_state)
                        item.setToolTip(RENDER_COLUMN,'Include this shot in rendering')
                        item.setToolTip(COMP_COLUMN,'Process this shot in compositing')
                        item.setToolTip(PREVIEW_COLUMN,'Include this shot in the combined Houdini VK scene preview')
                        item.setSelected(shot.id in selected)
                    self.active.setCurrentIndex(self.active.findData(project.active))
                    self.message.setText(f"{len(project.shots)} shots  -  {project.fps:g} fps  -  {project.output_root}")
            for shot_id,item in items.items():
                if shot_id not in retained:
                    self.table.takeTopLevelItem(self.table.indexOfTopLevelItem(item))
            for column,field in ((RENDER_COLUMN,'render_enabled'),(COMP_COLUMN,'comp_enabled'),(PREVIEW_COLUMN,'preview_enabled')):
                values=[getattr(shot,field) for shot in project.shots] if ready else []
                state=(QtCore.Qt.CheckState.Checked if values and all(values) else
                       QtCore.Qt.CheckState.PartiallyChecked if any(values) else QtCore.Qt.CheckState.Unchecked)
                self.bulk_row.setCheckState(column,state)
                self.bulk_row.setToolTip(column,'Enable or disable this queue for all shots; individual shots remain editable.')
            del table_blocker
            self._view_signature=view_signature
        finally:
            self._refreshing = False

    @guarded
    def delete_project_data(self):
        answer = QtWidgets.QMessageBox.warning(
            self, 'Delete Soul Shot project data?',
            'Forget all Soul Shot shots, settings, IDs and initialization data in this HIP?\n\n'
            'All nodes, connections, network boxes and files will stay in place. '
            'Existing Soul Shot switches will keep their current input. '
            'You can delete unwanted nodes manually and initialize a new project afterward.',
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel,
            QtWidgets.QMessageBox.StandardButton.Cancel)
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        h.reset_project_data()
        self.linked_assets_page.invalidate()
        self.refresh()
        self.message.setText('Soul Shot project data deleted. All nodes were kept. Ready to initialize again.')

    @guarded
    def initialize_scene(self):
        if h.scene_root() is not None:
            self.refresh()
            return
        with ui_style.modal(SceneDialog(self)) as dialog:
            if dialog.exec():
                h.create_project(dialog.project())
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
                from .model import slug
                value.key = slug(value.name)
                h.add_shot(root,value)

    @guarded
    def edit_shot(self):
        root = self.root()
        with ui_style.modal(ShotDialog(self,root,self.current())) as dialog:
            if dialog.exec():h.update_shot(root,dialog.value())

    @guarded
    def edit_cell(self, item, column):
        if item is None or item is self.bulk_row:return
        if column==STATUS_COLUMN:
            root=self.root();project=h.load(root)
            shot=project.shot(item.data(0,QtCore.Qt.ItemDataRole.UserRole))
            choices=list(workflow.STATES)
            if shot.status not in choices:choices.append(shot.status)
            value,ok=QtWidgets.QInputDialog.getItem(self,'Shot status',shot.name,choices,choices.index(shot.status),False)
            if ok and value!=shot.status:
                self._set_shot_status(shot.id,value)
            return
        if column==RENDER_RANGE_COLUMN:
            root=self.root();sid=item.data(0,QtCore.Qt.ItemDataRole.UserRole)
            dialog=RenderRangeDialog(self,h.load(root).shot(sid))
            try:
                if dialog.exec():
                    start,end=dialog.range_values()
                    shot=replace(h.load(root).shot(sid),render_start=start,render_end=end)
                    h.update_shot(root,shot)
                    h.notify()
                    self.refresh()
            finally:
                dialog.deleteLater()
            return
        if column==NOTES_COLUMN:
            root=self.root();project=h.load(root);shot=project.shot(item.data(0,QtCore.Qt.ItemDataRole.UserRole))
            text,ok=QtWidgets.QInputDialog.getMultiLineText(self,'Shot notes',shot.name,shot.description)
            if ok:
                with hou.undos.group('Edit SoulShot notes'):
                    shot.description=text;h.save(root,project)
                h.notify()
                self.refresh()
            return
        if column >= NOTES_COLUMN:
            return
        root = self.root()
        shot = h.load(root).shot(item.data(0, QtCore.Qt.ItemDataRole.UserRole))
        with ui_style.modal(ShotDialog(self,root,shot)) as dialog:
            if dialog.exec():h.update_shot(root,dialog.value())

    def show_status_menu(self, item):
        if item is None or item is self.bulk_row:
            return
        root = self.root()
        project = h.load(root)
        shot_id = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        shot = project.shot(shot_id)
        menu = QtWidgets.QMenu(self.table)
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

    def _set_shot_status(self, shot_id, new_status):
        root = self.root()
        project = h.load(root)
        shot = project.shot(shot_id)
        if shot.status != new_status:
            with hou.undos.group('Change SoulShot workflow status'):
                shot.status = new_status
                h.save(root, project)
            h.notify()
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

    @guarded
    def open_navigation(self):
        self.current()
        from .radial import NavigationPie
        actions = [(s.label,lambda key=s.key:self.navigate_pipeline(key)) for s in PIPELINE]
        actions.append(('Organize',self.organize_nodes))
        popup = NavigationPie([label for label,_ in actions],self)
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
        with ui_style.modal(ShotDialog(self,root,h.load(root).shot(shot_id))) as dialog:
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
            with hou.undos.group('Restore Soul Shot section defaults'):
                if section=='Render settings':
                    h.ensure_native_settings(self.root(),self.current())
                    h.ensure_cryptomatte(self.root(),self.current())
                else:
                    defaults(self.root(),self.current(),section.lower())
                h.organize(self.root())
            self.refresh()

    def save_render_mode(self,index):
        preview=self.render_mode.currentData()=='preview'
        if not self._refreshing:
            root=h.scene_root()
            if root is not None:root.setUserData('soulshot.ui_render_mode','preview' if preview else 'final')

    def batch_mode(self):
        return 'preview' if self.render_mode.currentData()=='preview' else 'both'

    def preview_progress(self):
        try:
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
                if data['status'] not in ('failed','complete'):preview_files.mark(manifest,'incomplete')
                self.preview_timer.stop()
        except (hou.Error,RuntimeError,ValueError,OSError,AttributeError):
            self.preview_timer.stop()

    def selection(self):
        project=h._read(self.root())
        return [s.id for s in project.shots if (s.preview_enabled if self.batch_mode()=='preview'
                                               else s.render_enabled or s.comp_enabled)]

    @guarded
    def submit(self):
        if QtWidgets.QMessageBox.question(self,"Submit Soul Shot Queue",
                ("Save the HIP and render a new versioned Houdini VK scene preview?" if self.batch_mode()=='preview' else
                "Save the current HIP and process the checked shots?\n\n"
                "A job snapshot is saved beside the HIP. Existing output files "
                "may be overwritten. Use a different render folder to preserve them.\n"
                "External assets remain linked; avoid modifying them during the job.")) != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        queue = batch.submit(self.root(),self.selection(),self.batch_mode())
        self.show_node(queue)
        self.message.setText(('Preview' if self.batch_mode()=='preview' else 'Final')+" queue submitted. Follow progress in the BATCH TOP network.")
        if self.batch_mode()=='preview':
            self._final_job=None;self._preview_job=queue
        else:self._final_job=queue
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
        with hou.undos.group('Organize Soul Shot'):
            h.refresh_project_structure(self.root())
            from . import obj_workspace
            obj_workspace.organize(self.root())
        self.message.setText(self.root().userData('soulshot.warnings') or 'Aligned shot columns and restored section boundaries.')

    def closeEvent(self,event):
        self.preview_timer.stop()
        self.linked_assets_page.invalidate()
        h.unsubscribe(self)
        super().closeEvent(event)


def focus_node(node, message=None,preview=False):
    global _navigation_serial
    _navigation_serial = globals().get('_navigation_serial',0)+1
    serial = _navigation_serial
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
        except hou.Error as exc:
            if message is not None:
                message.setText('Navigation: ' + str(exc))
    center()
    # Network changes can restore old bounds on the next UI event.
    QtCore.QTimer.singleShot(0, center)
    if message is not None:
        message.setText(node.path())


def create_panel():
    return Panel()
