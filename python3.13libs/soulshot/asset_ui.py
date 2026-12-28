"""Characters and Linked Assets pages. File and USD inspection is on demand."""
import atexit
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from PySide6 import QtCore,QtWidgets
from shiboken6 import isValid
from . import houdini as h,characters,dependencies
from .model import Character,shot_sort_key
import traceback
from .graph import optional
from . import ui_style

class _WorkerPool:
    def __init__(self):
        self._pool=None

    def _ensure(self):
        if self._pool is None:
            self._pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='SoulShotDependencies')
            atexit.register(self.shutdown)
        return self._pool

    def submit(self,*args,**kwargs):
        return self._ensure().submit(*args,**kwargs)

    def shutdown(self):
        if self._pool is not None:
            self._pool.shutdown(wait=False)


_workers=_WorkerPool()


def action(layout,label,fn):
    button=QtWidgets.QPushButton(label);button.clicked.connect(lambda checked=False:fn());layout.addWidget(button);return button


def report(widget,fn):
    try:return fn()
    except Exception as exc:QtWidgets.QMessageBox.warning(widget,'SoulShot',str(exc))


class CharacterDialog(QtWidgets.QDialog):
    def __init__(self,parent,value=None,root=None):
        super().__init__(parent);self.original=value;self.setWindowTitle('Edit Character' if value else 'Add Character');self.resize(520,220)
        ui_style.install(self)
        from .ui import dialog_heading,DisclosureSection
        layout=ui_style.dialog_layout(self)
        dialog_heading(layout,'Edit Character' if value else 'Add Character','Configure the USD character asset, optional rig, and shot assignments.')
        form=QtWidgets.QFormLayout();ui_style.configure_form(form);layout.addLayout(form)
        self.name=QtWidgets.QLineEdit(value.name if value else '');self.path=QtWidgets.QLineEdit(value.path if value else '')
        self.path.setPlaceholderText('Path to character USD file');form.addRow('Name',self.name)
        path_row=QtWidgets.QHBoxLayout();path_row.setContentsMargins(0,0,0,0);path_row.addWidget(self.path,1)
        self.browse_button=QtWidgets.QPushButton('Browse...');self.browse_button.clicked.connect(lambda checked=False:report(self,self.browse))
        path_row.addWidget(self.browse_button);form.addRow('USD Character',path_row)
        ui_style.browse_button(self.browse_button)
        self.rig_path=QtWidgets.QLineEdit(value.rig_path if value else '')
        self.rig_path.setPlaceholderText('Path to rig geometry file (optional)')
        rig_row=QtWidgets.QHBoxLayout();rig_row.setContentsMargins(0,0,0,0);rig_row.addWidget(self.rig_path,1)
        self.rig_browse=QtWidgets.QPushButton('Browse...')
        self.rig_browse.clicked.connect(lambda checked=False:report(self,lambda:self.browse(rig=True)))
        rig_row.addWidget(self.rig_browse);form.addRow('Rig',rig_row)
        ui_style.browse_button(self.rig_browse)
        hint=QtWidgets.QLabel('Use an asset with a default prim. Animation layers should target the character namespace shown in the registry tooltip.')
        hint.setWordWrap(True);hint.setProperty('soulshotText','secondary');layout.addWidget(hint)
        self.inclusions=None
        if root is not None:
            section=DisclosureSection('Include in Shots')
            self.inclusions=QtWidgets.QTreeWidget();self.inclusions.setHeaderHidden(True);self.inclusions.setRootIsDecorated(False)
            self.inclusions.setAlternatingRowColors(True);self.inclusions.setUniformRowHeights(True)
            for shot in sorted(h.load(root).shots,key=shot_sort_key):
                item=QtWidgets.QTreeWidgetItem([shot.name]);item.setData(0,QtCore.Qt.ItemDataRole.UserRole,shot.id)
                item.setCheckState(0,QtCore.Qt.CheckState.Checked if value and value.id in shot.characters else QtCore.Qt.CheckState.Unchecked)
                self.inclusions.addTopLevelItem(item)
            section.fields.addWidget(self.inclusions);layout.addWidget(section,1);self.resize(520,460)
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Save|QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(lambda:report(self,self.check));buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)
        self.name.setFocus()
    def browse(self,rig=False):
        from pathlib import Path
        from .paths import preserve_alias
        field=self.rig_path if rig else self.path
        original=field.text().strip() or '$HIP'
        initial=Path(h.hou.expandString(original))
        if not initial.is_dir(): initial=initial.parent
        while not initial.is_dir() and initial.parent!=initial: initial=initial.parent
        picker=QtWidgets.QFileDialog(self,'Character rig file' if rig else 'Character USD file',str(initial))
        picker.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog,True)
        picker.setFileMode(QtWidgets.QFileDialog.FileMode.ExistingFile)
        picker.setNameFilter('Houdini geometry (*.bgeo *.bgeo.sc *.geo *.geo.sc);;All files (*)' if rig else 'USD files (*.usd *.usda *.usdc *.usdz);;All files (*)')
        picker.setAcceptMode(QtWidgets.QFileDialog.AcceptMode.AcceptOpen)
        with ui_style.modal(picker):
            if picker.exec() and picker.selectedFiles():
                field.setText(preserve_alias(picker.selectedFiles()[0],original))

    def value(self):
        return replace(self.original,name=self.name.text().strip(),path=self.path.text(),rig_path=self.rig_path.text()) if self.original else Character(self.name.text().strip(),self.path.text(),rig_path=self.rig_path.text())
    def check(self):self.value().validate();self.accept()


