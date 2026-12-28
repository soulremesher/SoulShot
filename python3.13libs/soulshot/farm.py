"""Farm backend abstraction, machine-local config, $VAR portability, and preflight checks."""
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import hou
from . import config, paths
from .settings import resolve_farm_settings, resolve_shot_settings

RECEIPT_KEY = 'soulshot.last_farm_job'

MACHINE_DEFAULTS = dict(
    hqueue_server='http://localhost:5000',
    hqueue_hqroot='',
    hqueue_hfs='',
    shared_soulshot_root='',
    deadline_command='',
)


@dataclass
class PreflightIssue:
    level: str  # 'error' | 'warning'
    message: str


@dataclass
class SubmissionResult:
    backend: str
    batch_name: str
    jobs: list = field(default_factory=list)
    snapshot: str = ''
    portable_snapshot: str = ''
    message: str = ''
    queue: object = None

    def to_receipt(self):
        return {
            'backend': self.backend,
            'batch_name': self.batch_name,
            'jobs': self.jobs,
            'snapshot': self.snapshot,
            'portable_snapshot': self.portable_snapshot,
            'message': self.message,
        }

    @classmethod
    def from_receipt(cls, data):
        return cls(
            backend=data.get('backend', ''),
            batch_name=data.get('batch_name', ''),
            jobs=list(data.get('jobs') or []),
            snapshot=data.get('snapshot', ''),
            portable_snapshot=data.get('portable_snapshot', ''),
            message=data.get('message', ''),
        )


class RenderBackend:
    name = 'local'
    label = 'Local (Serial PDG)'

    def preflight(self, root, project, shot_ids, mode, farm_cfg, machine_cfg):
        return []

    def submit(self, root, project, shot_ids, mode, snapshot, portable_snapshot, farm_cfg, machine_cfg):
        raise NotImplementedError

    def status(self, receipt, machine_cfg):
        return 'No active farm job.', False

    def cancel(self, receipt, machine_cfg):
        raise NotImplementedError('This backend does not support remote cancellation.')


def machine_config_path():
    pref_dir = ''
    try:
        expand = getattr(hou, 'expandString', None)
        if expand is not None:
            pref_dir = expand('$HOUDINI_USER_PREF_DIR').strip()
    except Exception:
        pref_dir = ''
    if not pref_dir or pref_dir == '$HOUDINI_USER_PREF_DIR':
        pref_dir = os.environ.get('HOUDINI_USER_PREF_DIR', '').strip()
    if pref_dir and pref_dir != '$HOUDINI_USER_PREF_DIR':
        return Path(pref_dir) / 'soulshot_farm.json'
    return Path.home() / '.soulshot_farm.json'


_SESSION_LOCAL_VARS = frozenset({'HIP', 'HIPFILE', 'TEMP', 'TMP', 'TMPDIR', 'HOME', 'USERPROFILE', 'HFS', 'HH', 'HOUDINI_TEMP_DIR'})


def load_machine_config():
    result = dict(MACHINE_DEFAULTS)
    path = machine_config_path()
    if not path.is_file():
        return result
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            for key in MACHINE_DEFAULTS:
                if key in data and isinstance(data[key], str):
                    result[key] = data[key].strip()
    except Exception as exc:
        print(f'SoulShot warning: ignoring unreadable farm config {path}: {exc}')
    return result


def save_machine_config(values):
    cleaned = dict(MACHINE_DEFAULTS)
    for key in MACHINE_DEFAULTS:
        val = values.get(key, '')
        if not isinstance(val, str):
            raise ValueError(f'{key} must be a string.')
        cleaned[key] = val.strip()
    path = machine_config_path()
    config.write(path, cleaned)
    return path


def portable_path(path_value):
    text = str(path_value).replace('\\', '/')
    if not text:
        return ''
    if text.startswith('$'):
        return text
    try:
        roots = paths.variable_roots(exclude=_SESSION_LOCAL_VARS)
        return paths.automatic_alias(text, roots=roots)
    except Exception:
        return text


def is_portable_or_shared(path_str):
    text = (path_str or '').strip().replace('\\', '/')
    if not text:
        return False
    if text.startswith('//'):
        return True
    if text.startswith('$'):
        var = text[1:].split('/', 1)[0].strip('{}').upper()
        return bool(var) and var not in _SESSION_LOCAL_VARS
    return False


