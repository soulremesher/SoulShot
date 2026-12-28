"""AWS Thinkbox Deadline submission backend via deadlinecommand CLI."""
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from . import farm, houdini as h
from .model import shot_sort_key

_JOB_ID_RE = re.compile(r'JobID=([A-Za-z0-9_-]+)')


def find_deadline_command(configured=''):
    candidates = []
    if configured:
        candidates.append(configured.strip())
    dpath = os.environ.get('DEADLINE_PATH', '').strip()
    if dpath:
        candidates.append(str(Path(dpath) / ('deadlinecommand.exe' if os.name == 'nt' else 'deadlinecommand')))
    if os.name == 'nt':
        candidates.append(r'C:\Program Files\Thinkbox\Deadline10\bin\deadlinecommand.exe')
    else:
        candidates.append('/opt/Thinkbox/Deadline10/bin/deadlinecommand')
    which_cmd = shutil.which('deadlinecommand')
    if which_cmd:
        candidates.append(which_cmd)
    for cand in candidates:
        if cand and Path(cand).is_file():
            return cand
    return configured.strip()


def _run_deadline(cmd_path, args, timeout=10.0):
    return subprocess.run(
        [cmd_path, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )


def test_connection(cmd_path='', timeout=5.0):
    exe = find_deadline_command(cmd_path)
    if not exe or not Path(exe).is_file():
        return {
            'ok': False,
            'command': exe,
            'pools': [],
            'groups': [],
            'message': 'deadlinecommand executable not found. Set its path in Farm Settings.',
        }
    try:
        repo = _run_deadline(exe, ['-GetRepositoryRoot'], timeout=timeout)
        if repo.returncode != 0:
            err = (repo.stderr or repo.stdout).strip() or f'exit {repo.returncode}'
            return {'ok': False, 'command': exe, 'pools': [], 'groups': [], 'message': f'Deadline error: {err}'}
        pools_res = _run_deadline(exe, ['-Pools'], timeout=timeout)
        groups_res = _run_deadline(exe, ['-Groups'], timeout=timeout)
        pools = [line.strip() for line in pools_res.stdout.splitlines() if line.strip()] if pools_res.returncode == 0 else []
        groups = [line.strip() for line in groups_res.stdout.splitlines() if line.strip()] if groups_res.returncode == 0 else []
        return {
            'ok': True,
            'command': exe,
            'pools': pools,
            'groups': groups,
            'message': f'Connected to Deadline repository: {repo.stdout.strip()}',
        }
    except Exception as exc:
        return {'ok': False, 'command': exe, 'pools': [], 'groups': [], 'message': f'Deadline check failed: {exc}'}


def _write_kv_file(path, pairs):
    lines = [f'{k}={v}' for k, v in pairs if v is not None and v != '']
    Path(path).write_text('\n'.join(lines) + '\n', encoding='utf-8')


def build_job_files(shot, kind, rop_path, portable_snapshot, batch_name, farm_cfg, machine_cfg, dependency_id=''):
    start, end = shot.render_range
    version = shot.render_version if kind == 'render' else shot.comp_version
    chunk_size = farm_cfg['chunk_size'] if kind == 'render' else farm_cfg['comp_chunk_size']
    group = (farm_cfg['comp_client_group'] or farm_cfg['client_group']) if kind == 'comp' else farm_cfg['client_group']
    info_pairs = [
        ('Plugin', 'Houdini'),
        ('Name', f'{shot.name}_{kind.upper()}_v{version:03d}'),
        ('BatchName', batch_name),
        ('Frames', f'{start}-{end}'),
        ('ChunkSize', str(max(1, int(chunk_size)))),
        ('ConcurrentTasks', str(max(1, int(farm_cfg['concurrent_tasks'])))),
        ('Priority', str(farm_cfg['priority'])),
        ('Group', group or 'none'),
        ('JobDependencies', dependency_id or ''),
    ]
    shared = (machine_cfg.get('shared_soulshot_root') or '').strip().replace('\\', '/').rstrip('/')
    if shared:
        info_pairs.append(('EnvironmentKeyValue0', f'SOULSHOT_ROOT={shared}'))
        info_pairs.append(('EnvironmentKeyValue1', f'PYTHONPATH={shared}/python3.13libs'))
    try:
        import hou
        ver = hou.applicationVersion()
        hou_ver = f'{ver[0]}.{ver[1]}' if ver and len(ver) >= 2 else '22.0'
    except Exception:
        hou_ver = '22.0'
    plugin_pairs = [
        ('SceneFile', portable_snapshot),
        ('OutputDriver', rop_path),
        ('Version', hou_ver),
        ('IgnoreInputs', 'True'),
    ]
    return info_pairs, plugin_pairs


class DeadlineBackend(farm.RenderBackend):
    name = 'deadline'
    label = 'Deadline (Farm)'

    def preflight(self, root, project, shot_ids, mode, farm_cfg, machine_cfg):
        issues = farm.preflight_common(
            root, project, shot_ids, mode, farm_cfg, machine_cfg,
            snapshot_candidate=farm_cfg.get('snapshot_dir') or '$HIP',
        )
        exe = find_deadline_command(machine_cfg.get('deadline_command', ''))
        if not exe or not Path(exe).is_file():
            issues.append(farm.PreflightIssue('error', 'deadlinecommand was not found. Configure its path in Farm Settings.'))
        return issues

    def submit(self, root, project, shot_ids, mode, snapshot, portable_snapshot, farm_cfg, machine_cfg):
        exe = find_deadline_command(machine_cfg.get('deadline_command', ''))
        if not exe or not Path(exe).is_file():
            raise ValueError('deadlinecommand executable not found.')
        selected = set(shot_ids) if shot_ids is not None else {s.id for s in project.shots}
        shots = sorted((s for s in project.shots if s.id in selected), key=shot_sort_key)
        batch_name = f'{project.name}_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
        jobs = []

        with tempfile.TemporaryDirectory(prefix='soulshot_deadline_') as tmpdir:
            tmp = Path(tmpdir)
            submitted_ids = []
            try:
                for shot in shots:
                    entry = {'shot': shot.name, 'shot_id': shot.id}
                    render_id = ''
                    if shot.render_enabled and mode in ('both', 'render'):
                        rop = h.tagged(root, 'render:' + shot.id)
                        info_pairs, plugin_pairs = build_job_files(
                            shot, 'render', rop.path(), portable_snapshot, batch_name, farm_cfg, machine_cfg,
                        )
                        info_path = tmp / f'{shot.key}_render.info'
                        job_path = tmp / f'{shot.key}_render.job'
                        _write_kv_file(info_path, info_pairs)
                        _write_kv_file(job_path, plugin_pairs)
                        res = _run_deadline(exe, [str(info_path), str(job_path)], timeout=15.0)
                        if res.returncode != 0:
                            raise RuntimeError((res.stderr or res.stdout).strip() or 'Deadline submission failed.')
                        m = _JOB_ID_RE.search(res.stdout)
                        if not m:
                            raise RuntimeError(f'Deadline did not return a JobID for {shot.name} render.')
                        render_id = m.group(1)
                        entry['render_job_id'] = render_id
                        submitted_ids.append(render_id)

                    if shot.comp_enabled and mode in ('both', 'comp') and not farm_cfg['skip_comp_on_farm']:
                        comp_rop = h.tagged(root, 'comp_output:' + shot.id)
                        info_pairs, plugin_pairs = build_job_files(
                            shot, 'comp', comp_rop.path(), portable_snapshot, batch_name, farm_cfg, machine_cfg,
                            dependency_id=render_id,
                        )
                        info_path = tmp / f'{shot.key}_comp.info'
                        job_path = tmp / f'{shot.key}_comp.job'
                        _write_kv_file(info_path, info_pairs)
                        _write_kv_file(job_path, plugin_pairs)
                        res = _run_deadline(exe, [str(info_path), str(job_path)], timeout=15.0)
                        if res.returncode != 0:
                            raise RuntimeError((res.stderr or res.stdout).strip() or 'Deadline comp submission failed.')
                        m = _JOB_ID_RE.search(res.stdout)
                        if m:
                            entry['comp_job_id'] = m.group(1)
                            submitted_ids.append(m.group(1))

                    if len(entry) > 2:
                        jobs.append(entry)
            except Exception:
                if submitted_ids:
                    try:
                        _run_deadline(exe, ['-SuspendJob', ','.join(submitted_ids)], timeout=8.0)
                    except Exception:
                        pass
                raise

        if not jobs:
            raise ValueError('No enabled shots to submit to Deadline.')
        job_ids = [jid for j in jobs for jid in (j.get('render_job_id'), j.get('comp_job_id')) if jid]
        return farm.SubmissionResult(
            backend=self.name,
            batch_name=batch_name,
            jobs=jobs,
            snapshot=str(snapshot),
            portable_snapshot=portable_snapshot,
            message=f'Deadline submitted {len(job_ids)} job(s): {", ".join(job_ids)}',
        )

    def status(self, receipt, machine_cfg):
        job_ids = [jid for j in receipt.jobs for jid in (j.get('render_job_id'), j.get('comp_job_id')) if jid]
        if not job_ids:
            return 'Deadline: no jobs recorded.', False
        exe = find_deadline_command(machine_cfg.get('deadline_command', ''))
        if not exe:
            return 'Deadline CLI not configured.', False
        try:
            res = _run_deadline(exe, ['-GetJobDetails', ','.join(job_ids)], timeout=5.0)
            if res.returncode != 0:
                return f'Deadline status error (retrying): {(res.stderr or res.stdout).strip()}', True
            states = [line.strip().split(':', 1)[1].strip().lower() for line in res.stdout.splitlines() if line.strip().lower().startswith('status:')]
            running = sum(1 for s in states if s in ('active', 'rendering'))
            waiting = sum(1 for s in states if s in ('queued', 'pending'))
            suspended = sum(1 for s in states if s in ('suspended',))
            done = sum(1 for s in states if s in ('completed',))
            failed = sum(1 for s in states if s in ('failed',))
            active = (running + waiting) > 0
            overall = 'running' if active else ('failed' if failed else 'suspended' if suspended else 'finished')
            text = f'Deadline {overall}: {running} active, {waiting} queued, {done} completed'
            if suspended:
                text += f', {suspended} suspended'
            if failed:
                text += f', {failed} failed'
            return text, active
        except Exception as exc:
            return f'Deadline status unavailable (retrying): {exc}', True

    def cancel(self, receipt, machine_cfg):
        job_ids = [jid for j in receipt.jobs for jid in (j.get('render_job_id'), j.get('comp_job_id')) if jid]
        if not job_ids:
            return
        exe = find_deadline_command(machine_cfg.get('deadline_command', ''))
        if not exe:
            raise RuntimeError('deadlinecommand executable not found; cannot cancel Deadline job.')
        res = _run_deadline(exe, ['-SuspendJob', ','.join(job_ids)], timeout=8.0)
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout).strip() or f'Deadline cancel failed (exit {res.returncode}).')
