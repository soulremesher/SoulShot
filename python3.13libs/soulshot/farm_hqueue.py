"""HQueue direct XML-RPC backend with $VAR-aware worker execution and GDrive sync safety."""
import base64
from datetime import datetime
import http.client
from pathlib import Path
import urllib.parse
import xmlrpc.client
from . import farm, houdini as h
from .graph import optional
from .model import shot_sort_key


class _TimeoutTransport(xmlrpc.client.Transport):
    def __init__(self, timeout=5.0, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.timeout = timeout

    def make_connection(self, host):
        if self._connection and host == self._connection[0]:
            return self._connection[1]
        chost, self._extra_headers, x509 = self.get_host_info(host)
        self._connection = host, http.client.HTTPConnection(chost, timeout=self.timeout)
        return self._connection[1]


class _TimeoutSafeTransport(xmlrpc.client.SafeTransport):
    def __init__(self, timeout=5.0, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.timeout = timeout

    def make_connection(self, host):
        if self._connection and host == self._connection[0]:
            return self._connection[1]
        chost, self._extra_headers, x509 = self.get_host_info(host)
        self._connection = host, http.client.HTTPSConnection(chost, timeout=self.timeout)
        return self._connection[1]


def normalize_server_url(url):
    text = (url or '').strip()
    if not text:
        return 'http://localhost:5000'
    if '://' not in text:
        text = 'http://' + text
    return text.rstrip('/')


def make_proxy(server_url, timeout=5.0):
    url = normalize_server_url(server_url)
    parsed = urllib.parse.urlparse(url)
    transport = _TimeoutSafeTransport(timeout=timeout) if parsed.scheme == 'https' else _TimeoutTransport(timeout=timeout)
    return xmlrpc.client.ServerProxy(url, transport=transport, allow_none=True)


def test_connection(server_url, timeout=4.0):
    url = normalize_server_url(server_url)
    try:
        proxy = make_proxy(url, timeout=timeout)
        clients = proxy.getClients() or []
        groups = []
        try:
            groups = proxy.getClientGroups() or []
        except Exception:
            groups = []
        client_names = [c.get('name', str(c)) if isinstance(c, dict) else str(c) for c in clients]
        group_names = [g.get('name', str(g)) if isinstance(g, dict) else str(g) for g in groups]
        return {
            'ok': True,
            'url': url,
            'clients': client_names,
            'groups': group_names,
            'message': f'Connected to HQueue at {url} ({len(client_names)} client(s), {len(group_names)} group(s)).',
        }
    except Exception as exc:
        return {
            'ok': False,
            'url': url,
            'clients': [],
            'groups': [],
            'message': f'Cannot reach HQueue at {url}: {exc}',
        }


def build_worker_script(portable_hip, rop_path, start, end, kind, sync_wait_seconds=60, source_pattern='', crypto_pattern=''):
    """Generate a self-contained worker script that expands $VARs locally on each PC."""
    lines = [
        'import os, sys, time, hou',
        'shared_root = os.environ.get("SOULSHOT_ROOT", "").strip()',
        'if shared_root:',
        '    expanded_root = hou.expandString(shared_root).replace("\\\\", "/").rstrip("/")',
        '    lib_dir = os.path.join(expanded_root, f"python{sys.version_info.major}.{sys.version_info.minor}libs")',
        '    if os.path.isdir(lib_dir) and lib_dir not in sys.path: sys.path.insert(0, lib_dir)',
        '    alt_lib = os.path.join(expanded_root, "python3.13libs")',
        '    if os.path.isdir(alt_lib) and alt_lib not in sys.path: sys.path.insert(0, alt_lib)',
        f'hip_expr = {portable_hip!r}',
        f'rop_path = {rop_path!r}',
        f'start_frame = {int(start)}',
        f'end_frame = {int(end)}',
        f'kind = {kind!r}',
        f'sync_wait = {max(0, int(sync_wait_seconds))}',
        f'source_pattern = {source_pattern!r}',
        f'crypto_pattern = {crypto_pattern!r}',
        'hip_path = hou.expandString(hip_expr)',
        'deadline = time.monotonic() + sync_wait',
        'while not (os.path.isfile(hip_path) and os.path.getsize(hip_path) > 0):',
        '    if time.monotonic() >= deadline:',
        '        raise RuntimeError(f"SoulShot worker could not find synced HIP: {hip_path} (from {hip_expr})")',
        '    time.sleep(1.0)',
        'hou.hipFile.load(hip_path, suppress_save_prompt=True, ignore_load_warnings=True)',
        'rop = hou.node(rop_path)',
        'if rop is None:',
        '    raise RuntimeError(f"SoulShot worker missing ROP node: {rop_path}")',
        'def _expand_at(expr, frame):',
        '    if hasattr(hou, "text") and hasattr(hou.text, "expandStringAtFrame"):',
        '        return hou.text.expandStringAtFrame(expr, frame)',
        '    return hou.expandStringAtFrame(expr, frame)',
        'def _parm_at(parm, frame):',
        '    if hasattr(parm, "evalAsStringAtFrame"):',
        '        return parm.evalAsStringAtFrame(frame)',
        '    return _expand_at(parm.unexpandedString(), frame)',
        'if kind == "render":',
        '    skip = rop.parm("skiprenderedframes")',
        '    if skip is not None:',
        '        skip.set(1)',
        '    for inp in rop.inputs():',
        '        if inp is not None:',
        '            for cur in (inp, *inp.inputAncestors()):',
        '                if cur.type().name().split("::")[0] in ("karmarendersettings", "karmarenderproperties"):',
        '                    pic = cur.parm("picture")',
        '                    if pic is not None:',
        '                        out_dir = os.path.dirname(_parm_at(pic, start_frame))',
        '                        if out_dir: os.makedirs(out_dir, exist_ok=True)',
        '                elif cur.type().name().split("::")[0] == "karmacryptomatte" and not cur.isBypassed():',
        '                    cpic = cur.parm("cryptopicture")',
        '                    if cpic is not None:',
        '                        c_dir = os.path.dirname(_parm_at(cpic, start_frame))',
        '                        if c_dir: os.makedirs(c_dir, exist_ok=True)',
        'elif kind == "comp":',
        '    for pname in ("picture", "filename", "outputfile", "copoutput"):',
        '        p = rop.parm(pname)',
        '        if p is not None:',
        '            out_dir = os.path.dirname(_parm_at(p, start_frame))',
        '            if out_dir: os.makedirs(out_dir, exist_ok=True)',
        '            break',
        '    wait_patterns = [p for p in (source_pattern, crypto_pattern) if p]',
        '    if wait_patterns:',
        '        comp_deadline = time.monotonic() + sync_wait',
        '        for f in range(start_frame, end_frame + 1):',
        '            for pat in wait_patterns:',
        '                src = _expand_at(pat, f)',
        '                while not (os.path.isfile(src) and os.path.getsize(src) > 0):',
        '                    if time.monotonic() >= comp_deadline:',
        '                        raise RuntimeError(f"SoulShot comp worker timed out waiting for synced frame: {src}")',
        '                    time.sleep(1.0)',
        'rop.render(frame_range=(start_frame, end_frame, 1), verbose=True)',
    ]
    return '\n'.join(lines)


def build_worker_command(portable_hip, rop_path, start, end, kind, sync_wait_seconds=60, source_pattern='', crypto_pattern='', hfs=''):
    script = build_worker_script(
        portable_hip, rop_path, start, end, kind,
        sync_wait_seconds=sync_wait_seconds,
        source_pattern=source_pattern,
        crypto_pattern=crypto_pattern,
    )
    encoded = base64.b64encode(script.encode('utf-8')).decode('ascii')
    hfs_clean = (hfs or '').strip().replace('\\', '/').rstrip('/')
    if hfs_clean:
        suffix = '.exe' if hfs_clean[1:3] == ':/' or hfs_clean.startswith('//') else ''
        exe = f'"{hfs_clean}/bin/hython{suffix}"'
    else:
        exe = 'hython'
    return f'{exe} -c "import base64; exec(base64.b64decode(\'{encoded}\').decode(\'utf-8\'))"'


def _client_conditions(group_name):
    group = (group_name or '').strip()
    if not group:
        return []
    return [{'type': 'clientGroup', 'name': group}]


def _job_environment(machine_cfg):
    shared = (machine_cfg.get('shared_soulshot_root') or '').strip().replace('\\', '/').rstrip('/')
    if not shared:
        return {}
    return {
        'SOULSHOT_ROOT': shared,
    }


def build_shot_specs(root, project, shot_ids, portable_snapshot, farm_cfg, machine_cfg, batch_name, mode='both'):
    """Build per-shot HQueue Render and dependent Comp job specs."""
    from . import render_pipeline as rp
    from .pipeline import prior_bypass
    selected = set(shot_ids) if shot_ids is not None else {s.id for s in project.shots}
    shots = sorted((s for s in project.shots if s.id in selected), key=shot_sort_key)
    env = _job_environment(machine_cfg)
    hfs = machine_cfg.get('hqueue_hfs', '')
    sync_wait = farm_cfg['sync_wait_seconds']
    priority = farm_cfg['priority']
    specs = []

    for shot in shots:
        start, end = shot.render_range
        render_spec = None
        comp_spec = None
        source_pattern = ''
        crypto_pattern = ''

        if shot.render_enabled and mode in ('both', 'render'):
            rop = h.tagged(root, 'render:' + shot.id)
            native = optional(root, 'render_native:' + shot.id)
            pic_parm = native.parm('picture') if native is not None else None
            source_pattern = (rp.raw(pic_parm) if pic_parm is not None else '') or project.output(shot)
            chunks = farm.chunk_ranges(start, end, farm_cfg['chunk_size'])
            children = []
            conds = _client_conditions(farm_cfg['client_group'])
            for c_start, c_end in chunks:
                label = f'{c_start}' if c_start == c_end else f'{c_start}-{c_end}'
                child = {
                    'name': f'{shot.name} Render ({label})',
                    'command': build_worker_command(
                        portable_snapshot, rop.path(), c_start, c_end, 'render',
                        sync_wait_seconds=sync_wait, hfs=hfs,
                    ),
                    'priority': priority,
                    'minHosts': 1,
                    'maxHosts': 1,
                    'triesLeft': 2,
                }
                if conds:
                    child['conditions'] = conds
                if env:
                    child['environment'] = dict(env)
                children.append(child)
            render_spec = {
                'name': f'{batch_name} | {shot.name}_RENDER_v{shot.render_version:03d}',
                'priority': priority,
                'children': children,
                'tags': ['soulshot', batch_name, shot.key],
            }

        if shot.comp_enabled and mode in ('both', 'comp') and not farm_cfg['skip_comp_on_farm']:
            comp_rop = h.tagged(root, 'comp_output:' + shot.id)
            if not source_pattern:
                native = optional(root, 'render_native:' + shot.id)
                pic_parm = native.parm('picture') if native is not None else None
                source_pattern = (rp.raw(pic_parm) if pic_parm is not None else '') or project.output(shot)
            crypto = optional(root, 'crypto:' + shot.id)
            if crypto is not None and not prior_bypass(crypto):
                p_parm = crypto.parm('doprimcrypto'); m_parm = crypto.parm('domtlcrypto')
                if ((p_parm is not None and p_parm.evalAsInt()) or (m_parm is not None and m_parm.evalAsInt())):
                    cpic = crypto.parm('cryptopicture')
                    raw_c = rp.raw(cpic) if cpic is not None else ''
                    if raw_c == rp.CRYPTO_EXPRESSION:
                        try: crypto_pattern = rp.crypto_picture(source_pattern)
                        except ValueError: crypto_pattern = ''
                    elif raw_c:
                        crypto_pattern = raw_c
            comp_group = farm_cfg['comp_client_group'] or farm_cfg['client_group']
            conds = _client_conditions(comp_group)
            chunks = farm.chunk_ranges(start, end, farm_cfg['comp_chunk_size'])
            children = []
            for c_start, c_end in chunks:
                label = f'{c_start}' if c_start == c_end else f'{c_start}-{c_end}'
                child = {
                    'name': f'{shot.name} Comp ({label})',
                    'command': build_worker_command(
                        portable_snapshot, comp_rop.path(), c_start, c_end, 'comp',
                        sync_wait_seconds=sync_wait, source_pattern=source_pattern,
                        crypto_pattern=crypto_pattern, hfs=hfs,
                    ),
                    'priority': priority,
                    'minHosts': 1,
                    'maxHosts': 1,
                    'triesLeft': 2,
                }
                if conds:
                    child['conditions'] = conds
                if env:
                    child['environment'] = dict(env)
                children.append(child)
            comp_spec = {
                'name': f'{batch_name} | {shot.name}_COMP_v{shot.comp_version:03d}',
                'priority': priority,
                'children': children,
                'tags': ['soulshot', batch_name, shot.key],
            }

        if render_spec is not None or comp_spec is not None:
            specs.append((shot, render_spec, comp_spec))
    return specs


def _extract_job_id(response):
    if isinstance(response, int):
        return response
    if isinstance(response, (list, tuple)) and response:
        return int(response[0])
    if isinstance(response, dict) and 'id' in response:
        return int(response['id'])
    raise RuntimeError(f'Unexpected HQueue newjob response: {response!r}')


class HQueueBackend(farm.RenderBackend):
    name = 'hqueue'
    label = 'HQueue (Direct Farm)'

    def preflight(self, root, project, shot_ids, mode, farm_cfg, machine_cfg):
        issues = farm.preflight_common(
            root, project, shot_ids, mode, farm_cfg, machine_cfg,
            snapshot_candidate=farm_cfg.get('snapshot_dir') or '$HIP',
        )
        server = (machine_cfg.get('hqueue_server') or '').strip()
        if not server:
            issues.append(farm.PreflightIssue('error', 'HQueue Server URL is not configured in Farm Settings.'))
            return issues
        conn = test_connection(server, timeout=3.0)
        if not conn['ok']:
            issues.append(farm.PreflightIssue('error', conn['message']))
        elif not conn['clients']:
            issues.append(farm.PreflightIssue('warning', f'HQueue server at {conn["url"]} currently has 0 connected clients.'))
        return issues

    def submit(self, root, project, shot_ids, mode, snapshot, portable_snapshot, farm_cfg, machine_cfg):
        server = normalize_server_url(machine_cfg.get('hqueue_server'))
        proxy = make_proxy(server, timeout=10.0)
        batch_name = f'{project.name}_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
        specs = build_shot_specs(root, project, shot_ids, portable_snapshot, farm_cfg, machine_cfg, batch_name, mode=mode)
        if not specs:
            raise ValueError('No enabled shots to submit to HQueue.')
        jobs = []
        submitted_ids = []
        try:
            for shot, render_spec, comp_spec in specs:
                entry = {'shot': shot.name, 'shot_id': shot.id}
                render_id = None
                if render_spec is not None:
                    render_id = _extract_job_id(proxy.newjob(render_spec))
                    entry['render_job_id'] = render_id
                    submitted_ids.append(render_id)
                if comp_spec is not None:
                    if render_id is not None:
                        comp_spec['dependencies'] = [render_id]
                    comp_id = _extract_job_id(proxy.newjob(comp_spec))
                    entry['comp_job_id'] = comp_id
                    submitted_ids.append(comp_id)
                jobs.append(entry)
        except Exception:
            if submitted_ids:
                try:
                    proxy.cancelJobs(submitted_ids)
                except Exception:
                    for jid in submitted_ids:
                        try: proxy.cancelJob(jid)
                        except Exception: pass
            raise
        job_ids = [jid for j in jobs for jid in (j.get('render_job_id'), j.get('comp_job_id')) if jid is not None]
        msg = f'HQueue submitted {len(job_ids)} job(s) to {server} (IDs: {", ".join(map(str, job_ids))}).'
        return farm.SubmissionResult(
            backend=self.name,
            batch_name=batch_name,
            jobs=jobs,
            snapshot=str(snapshot),
            portable_snapshot=portable_snapshot,
            message=msg,
        )

    def status(self, receipt, machine_cfg):
        job_ids = [jid for j in receipt.jobs for jid in (j.get('render_job_id'), j.get('comp_job_id')) if jid is not None]
        if not job_ids:
            return 'HQueue: no jobs recorded.', False
        try:
            proxy = make_proxy(machine_cfg.get('hqueue_server'), timeout=4.0)
            infos = proxy.getJobs(job_ids)
        except Exception as exc:
            return f'HQueue status unavailable (retrying): {exc}', True
        counts = {'running': 0, 'waiting': 0, 'succeeded': 0, 'failed': 0, 'cancelled': 0}
        for info in infos or ():
            state = str(info.get('status', '')).lower() if isinstance(info, dict) else ''
            if state in ('running', 'runnable', 'assigned', 'pausing'):
                counts['running' if state == 'running' else 'waiting'] += 1
            elif state in ('queued', 'waiting', 'paused'):
                counts['waiting'] += 1
            elif state in ('succeeded', 'completed', 'done'):
                counts['succeeded'] += 1
            elif state in ('failed', 'abandoned'):
                counts['failed'] += 1
            elif state in ('cancelled', 'canceled'):
                counts['cancelled'] += 1
            else:
                counts['waiting'] += 1
        active = counts['running'] > 0 or counts['waiting'] > 0
        overall = 'running' if active else ('failed' if counts['failed'] else 'cancelled' if counts['cancelled'] else 'finished')
        text = (
            f"HQueue {overall}: {counts['running']} running, {counts['waiting']} waiting, "
            f"{counts['succeeded']} finished"
        )
        if counts['failed']:
            text += f", {counts['failed']} failed"
        if counts['cancelled']:
            text += f", {counts['cancelled']} cancelled"
        return text, active

    def cancel(self, receipt, machine_cfg):
        job_ids = [jid for j in receipt.jobs for jid in (j.get('render_job_id'), j.get('comp_job_id')) if jid is not None]
        if not job_ids:
            return
        proxy = make_proxy(machine_cfg.get('hqueue_server'), timeout=5.0)
        try:
            proxy.cancelJobs(job_ids)
        except xmlrpc.client.Fault:
            for jid in job_ids:
                proxy.cancelJob(jid)
