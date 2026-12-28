"""Parallel, frame-chunked PDG TOP graph backend for HQueue / Deadline TOP schedulers."""
from . import batch, farm, houdini as h
from .model import shot_sort_key


def _ensure_farm_scheduler(tops, farm_cfg, machine_cfg):
    custom_name = (farm_cfg.get('scheduler_node') or '').strip()
    if custom_name:
        node = tops.node(custom_name)
        if node is None:
            raise ValueError(f'PDG scheduler node "{custom_name}" was not found in {tops.path()}.')
        return node
    existing = next((n for n in tops.children() if n.userData(h.ROLE) == 'farm_scheduler:hqueue'), None)
    if existing is None:
        existing = h.node_of(tops, ('hqueuescheduler',), 'HQUEUE')
        h.tag(existing, h._read(h.project_root(tops)), 'farm_scheduler:hqueue')
    server = (machine_cfg.get('hqueue_server') or '').strip()
    if server:
        for pname in ('hq_server', 'server', 'hqueueserver'):
            p = existing.parm(pname)
            if p is not None:
                p.set(server)
                break
    hqroot = (machine_cfg.get('hqueue_hqroot') or '').strip()
    if hqroot:
        for pname in ('hq_shared_dir', 'shared_dir', 'hqroot'):
            p = existing.parm(pname)
            if p is not None:
                p.set(hqroot)
                break
    return existing


def _create_chunked_task(root, shot, kind, tops, portable_snapshot, chunk_size, scheduler):
    project = h._read(root)
    role = 'render' if kind == 'render' else 'comp_output'
    target = h.tagged(root, role + ':' + shot.id)
    task = h.node_of(tops, ('ropfetch',), f'{h.slug(shot.name)}_{kind.upper()}_FARM')
    h.tag(task, project, f'batch_{kind}:{shot.id}')
    task.setUserData('soulshot.canonical', shot.id)
    task.setComment(f'{shot.name} | Farm Chunked ({chunk_size}f/task)')
    h.parameter(task, ('roppath',)).set(target.path())
    h.set_menu(h.parameter(task, ('framegeneration',)), ('Specific Range', 'Frame Range', 'ROP Node Configuration'))
    range_parm = task.parmTuple('range')
    if range_parm is not None:
        start, end = shot.render_range
        range_parm.set((start, end, 1))
    h.parameter(task, ('singletask',)).set(0)
    batch_parm = task.parm('framesperbatch')
    if batch_parm is not None:
        batch_parm.set(max(1, int(chunk_size)))
    h.parameter(task, ('pdg_cooktype',)).set(2)
    h.set_menu(h.parameter(task, ('pdg_cachemode',)), ('Write Files',))
    h.parameter(task, ('useexternalhip',)).set(1)
    h.parameter(task, ('externalhip',)).set(str(portable_snapshot).replace('\\', '/'))
    sched_parm = task.parm('topscheduler')
    if sched_parm is not None and scheduler is not None:
        sched_parm.set(scheduler.path())
    if kind == 'comp':
        output = h.parameter(target, ('picture', 'filename', 'outputfile', 'copoutput'), ('Output Picture', 'Output File', 'File Name'))
        h.parameter(task, ('usecustomoutput',)).set(1)
        h.parameter(task, ('customoutput',)).set(output.name())
    return task


