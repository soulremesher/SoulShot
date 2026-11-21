"""Compact scene defaults and per-property shot override controls."""
from PySide6 import QtCore, QtWidgets
import hou
from .widgets import combo_box
from .settings import resolve_shot_settings
from . import settings_houdini as native, ui_style
from .graph import optional


class Resolution(QtWidgets.QWidget):
    def __init__(self, value):
        super().__init__()
        layout=QtWidgets.QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        self.preset=combo_box()
        ui_style.install_wheel_guard(self.preset)
        from . import resolutions
        try:
            for entry in resolutions.installed():
                if entry is None:self.preset.insertSeparator(self.preset.count())
                else:
                    label,width,height,aspect=entry
                    self.preset.addItem(label,[width,height])
        except (OSError,ValueError,AttributeError,getattr(hou,'Error',RuntimeError)) as exc:
            self.preset.setToolTip('Houdini resolution presets unavailable; custom dimensions remain editable. '+str(exc))
        self.preset.addItem('Custom',None)
        self.custom=QtWidgets.QWidget();row=QtWidgets.QHBoxLayout(self.custom);row.setContentsMargins(0,0,0,0)
        self.width,self.height=QtWidgets.QSpinBox(),QtWidgets.QSpinBox()
        for widget in (self.width,self.height):
            widget.setRange(1,32768)
            widget.setKeyboardTracking(False)
            ui_style.install_wheel_guard(widget)
        row.addWidget(self.width,1);row.addWidget(QtWidgets.QLabel('×'));row.addWidget(self.height,1)
        layout.addWidget(self.preset);layout.addWidget(self.custom)
        self.preset.currentIndexChanged.connect(self.select)
        self.set_value(value)

    def select(self):
        value=self.preset.currentData()
        self.custom.setVisible(value is None)
        if value:self.width.setValue(value[0]);self.height.setValue(value[1])

    def set_value(self,value):
        with QtCore.QSignalBlocker(self.preset):
            index=next((i for i in range(self.preset.count()) if self.preset.itemData(i)==list(value)),self.preset.count()-1)
            self.preset.setCurrentIndex(index)
        self.width.setMaximum(max(32768,int(value[0])))
        self.height.setMaximum(max(32768,int(value[1])))
        self.width.setValue(value[0]);self.height.setValue(value[1]);self.custom.setVisible(self.preset.currentData() is None)

    def value(self):return [self.width.value(),self.height.value()]


