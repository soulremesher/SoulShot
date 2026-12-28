"""Farm Settings dialog and non-blocking background status poller."""
import threading
import hou
from PySide6 import QtCore, QtWidgets
from shiboken6 import isValid
from . import farm, houdini as h, ui_style
from .paths import preserve_alias
from .settings import resolve_farm_settings, validate_farm


class FarmStatusPoller(QtCore.QObject):
    """Queries detached farm backends on a daemon thread without blocking Qt."""
    polled = QtCore.Signal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._stopped = False

    def poll(self, receipt, machine_cfg):
        if self._busy or self._stopped or receipt is None:
            return
        try:
            backend = farm.get_backend(receipt.backend)
        except Exception as exc:
            if not self._stopped and isValid(self):
                self.polled.emit(f'Farm status error: {exc}', False)
            return
        if not getattr(backend, 'thread_safe_status', True):
            text, running = '', False
            try:
                text, running = backend.status(receipt, machine_cfg)
            except Exception as exc:
                text, running = f'Farm status error: {exc}', False
            if not self._stopped and isValid(self):
                self.polled.emit(text, running)
            return
        self._busy = True

        def worker():
            text, running = '', False
            try:
                text, running = backend.status(receipt, machine_cfg)
            except Exception as exc:
                text, running = f'Farm status error: {exc}', True
            finally:
                self._busy = False
            if not self._stopped and isValid(self):
                self.polled.emit(text, running)

        threading.Thread(target=worker, daemon=True).start()

    def stop(self):
        self._stopped = True