@h.construction
def build_parallel_queue(root, project, shot_ids, portable_snapshot, farm_cfg, machine_cfg, mode='both'):
    tops = h.tagged(root, 'topnet')
    batch.assert_idle(tops)
    selected = set(shot_ids) if shot_ids is not None else {s.id for s in project.shots}
    shots = sorted((s for s in project.shots if s.id in selected), key=shot_sort_key)
    enabled_shots = []
    for shot in shots:
        kinds = batch.enabled_kinds(shot, mode)
        if farm_cfg.get('skip_comp_on_farm'):
            kinds = [k for k in kinds if k != 'comp']
        if kinds:
            enabled_shots.append((shot, kinds))
    if not enabled_shots:
        raise ValueError('No enabled shots selected for PDG Farm submission.')

    before = set(tops.children())
    history = batch.history_nodes(tops)
    old = {
        n for n in before
        if n not in history and n.userData(h.OWNER) == project.id and
        (n.userData(h.ROLE) or '').startswith(('batch_', 'queue:', 'all_shots'))
    }
    for node in before - old:
        if any(source in old for source in node.inputs()):
            raise ValueError(node.path() + ': disconnect this custom node from the generated queue before rebuilding.')

    tails = []
    with h.hou.undos.group('Build SoulShot PDG Farm Queue'):
        try:
            scheduler = _ensure_farm_scheduler(tops, farm_cfg, machine_cfg)
            final = h.tag(h.node_of(tops, ('merge',), 'SS_PENDING_FARM'), project, 'pending_all')
            for col, (shot, kinds) in enumerate(enabled_shots):
                x = 4 + col * 5
                row = 0
                tail = None
                if 'render' in kinds:
                    rtask = _create_chunked_task(
                        root, shot, 'render', tops, portable_snapshot,
                        farm_cfg['chunk_size'], scheduler,
                    )
                    rtask.setPosition(h.hou.Vector2((x, -row * 3)))
                    row += 1
                    tail = rtask
                if 'render' in kinds and 'comp' in kinds:
                    barrier = h.node_of(tops, ('waitforall', 'wait', 'pythonprocessor'), f'{h.slug(shot.name)}_RENDER_WAIT')
                    h.tag(barrier, project, f'batch_continue:{shot.id}')
                    barrier.setUserData('soulshot.canonical', shot.id)
                    barrier.setInput(0, tail)
                    barrier.setPosition(h.hou.Vector2((x, -row * 3)))
                    row += 1
                    tail = barrier
                if 'comp' in kinds:
                    ctask = _create_chunked_task(
                        root, shot, 'comp', tops, portable_snapshot,
                        farm_cfg['comp_chunk_size'], scheduler,
                    )
                    if tail is not None:
                        ctask.setInput(0, tail)
                    ctask.setPosition(h.hou.Vector2((x, -row * 3)))
                    row += 1
                    tail = ctask
                if tail is not None:
                    tails.append(tail)
            for idx, tail in enumerate(tails):
                final.setInput(idx, tail)
            final.setPosition(h.hou.Vector2((4, -9)))
        except Exception:
            for node in reversed(tuple(n for n in tops.children() if n not in before)):
                node.destroy()
            h._node_cache.clear()
            raise

        if old and hasattr(tops, 'deleteItems'):
            tops.deleteItems(tuple(old))
        else:
            for node in old:
                node.destroy()
        h._node_cache.clear()
        h.tag(final, project, 'all_shots')
        final.setName('ALL_SHOTS', unique_name=True)
        final.setDisplayFlag(True)
        tops.setUserData('soulshot.queue_mode', 'pdg_farm')
        return final


class PDGFarmBackend(farm.RenderBackend):
    name = 'pdg_farm'
    label = 'PDG Farm (HQueue TOP)'
    thread_safe_status = False

    def preflight(self, root, project, shot_ids, mode, farm_cfg, machine_cfg):
        issues = farm.preflight_common(
            root, project, shot_ids, mode, farm_cfg, machine_cfg,
            snapshot_candidate=farm_cfg.get('snapshot_dir') or '$HIP',
        )
        tops = h.tagged(root, 'topnet')
        try:
            batch.assert_idle(tops)
        except ValueError as exc:
            issues.append(farm.PreflightIssue('error', str(exc)))
        custom_sched = (farm_cfg.get('scheduler_node') or '').strip()
        if custom_sched:
            if tops.node(custom_sched) is None:
                issues.append(farm.PreflightIssue('error', f'Scheduler node "{custom_sched}" not found in {tops.path()}.'))
        else:
            if not (machine_cfg.get('hqueue_server') or '').strip():
                issues.append(farm.PreflightIssue('error', 'HQueue Server URL is not configured in Farm Settings.'))
            if not (machine_cfg.get('hqueue_hqroot') or '').strip():
                issues.append(farm.PreflightIssue('warning', 'HQueue $HQROOT shared directory is blank; PDG Farm workers may fail to sync.'))
        return issues

    def submit(self, root, project, shot_ids, mode, snapshot, portable_snapshot, farm_cfg, machine_cfg):
        final = build_parallel_queue(root, project, shot_ids, portable_snapshot, farm_cfg, machine_cfg, mode=mode)
        final.cookWorkItems(block=False)
        return farm.SubmissionResult(
            backend=self.name,
            batch_name=project.name,
            jobs=[],
            snapshot=str(snapshot),
            portable_snapshot=portable_snapshot,
            message='PDG Farm queue submitted. Follow progress in BATCH TOP network.',
            queue=final,
        )

    def status(self, receipt, machine_cfg):
        if receipt.queue is not None:
            return batch.progress(receipt.queue)
        return 'PDG Farm status unavailable.', False

    def cancel(self, receipt, machine_cfg):
        queue = receipt.queue
        if queue is None:
            return
        pdg_node = queue.getPDGNode() if hasattr(queue, 'getPDGNode') else None
        ctx = getattr(pdg_node, 'context', None) if pdg_node is not None else None
        if ctx is not None and hasattr(ctx, 'cancelCook'):
            ctx.cancelCook()