def preflight_common(root, project, shot_ids, mode, farm_cfg, machine_cfg, snapshot_candidate=''):
    issues = []
    resolved_snap = snapshot_candidate
    if not resolved_snap:
        snap_dir = (farm_cfg.get('snapshot_dir') or '').strip()
        if snap_dir:
            resolved_snap = snap_dir
        else:
            hip_path = getattr(getattr(hou, 'hipFile', None), 'path', lambda: '')() or ''
            resolved_snap = portable_path(hip_path) if hip_path else ''
    elif resolved_snap == '$HIP':
        hip_path = getattr(getattr(hou, 'hipFile', None), 'path', lambda: '')() or ''
        if hip_path:
            resolved_snap = portable_path(hip_path)
    if resolved_snap and not is_portable_or_shared(resolved_snap):
        issues.append(PreflightIssue(
            'warning',
            f'Job snapshot "{resolved_snap}" is not under a shared $VAR alias or UNC path. '
            'Remote PCs may not find it unless they share the exact same drive letter.'
        ))
    out_root = resolve_shot_settings(project)['output_root']
    if not is_portable_or_shared(out_root):
        issues.append(PreflightIssue(
            'warning',
            f'Output folder "{out_root}" is not a shared $VAR alias or UNC path. '
            'Use a shared variable (e.g. $GDRIVE/renders) so every PC writes to its own mapped location.'
        ))
    selected = set(shot_ids) if shot_ids is not None else {s.id for s in project.shots}
    char_by_id = {c.id: c for c in project.characters}
    warned_chars = set()
    warned_rigs = set()
    xpu_warned = False
    snap_dir_cfg = (farm_cfg.get('snapshot_dir') or '').strip()
    hip_relative_seen = '$HIP' in out_root.upper()
    for shot in project.shots:
        if shot.id not in selected:
            continue
        shot_out = resolve_shot_settings(project, shot)['output_root']
        if shot_out != out_root and not is_portable_or_shared(shot_out):
            issues.append(PreflightIssue(
                'warning',
                f'{shot.name}: output folder "{shot_out}" is not a shared $VAR alias or UNC path.'
            ))
        if '$HIP' in shot_out.upper():
            hip_relative_seen = True
        for cid in shot.characters:
            char = char_by_id.get(cid)
            if char and cid not in warned_chars and not is_portable_or_shared(char.path):
                warned_chars.add(cid)
                issues.append(PreflightIssue(
                    'warning',
                    f'Character "{char.name}" USD path "{char.path}" is not a shared $VAR alias or UNC path.'
                ))
            if char and char.rig_path and cid not in warned_rigs and not is_portable_or_shared(char.rig_path):
                warned_rigs.add(cid)
                issues.append(PreflightIssue(
                    'warning',
                    f'Character "{char.name}" rig path "{char.rig_path}" is not a shared $VAR alias or UNC path.'
                ))
        if not xpu_warned and resolve_shot_settings(project, shot)['karma']['engine'] == 'xpu' and farm_cfg['concurrent_tasks'] > 1:
            xpu_warned = True
            issues.append(PreflightIssue(
                'warning',
                f'{shot.name}: Karma XPU with concurrent_tasks={farm_cfg["concurrent_tasks"]} may cause GPU VRAM OOM. '
                'Recommended: Concurrent Tasks = 1.'
            ))
    if snap_dir_cfg and hip_relative_seen:
        issues.append(PreflightIssue(
            'warning',
            'Snapshot folder is set separately from $HIP while $HIP-relative outputs are used. '
            'Workers will resolve $HIP to the snapshot folder instead of the scene folder.'
        ))
    return issues


def save_receipt(root, result):
    if root is None or not hasattr(root, 'setUserData'):
        return
    root.setUserData(RECEIPT_KEY, json.dumps(result.to_receipt(), ensure_ascii=False))


def load_receipt(root):
    if root is None or not hasattr(root, 'userData'):
        return None
    raw = root.userData(RECEIPT_KEY)
    if not raw:
        return None
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and data.get('backend'):
            return SubmissionResult.from_receipt(data)
    except Exception:
        pass
    return None


def clear_receipt(root):
    if root is not None and hasattr(root, 'destroyUserData'):
        try:
            root.destroyUserData(RECEIPT_KEY)
        except Exception:
            pass


def chunk_ranges(start, end, chunk_size):
    size = max(1, int(chunk_size))
    ranges = []
    cur = int(start)
    last = int(end)
    while cur <= last:
        chunk_end = min(last, cur + size - 1)
        ranges.append((cur, chunk_end))
        cur = chunk_end + 1
    return ranges


class _LocalBackend(RenderBackend):
    name = 'local'
    label = 'Local (Serial PDG)'


_BACKENDS = {}


def get_backend(name):
    if not _BACKENDS:
        from . import farm_hqueue, farm_pdg, farm_deadline
        _BACKENDS['local'] = _LocalBackend()
        _BACKENDS['hqueue'] = farm_hqueue.HQueueBackend()
        _BACKENDS['pdg_farm'] = farm_pdg.PDGFarmBackend()
        _BACKENDS['deadline'] = farm_deadline.DeadlineBackend()
    if name not in _BACKENDS:
        raise ValueError(f'Unknown farm backend: {name}')
    return _BACKENDS[name]


def backend_choices():
    return (
        ('local', 'Local (Serial PDG)'),
        ('hqueue', 'HQueue (Direct Farm)'),
        ('pdg_farm', 'PDG Farm (HQueue TOP)'),
        ('deadline', 'Deadline (Farm)'),
    )


def format_summary(project):
    cfg = resolve_farm_settings(project)
    backend = cfg['backend']
    if backend == 'local':
        return 'Local serial PDG queue'
    parts = [dict(backend_choices()).get(backend, backend), f'Chunk {cfg["chunk_size"]}f']
    if cfg['client_group']:
        parts.append(f'Group: {cfg["client_group"]}')
    if cfg['skip_comp_on_farm']:
        parts.append('Render-only')
    elif cfg['comp_client_group']:
        parts.append(f'Comp: {cfg["comp_client_group"]}')
    return ' \u2022 '.join(parts)