class CharactersPage(QtWidgets.QWidget):
    def __init__(self,panel):
        super().__init__();self.panel=panel;self.busy=False
        self.setMinimumSize(0,0)
        layout=QtWidgets.QVBoxLayout(self);layout.setContentsMargins(8,8,8,8);layout.setSpacing(7)
        title=QtWidgets.QLabel('Characters');ui_style.heading(title);layout.addWidget(title)
        self.registry=QtWidgets.QTreeWidget();self.registry.setHeaderLabels(['Character','USD','Rig']);self.registry.setRootIsDecorated(False);self.registry.setMinimumHeight(48);self.registry.setMinimumWidth(0);layout.addWidget(self.registry,1)
        header=self.registry.header()
        header.setSectionResizeMode(0,QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1,QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2,QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.empty_label=QtWidgets.QLabel('No characters registered yet.')
        self.empty_label.setProperty('soulshotText','secondary');self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)
        row=QtWidgets.QHBoxLayout();row.setSpacing(6);layout.addLayout(row)
        self.add_button=action(row,'Add',lambda:report(self,self.add))
        ui_style.primary(self.add_button)
        self.edit_button=action(row,'Edit',lambda:report(self,self.edit))
        self.remove_button=action(row,'Remove',lambda:report(self,self.remove))
        ui_style.danger(self.remove_button)
        self.registry.itemSelectionChanged.connect(self.selection_state)
        self.registry.setAlternatingRowColors(True)
        self.registry.setUniformRowHeights(True)
        self.selection_state()
        self.registry.itemDoubleClicked.connect(lambda *_:report(self,self.edit))

    def minimumSizeHint(self):
        return QtCore.QSize(0,80)
    def selection_state(self):
        enabled=bool(self.registry.selectedItems())
        self.edit_button.setEnabled(enabled);self.remove_button.setEnabled(enabled)
        self.empty_label.setVisible(self.registry.topLevelItemCount()==0)
    def root(self):return self.panel.root()
    def selected(self):
        item=self.registry.currentItem();return item.data(0,QtCore.Qt.ItemDataRole.UserRole) if item else None
    def refresh(self):
        if h.scene_root() is None:
            self.registry.clear();self._registry_signature=None;self.selection_state();return
        root=self.root();records=[]
        for c in h._read(root).characters:
            source=optional(root,characters.source_role(c.id))
            path=characters.file_parm(source).unexpandedString() if source is not None else c.path
            records.append((c,path))
        signature=(root.sessionId(),tuple((c.id,c.name,c.key,path,c.rig_path) for c,path in records))
        if signature==getattr(self,'_registry_signature',None):return
        cid=self.selected();self.busy=True
        self.registry.setUpdatesEnabled(False)
        try:
            with QtCore.QSignalBlocker(self.registry):
                self.registry.clear()
                for c,path in records:
                    item=QtWidgets.QTreeWidgetItem([c.name,path,c.rig_path]);item.setData(0,QtCore.Qt.ItemDataRole.UserRole,c.id);self.registry.addTopLevelItem(item)
                    item.setToolTip(1,path+'\nNamespace: /Characters/'+c.key)
                    item.setToolTip(2,c.rig_path or 'No rig configured')
                    if c.id==cid:self.registry.setCurrentItem(item)
                if self.registry.currentItem() is None and self.registry.topLevelItemCount():self.registry.setCurrentItem(self.registry.topLevelItem(0))
            self._registry_signature=signature
        finally:
            self.registry.setUpdatesEnabled(True);self.busy=False;self.selection_state()
    @h.construction
    def save_dialog(self,dialog):
        from . import batch, obj_workspace
        root=self.root();value=dialog.value()
        batch.assert_idle(optional(root,'topnet'))
        with h.hou.undos.group('Edit SoulShot character'),characters.mutation(root,'Character and shots'):
            characters.upsert(root,value)
            if dialog.inclusions is not None:
                changed_any=False
                for i in range(dialog.inclusions.topLevelItemCount()):
                    item=dialog.inclusions.topLevelItem(i)
                    changed_any=True
                    characters.assign(root,item.data(0,QtCore.Qt.ItemDataRole.UserRole),value.id,
                                      item.checkState(0)==QtCore.Qt.CheckState.Checked,sync_workspace=False)
                if changed_any:
                    obj_workspace.sync(root)
                    h.organize(root)
        self.refresh()
        warnings=root.userData('soulshot.obj_warnings')
        if warnings:self.panel.message.setText(warnings)
    def add(self):
        with ui_style.modal(CharacterDialog(self,root=self.root())) as dialog:
            if dialog.exec():self.save_dialog(dialog)
    def edit(self):
        cid=self.selected()
        if not cid:return
        c=next((c for c in h.load(self.root()).characters if c.id==cid),None)
        if c is None:
            self.refresh()
            raise ValueError('The selected character no longer exists in this scene.')
        source=optional(self.root(),characters.source_role(cid))
        path=characters.file_parm(source).unexpandedString() if source is not None else c.path
        with ui_style.modal(CharacterDialog(self,replace(c,path=path),self.root())) as dialog:
            if dialog.exec():self.save_dialog(dialog)
    def remove(self):
        cid=self.selected()
        if not cid:return
        answer=QtWidgets.QMessageBox.question(self,'Remove Character?','Remove this character from the registry and all shots? Existing nodes and animation paths will be kept bypassed.',QtWidgets.QMessageBox.StandardButton.Yes|QtWidgets.QMessageBox.StandardButton.Cancel,QtWidgets.QMessageBox.StandardButton.Cancel)
        if answer==QtWidgets.QMessageBox.StandardButton.Yes:characters.remove(self.root(),cid);self.refresh()