class FarmSettingsDialog(QtWidgets.QDialog):
    """Configure per-scene farm options (Project.farm) and workstation paths."""
    _test_done = QtCore.Signal(str, str)

    def __init__(self, parent, root):
        super().__init__(parent)
        from .ui import button, dialog_heading, disclosure_form, spin
        self.root = root
        self.project = h.load(root)
        self.farm_cfg = resolve_farm_settings(self.project)
        self.machine_cfg = farm.load_machine_config()
        self._test_done.connect(self._on_test_done, QtCore.Qt.ConnectionType.QueuedConnection)

        ui_style.install(self)
        self.setWindowTitle('Farm Settings')
        self.resize(560, 680)
        layout = ui_style.dialog_layout(self)
        dialog_heading(
            layout,
            'Multi-PC Farm Settings',
            'Scene settings travel with the HIP; workstation paths stay local to this PC.',
        )

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        content = QtWidgets.QWidget()
        fields = QtWidgets.QVBoxLayout(content)
        fields.setContentsMargins(0, 0, 4, 0)
        fields.setSpacing(10)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        scene_form = disclosure_form(fields, 'Scene Farm Settings (Saved in HIP)')
        self.chunk_size = spin(self.farm_cfg['chunk_size'], 1, 10000)
        self.chunk_size.setToolTip('Frames per render task sent to a worker PC. (All farm backends)')
        self.comp_chunk_size = spin(self.farm_cfg['comp_chunk_size'], 1, 10000)
        self.comp_chunk_size.setToolTip('Frames per Copernicus comp task. (All farm backends)')
        self.client_group = QtWidgets.QLineEdit(self.farm_cfg['client_group'])
        self.client_group.setPlaceholderText('Blank = all clients (or Deadline Group)')
        self.client_group.setToolTip('HQueue client group or Deadline Group. Ignored by PDG Farm.')
        self.comp_client_group = QtWidgets.QLineEdit(self.farm_cfg['comp_client_group'])
        self.comp_client_group.setPlaceholderText('Optional: e.g. home (prevents GDrive sync races)')
        self.comp_client_group.setToolTip('Optional group override for Comp jobs. (HQueue / Deadline)')
        self.priority = spin(self.farm_cfg['priority'], 0, 100)
        self.priority.setToolTip('Job priority 0-100. (HQueue / Deadline)')
        self.concurrent_tasks = spin(self.farm_cfg['concurrent_tasks'], 1, 16)
        self.concurrent_tasks.setToolTip('Keep at 1 for Karma XPU to prevent GPU VRAM exhaustion. (Deadline)')
        self.sync_wait_seconds = spin(self.farm_cfg['sync_wait_seconds'], 0, 600)
        self.sync_wait_seconds.setToolTip('Seconds workers wait for GDrive/cloud-synced HIP and EXR files. (HQueue)')
        self.skip_comp_on_farm = QtWidgets.QCheckBox('Render only on farm (skip Comp jobs)')
        self.skip_comp_on_farm.setChecked(self.farm_cfg['skip_comp_on_farm'])

        self.snapshot_dir = QtWidgets.QLineEdit(self.farm_cfg['snapshot_dir'])
        self.snapshot_dir.setPlaceholderText('Blank = save snapshot beside $HIP')
        snap_row = QtWidgets.QHBoxLayout()
        snap_row.setContentsMargins(0, 0, 0, 0)
        snap_row.addWidget(self.snapshot_dir, 1)
        ui_style.browse_button(button('Browse...', lambda: self._browse_dir(self.snapshot_dir, '$HIP'), snap_row))

        self.scheduler_node = QtWidgets.QLineEdit(self.farm_cfg['scheduler_node'])
        self.scheduler_node.setPlaceholderText('Optional custom TOP scheduler name in BATCH_<scene>')

        scene_form.addRow('Render chunk size', self.chunk_size)
        scene_form.addRow('Comp chunk size', self.comp_chunk_size)
        scene_form.addRow('Client group / pool', self.client_group)
        scene_form.addRow('Comp group override', self.comp_client_group)
        scene_form.addRow('Priority (0-100)', self.priority)
        scene_form.addRow('Concurrent tasks', self.concurrent_tasks)
        scene_form.addRow('Cloud sync wait (s)', self.sync_wait_seconds)
        scene_form.addRow('', self.skip_comp_on_farm)
        scene_form.addRow('Snapshot folder', snap_row)
        scene_form.addRow('PDG scheduler node', self.scheduler_node)

        ws_form = disclosure_form(fields, 'Workstation Connection (Local to This PC)')
        self.hqueue_server = QtWidgets.QLineEdit(self.machine_cfg['hqueue_server'])
        self.hqueue_server.setPlaceholderText('http://localhost:5000 or http://<tailscale-ip>:5000')
        self.hqueue_hqroot = QtWidgets.QLineEdit(self.machine_cfg['hqueue_hqroot'])
        self.hqueue_hqroot.setPlaceholderText('Optional $HQROOT SMB share for PDG Farm')
        hq_row = QtWidgets.QHBoxLayout()
        hq_row.setContentsMargins(0, 0, 0, 0)
        hq_row.addWidget(self.hqueue_hqroot, 1)
        ui_style.browse_button(button('Browse...', lambda: self._browse_dir(self.hqueue_hqroot, '$HQROOT'), hq_row))

        self.hqueue_hfs = QtWidgets.QLineEdit(self.machine_cfg['hqueue_hfs'])
        self.hqueue_hfs.setPlaceholderText('Blank = use worker hython on PATH')

        self.shared_soulshot_root = QtWidgets.QLineEdit(self.machine_cfg['shared_soulshot_root'])
        self.shared_soulshot_root.setPlaceholderText('Optional $VAR/SoulShot path injected to workers')
        ss_row = QtWidgets.QHBoxLayout()
        ss_row.setContentsMargins(0, 0, 0, 0)
        ss_row.addWidget(self.shared_soulshot_root, 1)
        ui_style.browse_button(button('Browse...', lambda: self._browse_dir(self.shared_soulshot_root, '$SOULSHOT_ROOT'), ss_row))

        self.deadline_command = QtWidgets.QLineEdit(self.machine_cfg['deadline_command'])
        self.deadline_command.setPlaceholderText('Auto-detect deadlinecommand.exe if blank')
        dl_row = QtWidgets.QHBoxLayout()
        dl_row.setContentsMargins(0, 0, 0, 0)
        dl_row.addWidget(self.deadline_command, 1)
        ui_style.browse_button(button('Browse...', self._browse_file, dl_row))

        ws_form.addRow('HQueue server URL', self.hqueue_server)
        ws_form.addRow('HQueue $HQROOT', hq_row)
        ws_form.addRow('Worker $HFS (opt)', self.hqueue_hfs)
        ws_form.addRow('Shared SoulShot dir', ss_row)
        ws_form.addRow('Deadline CLI path', dl_row)

        test_row = QtWidgets.QHBoxLayout()
        self.test_hq_btn = button('Test HQueue Connection', self.test_hqueue, test_row)
        self.test_dl_btn = button('Test Deadline CLI', self.test_deadline, test_row)
        test_row.addStretch(1)
        fields.addLayout(test_row)

        self.status_label = QtWidgets.QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setProperty('soulshotText', 'secondary')
        fields.addWidget(self.status_label)
        fields.addStretch(1)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Save |
            QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.check_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ui_style.dialog_buttons(buttons)

    def _browse_dir(self, line_edit, default_alias):
        initial = hou.expandString(line_edit.text().strip() or default_alias)
        picker = QtWidgets.QFileDialog(self, 'Select Folder', initial)
        picker.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog, True)
        picker.setOption(QtWidgets.QFileDialog.Option.ShowDirsOnly, True)
        picker.setFileMode(QtWidgets.QFileDialog.FileMode.Directory)
        with ui_style.modal(picker):
            if picker.exec() and picker.selectedFiles():
                chosen = picker.selectedFiles()[0]
                line_edit.setText(preserve_alias(chosen, line_edit.text().strip() or default_alias))

    def _browse_file(self):
        picker = QtWidgets.QFileDialog(self, 'Select deadlinecommand')
        picker.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog, True)
        picker.setFileMode(QtWidgets.QFileDialog.FileMode.ExistingFile)
        with ui_style.modal(picker):
            if picker.exec() and picker.selectedFiles():
                self.deadline_command.setText(picker.selectedFiles()[0].replace('\\', '/'))

    def _on_test_done(self, kind, details):
        if not isValid(self):
            return
        btn = self.test_hq_btn if kind == 'hq' else self.test_dl_btn
        btn.setEnabled(True)
        self.status_label.setText(details)

    def test_hqueue(self):
        from . import farm_hqueue
        url = self.hqueue_server.text()
        self.test_hq_btn.setEnabled(False)
        self.status_label.setText('Testing HQueue connection...')
        def worker():
            try:
                res = farm_hqueue.test_connection(url, timeout=3.0)
                details = res['message']
                if res['ok'] and res['groups']:
                    details += f'\nGroups: {", ".join(res["groups"])}'
                if res['ok'] and res['clients']:
                    details += f'\nClients: {", ".join(res["clients"][:8])}'
            except Exception as exc:
                details = f'HQueue test failed: {exc}'
            if isValid(self):
                self._test_done.emit('hq', details)
        threading.Thread(target=worker, daemon=True).start()

    def test_deadline(self):
        from . import farm_deadline
        cmd = self.deadline_command.text()
        self.test_dl_btn.setEnabled(False)
        self.status_label.setText('Testing Deadline CLI...')
        def worker():
            try:
                res = farm_deadline.test_connection(cmd, timeout=4.0)
                details = res['message']
                if res['ok'] and res['groups']:
                    details += f'\nGroups: {", ".join(res["groups"])}'
            except Exception as exc:
                details = f'Deadline test failed: {exc}'
            if isValid(self):
                self._test_done.emit('dl', details)
        threading.Thread(target=worker, daemon=True).start()

    def scene_farm_values(self):
        return {
            'backend': self.farm_cfg['backend'],
            'chunk_size': self.chunk_size.value(),
            'comp_chunk_size': self.comp_chunk_size.value(),
            'client_group': self.client_group.text().strip(),
            'comp_client_group': self.comp_client_group.text().strip(),
            'priority': self.priority.value(),
            'concurrent_tasks': self.concurrent_tasks.value(),
            'sync_wait_seconds': self.sync_wait_seconds.value(),
            'skip_comp_on_farm': self.skip_comp_on_farm.isChecked(),
            'snapshot_dir': self.snapshot_dir.text().strip(),
            'scheduler_node': self.scheduler_node.text().strip(),
        }

    def machine_values(self):
        return {
            'hqueue_server': self.hqueue_server.text().strip(),
            'hqueue_hqroot': self.hqueue_hqroot.text().strip(),
            'hqueue_hfs': self.hqueue_hfs.text().strip(),
            'shared_soulshot_root': self.shared_soulshot_root.text().strip(),
            'deadline_command': self.deadline_command.text().strip(),
        }

    def check_accept(self):
        try:
            values = self.scene_farm_values()
            validate_farm(values)
            farm.save_machine_config(self.machine_values())
            project = h.load(self.root)
            project.farm = values
            project.validate()
            with hou.undos.group('Update SoulShot Farm Settings'):
                h.save(self.root, project)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, 'Farm Settings', str(exc))
            return
        self.accept()