class SettingsFields(QtWidgets.QWidget):
    def __init__(self, project, root=None, shot=None):
        super().__init__()
        from .ui import DisclosureSection
        import copy
        shot=copy.deepcopy(shot)
        if shot is not None:
            if shot.width:shot.overrides.setdefault('karma.resolution',[shot.width,shot.height])
            if shot.pixel_aspect:shot.overrides.setdefault('karma.pixel_aspect',shot.pixel_aspect)
        self.project,self.shot=project,shot
        self.controls={};self.toggles={};self.defaults={};self._extras={}
        layout=QtWidgets.QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(8)
        effective=resolve_shot_settings(project,shot)
        baseline=resolve_shot_settings(project)
        source=next((s for s in project.shots if shot is not None and s.id==shot.id),None)
        source=source or next((s for s in project.shots if s.id==project.active),None) or next(iter(project.shots),None)
        node=optional(root,'render_native:'+source.id) if root is not None and source else None
        def group(title,parent_layout=layout):
            section=DisclosureSection(title);parent_layout.addWidget(section)
            form=QtWidgets.QFormLayout();ui_style.configure_form(form);section.fields.addLayout(form)
            return form
        if shot:
            general=group('General')
            self.add(general,'Output folder','output_root',effective['output_root'],baseline['output_root'])
            timing=group('Timing')
            timing.addRow('Scene FPS',QtWidgets.QLabel(f'{project.fps:g} — Inherited'))
        catalog=native.interface_catalog(node)
        self.denoiser_choices=catalog["denoisers"]
        self.engine_choices=catalog["engines"]
        karma=group('Karma Render Settings')
        specifications=[('Render engine','engine'),('Resolution','resolution'),('Pixel aspect','pixel_aspect'),
                        ('Primary samples','samples'),('Minimum samples','min_samples'),
                        ('Variance threshold','variance_threshold'),('Enable denoising','denoise'),('Denoiser','denoiser')]
        for label,key in specifications:
            self.add(karma,label,'karma.'+key,effective['karma'][key],baseline['karma'][key])
        denoise=self.controls['karma.denoise'];denoise.toggled.connect(self.denoise_state)
        if not self.denoiser_choices:
            denoise.setEnabled(False)
            denoise.setToolTip('No denoiser is offered by the installed Karma interface.')
            for toggle_key in ('karma.denoise','karma.denoiser'):
                toggle=self.toggles.get(toggle_key)
                if toggle is not None:
                    toggle.setEnabled(False)
                    toggle.setToolTip('No denoiser is offered by the installed Karma interface.')
        self.denoise_state()
        aov_section=DisclosureSection('AOVs & Cryptomatte');layout.addWidget(aov_section)
        self.aov_sections=[]
        for index,(title,options) in enumerate(catalog['aov_groups']):
            section=DisclosureSection(title);aov_section.fields.addWidget(section)
            form=QtWidgets.QFormLayout();ui_style.configure_form(form);section.fields.addLayout(form)
            self.aov_sections.append(section)
            for key,label,on in options:
                self.add(form,label,'aovs.'+key,effective['aovs'].get(key,on),baseline['aovs'].get(key,on))
            section.set_expanded(index==0)
        crypto=group('Cryptomatte',aov_section.fields)
        for key,label in (('primitives','Primitives'),('materials','Materials')):
            self.add(crypto,label,'crypto.'+key,effective['crypto'][key],baseline['crypto'][key])

    def _browse_output_root(self, line_edit):
        from pathlib import Path
        from .paths import preserve_alias
        original=line_edit.text().strip() or '$HIP'
        initial=Path(hou.expandString(original))
        while not initial.is_dir() and initial.parent!=initial:
            initial=initial.parent
        picker=QtWidgets.QFileDialog(self,'Shot output folder',str(initial))
        picker.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog,True)
        picker.setOption(QtWidgets.QFileDialog.Option.ShowDirsOnly,True)
        picker.setFileMode(QtWidgets.QFileDialog.FileMode.Directory)
        picker.setAcceptMode(QtWidgets.QFileDialog.AcceptMode.AcceptOpen)
        with ui_style.modal(picker):
            if picker.exec() and picker.selectedFiles():
                line_edit.setText(preserve_alias(picker.selectedFiles()[0],original))

    def add(self,form,label,key,value,default):
        extra=None
        if key=='karma.engine':
            widget=combo_box()
            ui_style.install_wheel_guard(widget)
            for token,text in self.engine_choices:widget.addItem(text,token)
        elif key=='karma.denoiser':
            widget=combo_box()
            ui_style.install_wheel_guard(widget)
            widget.setPlaceholderText('Select denoiser')
            for token,text in self.denoiser_choices:widget.addItem(text,token)
            if value and widget.findData(value)<0:widget.addItem(value+' (unavailable)',value)
        elif key=='karma.resolution':widget=Resolution(value)
        elif isinstance(value,bool):widget=QtWidgets.QCheckBox()
        elif key=='karma.pixel_aspect':
            widget=QtWidgets.QDoubleSpinBox();widget.setDecimals(4);widget.setRange(0.001,100.0)
            widget.setMinimumWidth(84);widget.setKeyboardTracking(False);ui_style.install_wheel_guard(widget)
        elif key=='karma.variance_threshold':
            widget=QtWidgets.QDoubleSpinBox();widget.setDecimals(6);widget.setRange(0.000001,10.0)
            widget.setMinimumWidth(96);widget.setKeyboardTracking(False);ui_style.install_wheel_guard(widget)
        elif isinstance(value,int):
            widget=QtWidgets.QSpinBox();widget.setRange(1,100000)
            widget.setMinimumWidth(84);widget.setKeyboardTracking(False);ui_style.install_wheel_guard(widget)
        elif isinstance(value,float):
            widget=QtWidgets.QDoubleSpinBox();widget.setDecimals(6);widget.setRange(0.000001,1000000.0)
            widget.setMinimumWidth(96);widget.setKeyboardTracking(False);ui_style.install_wheel_guard(widget)
        else:
            widget=QtWidgets.QLineEdit()
            if key=='output_root':
                extra=QtWidgets.QPushButton()
                ui_style.browse_button(extra)
                extra.clicked.connect(lambda checked=False,w=widget:self._browse_output_root(w))
        selection=key.startswith(('aovs.','crypto.'))
        if selection:widget.setText(label)
        self.controls[key]=widget;self.defaults[key]=default
        if extra is not None:self._extras[key]=extra
        self.set_value(widget,value)
        if self.shot:
            row=QtWidgets.QHBoxLayout();row.setContentsMargins(0,0,0,0);row.addWidget(widget,1)
            if extra is not None:row.addWidget(extra)
            toggle=QtWidgets.QCheckBox('Override');toggle.setChecked(key in self.shot.overrides)
            self.toggles[key]=toggle;row.addWidget(toggle)
            widget.setEnabled(toggle.isChecked());widget.setToolTip('Overridden' if toggle.isChecked() else 'Inherited from Scene Settings')
            if extra is not None:extra.setEnabled(toggle.isChecked())
            toggle.toggled.connect(lambda on,k=key:self.override_state(k,on))
            if selection:form.addRow(row)
            else:form.addRow(label,row)
        elif selection:form.addRow(widget)
        elif extra is not None:
            row=QtWidgets.QHBoxLayout();row.setContentsMargins(0,0,0,0);row.addWidget(widget,1);row.addWidget(extra)
            form.addRow(label,row)
        else:form.addRow(label,widget)

    def override_state(self,key,on):
        widget=self.controls[key]
        if key in ('karma.denoise','karma.denoiser') and not self.denoiser_choices:
            widget.setEnabled(False)
            widget.setToolTip('No denoiser is offered by the installed Karma interface.')
            return
        if not on:self.set_value(widget,self.defaults[key])
        if key=='karma.denoiser' and on and widget.currentIndex()<0 and widget.count():widget.setCurrentIndex(0)
        widget.setEnabled(on);widget.setToolTip('Overridden' if on else 'Inherited from Scene Settings')
        extra=self._extras.get(key)
        if extra is not None:extra.setEnabled(on)
        self.denoise_state()

    def denoise_state(self):
        enabled=bool(self.denoiser_choices) and self.controls['karma.denoise'].isChecked()
        method=self.controls['karma.denoiser']
        if not self.shot and enabled and method.currentIndex()<0 and method.count():method.setCurrentIndex(0)
        method.setEnabled(enabled and (not self.shot or self.toggles['karma.denoiser'].isChecked()))

    @staticmethod
    def set_value(widget,value):
        with QtCore.QSignalBlocker(widget):
            if isinstance(widget,Resolution):widget.set_value(value)
            elif isinstance(widget,QtWidgets.QComboBox):
                index=widget.findData(value)
                widget.setCurrentIndex(index)
            elif isinstance(widget,QtWidgets.QCheckBox):widget.setChecked(value)
            elif isinstance(widget,(QtWidgets.QSpinBox,QtWidgets.QDoubleSpinBox)):widget.setValue(value)
            else:widget.setText(value)

    @staticmethod
    def get_value(widget):
        if isinstance(widget,Resolution):return widget.value()
        if isinstance(widget,QtWidgets.QComboBox):return widget.currentData() or ''
        if isinstance(widget,QtWidgets.QCheckBox):return widget.isChecked()
        if isinstance(widget,(QtWidgets.QSpinBox,QtWidgets.QDoubleSpinBox)):return widget.value()
        return widget.text()

    def values(self):
        values={key:self.get_value(widget) for key,widget in self.controls.items()
                if not self.shot or self.toggles[key].isChecked()}
        # No menu selection is fabricated when an installed node has no denoisers.
        effective=resolve_shot_settings(self.project,self.shot)['karma']
        if values.get('karma.denoise',effective['denoise']) and not values.get('karma.denoiser',effective['denoiser']):
            raise ValueError('Choose an available native denoiser before enabling denoising.')
        return values

    def apply_scene(self,project):
        for key,value in self.values().items():
            group,name=key.split('.',1)
            if group=='karma':
                if name in ('engine','resolution','pixel_aspect'):project.karma.pop(name,None)
                if name=='engine':project.render_engine=value
                elif name=='resolution':project.width,project.height=value
                elif name=='pixel_aspect':project.pixel_aspect=value
                else:project.karma[name]=value
            elif group=='aovs':
                if project.global_aovs is None:project.global_aovs={}
                project.global_aovs[name]=value
            elif group=='crypto':setattr(project,'crypto_'+name,value)
        return project