class DependencySignals(QtCore.QObject):done=QtCore.Signal(int,object,object)


class AssetFixDialog(QtWidgets.QDialog):
    """Full dependency details live here, not in the narrow sidebar."""
    def __init__(self,parent,rows):
        super().__init__(parent);self.rows=list(rows);self.paths=[];self.changed=False
        ui_style.install(self)
        self.setWindowTitle('Fix Linked Assets');self.resize(1100,560)
        from .ui import dialog_heading
        layout=ui_style.dialog_layout(self)
        dialog_heading(layout,'Fix Linked Assets','Review detected external dependencies and update editable asset paths.')
        self.table=QtWidgets.QTableWidget(len(self.rows),6)
        self.table.setHorizontalHeaderLabels(['Asset','Original path','Resolved path','Availability','Used by','Source'])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0,150);self.table.setColumnWidth(1,310);self.table.setColumnWidth(2,240)
        for index,row in enumerate(self.rows):
            for column,text in enumerate((row.name,row.original,row.resolved,row.status,row.source,row.kind)):
                item=QtWidgets.QTableWidgetItem(text);item.setToolTip(text+('\n'+row.reason if row.reason else ''))
                self.table.setItem(index,column,item)
            path=QtWidgets.QLineEdit(row.original)
            path.setReadOnly(not row.editable)
            path.setToolTip(row.reason or 'Edit this path; Save applies changes in one undoable operation.')
            self.table.setCellWidget(index,1,path);self.paths.append(path)
            self.table.setRowHeight(index,max(path.minimumSizeHint().height(),path.sizeHint().height()))
        layout.addWidget(self.table,1)
        footer=QtWidgets.QHBoxLayout();layout.addLayout(footer)
        action(footer,'Replace prefix...',lambda:report(self,self.replace_prefix))
        footer.addStretch(1)
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Save|QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(lambda:report(self,self.save));buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        ui_style.dialog_buttons(buttons)
    def save(self):
        changes=[(row,path.text()) for row,path in zip(self.rows,self.paths) if row.editable and path.text()!=row.original]
        if changes:dependencies.apply(changes);self.changed=True
        self.accept()
    def replace_prefix(self):
        dialog=QtWidgets.QDialog(self);dialog.setWindowTitle('Preview Path Prefix Replacement');dialog.resize(720,440)
        ui_style.install(dialog)
        from .ui import dialog_heading
        layout=ui_style.dialog_layout(dialog)
        dialog_heading(layout,'Replace Path Prefix','Preview and apply a path prefix substitution across editable asset links.')
        form=QtWidgets.QFormLayout();ui_style.configure_form(form);layout.addLayout(form)
        old=QtWidgets.QLineEdit();new=QtWidgets.QLineEdit();form.addRow('Replace prefix',old);form.addRow('With',new)
        table=QtWidgets.QTableWidget(0,3);table.setHorizontalHeaderLabels(['Original','Replacement','Parameter'])
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        table.horizontalHeader().setSectionResizeMode(0,QtWidgets.QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(1,QtWidgets.QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(2,QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers);layout.addWidget(table,1)
        selected={i.row() for i in self.table.selectionModel().selectedRows()};plan=[]
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Apply|QtWidgets.QDialogButtonBox.StandardButton.Cancel);layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)
        apply_btn=buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Apply)
        def update():
            plan[:]=[(i,new.text()+path.text()[len(old.text()):]) for i,(row,path) in enumerate(zip(self.rows,self.paths))
                     if old.text() and row.editable and (not selected or i in selected) and path.text().startswith(old.text())]
            table.setRowCount(len(plan))
            for index,(i,value) in enumerate(plan):
                for col,text in enumerate((self.paths[i].text(),value,self.rows[i].source)):
                    table.setItem(index,col,QtWidgets.QTableWidgetItem(text))
            apply_btn.setEnabled(bool(plan))
        def apply():
            if not plan:return
            for i,value in plan:self.paths[i].setText(value)
            dialog.accept()
        old.textChanged.connect(update);new.textChanged.connect(update)
        old.returnPressed.connect(apply);new.returnPressed.connect(apply)
        apply_btn.clicked.connect(apply)
        buttons.rejected.connect(dialog.reject)
        old.setFocus()
        with ui_style.modal(dialog):update();dialog.exec()


class LinkedAssetsPage(QtWidgets.QWidget):
    def __init__(self,panel):
        super().__init__();self.panel=panel;self.rows=[];self.busy=False;self.generation=0;self._scanned=False
        closed=self._closed=[False]
        self.destroyed.connect(lambda *_:closed.__setitem__(0,True))
        self.signals=DependencySignals(self);self.signals.done.connect(self.finish,QtCore.Qt.ConnectionType.QueuedConnection)
        layout=QtWidgets.QVBoxLayout(self);layout.setContentsMargins(10,12,10,10);layout.setSpacing(10)
        title=QtWidgets.QLabel('Linked Assets');ui_style.heading(title);layout.addWidget(title)
        row=QtWidgets.QHBoxLayout();row.setSpacing(6);layout.addLayout(row)
        action(row,'Refresh',lambda:report(self,self.scan))
        self.fix_button=action(row,'Fix...',lambda:report(self,self.fix));self.fix_button.setEnabled(False)
        self.table=QtWidgets.QListWidget()
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True);layout.addWidget(self.table,1)
        self.table.itemDoubleClicked.connect(lambda *_:report(self,self.fix))
        self.message=QtWidgets.QPlainTextEdit();self.message.setReadOnly(True);self.message.setMaximumHeight(150)
        self.message.setPlainText('Hardcoded absolute asset inputs are listed here. $variable and relative paths are excluded.');layout.addWidget(self.message)
    def invalidate(self):
        self.generation+=1;self._scanned=False;self._iterator=None;self.rows=[];self.display()
    def ensure_scanned(self):
        if not self._scanned:self.scan()
    def scan(self):
        if h.scene_root() is None:
            self.invalidate();self.message.setPlainText('');return
        self.generation+=1;generation=self.generation;self._scanned=True
        self.fix_button.setEnabled(False);self.message.setPlainText('Collecting asset inputs...')
        collected=[];iterator=dependencies.collect_iter(lambda:self._closed[0] or generation!=self.generation)
        self._iterator=iterator
        def chunk():
            if not isValid(self) or self._closed[0] or generation!=self.generation:return
            timer=QtCore.QElapsedTimer();timer.start()
            try:
                while timer.elapsed()<8:
                    item=next(iterator)
                    if item is not None:collected.append(item)
            except StopIteration:
                self._iterator=None;self.rows=collected;self.display()
                self.message.setPlainText(f'{len(collected)} asset links; checking file availability...')
                self.inspect(generation,list(collected));return
            except Exception as exc:
                self._iterator=None;self._scanned=False;self.rows=collected;self.display()
                self.message.setPlainText('Asset collection failed: '+str(exc));traceback.print_exc();return
            QtCore.QTimer.singleShot(0,chunk)
        QtCore.QTimer.singleShot(0,chunk)
    def inspect(self,generation,snapshot):
        future=_workers.submit(dependencies.inspect,snapshot,lambda:self._closed[0] or generation!=self.generation)
        def completed(task):
            try:
                try:rows,warnings=task.result()
                except Exception as exc:
                    traceback.print_exc();rows,warnings=snapshot,[str(exc)]
                if isValid(self) and isValid(self.signals):
                    self.signals.done.emit(generation,rows,warnings)
            except RuntimeError:pass
        future.add_done_callback(completed)
    def finish(self,generation,rows,warnings):
        if not isValid(self) or generation!=self.generation:return
        self.rows=list(rows);self.display()
        missing=sum(r.status.startswith('Missing') or r.status=='Unresolved' for r in self.rows)
        self.message.setPlainText(f'{len(self.rows)} absolute asset links; {missing} missing/unresolved.'+('\n\n'+'\n\n'.join(warnings) if warnings else ''))
    def display(self):
        signature=tuple((r.name,r.source,r.original,r.status,r.reason) for r in self.rows)
        if signature==getattr(self,'_display_signature',None):
            self.fix_button.setEnabled(bool(self.rows));return
        self.busy=True
        self.table.setUpdatesEnabled(False)
        try:
            selected={self.table.item(i.row()).data(QtCore.Qt.ItemDataRole.UserRole) for i in self.table.selectedIndexes()}
            with QtCore.QSignalBlocker(self.table):
                self.table.clear()
                for row in self.rows:
                    item=QtWidgets.QListWidgetItem(row.name)
                    item.setData(QtCore.Qt.ItemDataRole.UserRole,row.source)
                    item.setToolTip(row.original+'\n'+row.source+'\n'+row.status+('\n'+row.reason if row.reason else ''))
                    self.table.addItem(item)
                    item.setSelected(row.source in selected)
            self.fix_button.setEnabled(bool(self.rows))
            self._display_signature=signature
        finally:self.table.setUpdatesEnabled(True);self.busy=False
    def fix(self):
        if not self.rows:return
        # Keep the full inventory accessible; selection is mirrored in the dialog.
        dialog=AssetFixDialog(self,self.rows)
        selected={i.row() for i in self.table.selectedIndexes()}
        for index in selected:
            dialog.table.selectionModel().select(dialog.table.model().index(index,0),QtCore.QItemSelectionModel.SelectionFlag.Select|QtCore.QItemSelectionModel.SelectionFlag.Rows)
        with ui_style.modal(dialog):
            if dialog.exec() and dialog.changed:self.scan()
