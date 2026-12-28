"""Visible native TOP graph with whole-shot render -> comp dependencies."""
from datetime import datetime
from pathlib import Path
import shutil
import uuid
import json
import hou
from .model import shot_sort_key
from . import houdini as h


def _set_inputs(node,sources):
    old=node.inputs()
    for index,value in enumerate(sources):
        if (old[index] if index<len(old) else None)!=value:node.setInput(index,value)
    for index in range(len(node.inputs())-1,len(sources)-1,-1):
        node.setInput(index,None)


def history_nodes(tops):
    """Identify retained job histories, without absorbing canonical queue nodes."""
    owner=tops.userData(h.OWNER)
    nodes=set();pending=[n for n in tops.children() if n.userData(h.ROLE)=='batch_finish' and n.userData(h.OWNER)==owner]
    while pending:
        node=pending.pop()
        if node is None or node in nodes or node.parent()!=tops or node.userData('soulshot.canonical'):continue
        if node.userData(h.OWNER)!=owner:continue
        role=node.userData(h.ROLE) or ''
        if role!='batch_finish' and not role.startswith(('history_','batch_render:','batch_comp:','batch_continue:')):continue
        nodes.add(node);pending.extend(node.inputs())
    return nodes


def sync_all_shots(root):
    """One canonical serial queue. Reuse enabled tasks; omit disabled steps."""
    project=h._read(root);tops=h.tagged(root,'topnet')
    if tops.userData('soulshot.queue_mode')=='pdg_farm':
        return
    if tops.userData('soulshot.queue_mode')=='preview':return h.tagged(root,'all_shots')
    assert_idle(tops)
    scope=json.loads(tops.userData('soulshot.queue_scope') or 'null')
    mode=tops.userData('soulshot.queue_mode') or 'both'
    before=set(tops.children());history=history_nodes(tops)
    managed={n for n in before if n not in history and n.userData(h.OWNER)==project.id and
             (n.userData(h.ROLE)=='all_shots' or (n.userData(h.ROLE) or '').startswith(('queue:','batch_render:','batch_comp:','batch_continue:')))}
    roles={}
    for node in managed:
        role=node.userData(h.ROLE)
        if role in roles:raise ValueError('Duplicate generated TOP identity: '+role)
        roles[role]=node
    desired=[(shot,kind) for shot in sorted(project.shots,key=shot_sort_key)
             if scope is None or shot.id in scope for kind in enabled_kinds(shot,mode)]
    keep={'all_shots',*('batch_'+kind+':'+shot.id for shot,kind in desired),
          *('batch_continue:'+shot.id for shot,kind in desired)}
    # Retain dormant tasks so toggling a checkbox reuses their identity/settings.
    shot_ids={shot.id for shot in project.shots}
    keep.update(n.userData(h.ROLE) for n in managed
                if (n.userData(h.ROLE) or '').startswith(('batch_render:','batch_comp:','batch_continue:'))
                and n.userData(h.ROLE).rsplit(':',1)[-1] in shot_ids)
    obsolete={n for n in managed if n.userData(h.ROLE) not in keep}
    for node in before-managed:
        if any(source in obsolete for source in node.inputs()):
            raise ValueError(node.path()+': disconnect this custom node from disabled generated tasks before changing the queue.')
    for node in managed:
        if any(source is not None and source not in managed for source in node.inputs()):
            raise ValueError(node.path()+': custom upstream TOP connection preserved; rebuild or disconnect it before changing the queue.')
    wires={n:n.inputs() for n in managed};created=[]
    try:
        final=roles.get('all_shots')
        if final is None:
            final=h.tag(h.node_of(tops,('merge',),'ALL_SHOTS'),project,'all_shots');created.append(final)
        active_wired={final}
        previous=None
        for index,(shot,kind) in enumerate(desired):
            role='batch_'+kind+':'+shot.id;node=roles.get(role)
            if node is None:
                node=create_task(root,shot,kind,tops);created.append(node)
            if node.userData('soulshot.canonical')!=shot.id:node.setUserData('soulshot.canonical',shot.id)
            _set_inputs(node,[previous] if previous is not None else [])
            active_wired.add(node)
            previous=node
            if index+1==len(desired) or desired[index+1][0].id!=shot.id:
                gate=roles.get('batch_continue:'+shot.id)
                if gate is None:
                    gate=create_completion(root,shot,tops);created.append(gate)
                _set_inputs(gate,[previous]);active_wired.add(gate);previous=gate
        _set_inputs(final,[previous] if previous is not None else [])
        # Disconnect dormant kept tasks/gates so deactivated shots never bifurcate upstream outputs.
        for dormant in managed-active_wired-obsolete:
            _set_inputs(dormant,[])
    except Exception:
        for node,inputs in wires.items():_set_inputs(node,inputs)
        for node in reversed(tuple(n for n in tops.children() if n not in before)):node.destroy()
        h._node_cache.clear();raise
    # No creative node is deleted. Validate and finish wiring before discarding
    # only obsolete generated tasks and redundant legacy per-shot merges.
    if obsolete:
        if hasattr(tops,'deleteItems'):tops.deleteItems(tuple(obsolete))
        else:
            for node in obsolete:node.destroy()
        h._node_cache.clear()
    if not getattr(final,'isDisplayFlagSet',lambda:False)():final.setDisplayFlag(True)
    return final


def create_completion(root,shot,parent):
    """A static no-command PDG item waits for success or failure of this shot.

    Comp retains a strict render dependency; only the next shot crosses this
    boundary. Failed ROP items and their worker logs remain available in PDG.
    """
    node=h.node_of(parent,('pythonprocessor',),h.slug(shot.name)+'_DONE')
    h.tag(node,h._read(root),'batch_continue:'+shot.id)
    node.setUserData('soulshot.canonical',shot.id)
    h.parameter(node,('clearfailures',)).set(1)
    h.parameter(node,('generate',)).set(
        'for upstream_item in upstream_items:\n'
        '    item_holder.addWorkItem(parent=upstream_item)\n')
    node.setComment('Wait for this shot to finish; continue after a render or comp failure.')
    return node


def create_task(root, shot, kind, parent, snapshot=None):
    project = h._read(root)
    role = "preview" if kind == "preview" else "render" if kind == "render" else "comp_output"
    target = h.tagged(root, role + ":" + shot.id)
    task = h.node_of(parent, ("ropfetch",), h.slug(shot.name) + "_" + kind.upper())
    h.tag(task, project, "batch_" + kind + ":" + shot.id)
    task.setComment(shot.name + " | ROP Node Configuration")
    h.parameter(task, ("roppath",)).set(target.path())
    # Let the target ROP control its frame mode, range and increment.
    # One work item still runs the full ROP operation before the next step.
    h.set_menu(h.parameter(task, ("framegeneration",)), ("ROP Node Configuration",))
    h.parameter(task,('singletask',)).set(1)
    h.parameter(task,('pdg_cooktype',)).set(2)
    # One work item executes the complete ROP range. Downstream comp
    # therefore cannot start while later source frames are still writing.
    cache = h.parameter(task, ("pdg_cachemode",))
    h.set_menu(cache, ("Write Files",))
    if snapshot:
        h.parameter(task, ("useexternalhip",)).set(1)
        h.parameter(task, ("externalhip",)).set(str(snapshot).replace("\\", "/"))
    if kind == "preview":
        h.parameter(task,('usecustomoutput',)).set(1)
        h.parameter(task,('customoutput',)).set('picture')
    if kind == "comp":
        output = h.parameter(target, ("picture", "filename", "outputfile", "copoutput"),
                             ("Output Picture", "Output File", "File Name"))
        h.parameter(task, ("usecustomoutput",)).set(1)
        h.parameter(task, ("customoutput",)).set(output.name())
    return task


def sync_shot_queue(root, shot_id):
    """Compatibility entry point; every shot participates in one ordered queue."""
    h._read(root).shot(shot_id)
    return sync_all_shots(root)


def effective_kinds(shot, mode, skip_comp=False):
    kinds = enabled_kinds(shot, mode)
    if skip_comp and mode != 'preview':
        kinds = [k for k in kinds if k != 'comp']
    return kinds


def enabled_kinds(shot, mode):
    if mode=="preview":return ["preview"] if shot.preview_enabled else []
    return [kind for kind,enabled in (('render',shot.render_enabled),('comp',shot.comp_enabled))
            if enabled and mode in ('both',kind)]


def assert_idle(tops):
    for node in tops.children():
        getter = getattr(node,'getPDGNode',None)
        pdg_node = getter() if getter else None
        ctx = getattr(pdg_node,'context',None) if pdg_node is not None else None
        if ctx is not None and (ctx.cooking or ctx.canceling):
            raise ValueError('Wait for the TOP cook to finish or stop it before changing the queue.')


@h.construction
def rebuild(root, ids=None, mode='both', snapshot=None, reuse=False):
    """Construct the replacement before deleting generated nodes; keep custom nodes/schedulers."""
    if mode not in ('both','render','comp','preview'):
        raise ValueError('Unknown queue mode.')
    ids = None if ids is None else list(ids)
    id_set = None if ids is None else set(ids)
    project = h._read(root)
    shots = sorted((s for s in project.shots if (id_set is None or s.id in id_set) and enabled_kinds(s,mode)),key=shot_sort_key)
    if not shots:
        raise ValueError('No enabled shots selected for this operation.')
    tops = h.tagged(root,'topnet')
    assert_idle(tops)
    manifest=None
    if mode=='preview':
        from . import preview
        shots=preview.selected(project,ids)
    if mode != 'preview' and reuse and tops.userData('soulshot.queue_mode') not in ('preview', 'pdg_farm'):
        # Submission reuses canonical tasks; only selection/dependency changes
        # alter wiring. Render quality never changes TOP structure.
        old_scope = tops.userData('soulshot.queue_scope')
        old_mode = tops.userData('soulshot.queue_mode')
        saved_tasks = []
        try:
            tops.setUserData('soulshot.queue_scope',json.dumps(ids))
            tops.setUserData('soulshot.queue_mode',mode)
            final=sync_all_shots(root)
            for shot in shots:
                for kind in enabled_kinds(shot,mode):
                    task=h.tagged(root,'batch_'+kind+':'+shot.id)
                    target=h.tagged(root,('render:' if kind=='render' else 'comp_output:')+shot.id)
                    saved_tasks.append((task,task.parm('roppath').unexpandedString(),task.parm('useexternalhip').eval(),task.parm('externalhip').unexpandedString()))
                    task.parm('roppath').set(target.path())
                    task.parm('useexternalhip').set(int(snapshot is not None))
                    if snapshot is not None:task.parm('externalhip').set(str(snapshot).replace('\\','/'))
            organize(root,synchronize=False)
            return final
        except Exception:
            for key,val in (('soulshot.queue_scope',old_scope),('soulshot.queue_mode',old_mode)):
                if val is None:tops.destroyUserData(key)
                else:tops.setUserData(key,val)
            for task,old_rop,old_use,old_ext in reversed(saved_tasks):
                try:
                    task.parm('roppath').set(old_rop)
                    task.parm('useexternalhip').set(old_use)
                    task.parm('externalhip').set(old_ext)
                except Exception:pass
            raise
    before = set(tops.children())
    history=history_nodes(tops)
    old = {n for n in before if n not in history and n.userData(h.OWNER) == project.id and
           (n.userData(h.ROLE) or '').startswith(('batch_','queue:','all_shots'))}
    for node in before-old:
        if any(source in old for source in node.inputs()):
            raise ValueError(node.path()+': disconnect this custom node from the generated queue before rebuilding.')
    saved_preview_rops = []
    if mode=='preview' and snapshot is not None:
        for pshot in preview.selected(project,ids):
            pnode=h.tagged(root,'preview:'+pshot.id)
            pic=h.parameter(pnode,('picture',))
            saved_preview_rops.append((pnode,pic,pic.unexpandedString(),pnode.userData('soulshot.preview_manifest'),pnode.userData('soulshot.preview_manifest_resolved')))
        shots,manifest=preview.prepare(root,ids)
    names = []
    with hou.undos.group('Rebuild Soul Shot TOPs'):
        try:
            if mode=='preview':
                final=h.tag(h.node_of(tops,('pythonscript',),'SS_PENDING_ALL'),project,'pending_all')
                names.append((final,'SCENE_PREVIEW_VIDEO'))
                h.parameter(final,('pdg_cooktype',)).set(2)
                h.set_menu(h.parameter(final,('pdg_cachemode',)),('Write Files',))
                h.parameter(final,('script',)).set(preview.assembly_script(manifest))
                previous=None
                if manifest is None:
                    # Building inspects a graph only. Native manual TOP cooking
                    # must not render stale/completed ROP output paths.
                    previous=h.tag(h.node_of(tops,('pythonscript',),'SUBMIT_PREVIEW_FIRST'),project,'batch_preview_guard')
                    h.parameter(previous,('pdg_cooktype',)).set(2)
                    h.parameter(previous,('script',)).set("raise RuntimeError('Use SoulShot Batch > Submit to validate and reserve a preview version before rendering.')")
                for shot in shots:
                    task=create_task(root,shot,'preview',tops,snapshot)
                    task.setUserData('soulshot.canonical',shot.id)
                    names.append((task,h.slug(shot.name)+'_PREVIEW'))
                    if previous is not None:task.setInput(0,previous)
                    previous=task
                final.setInput(0,previous)
                if manifest is not None:final.setUserData('soulshot.preview_manifest',str(manifest))
            else:
                final = h.tag(h.node_of(tops,('merge',),'SS_PENDING_ALL'),project,'pending_all')
                names.append((final,'ALL_SHOTS'))
                previous=None
                for shot in shots:
                    for kind in enabled_kinds(shot,mode):
                        node=create_task(root,shot,kind,tops,snapshot)
                        node.setUserData('soulshot.canonical',shot.id)
                        names.append((node,h.slug(shot.name)+'_'+kind.upper()))
                        if previous is not None:node.setInput(0,previous)
                        previous=node
                    gate=create_completion(root,shot,tops)
                    gate.setInput(0,previous);previous=gate
                    names.append((gate,h.slug(shot.name)+'_DONE'))
                if previous is not None:final.setInput(0,previous)
        except Exception as exc:
            for node in reversed(tuple(n for n in tops.children() if n not in before)):
                node.destroy()
            h._node_cache.clear()
            for pnode,pic,old_pic,old_manifest,old_resolved in reversed(saved_preview_rops):
                try:pic.set(old_pic,follow_parm_reference=False)
                except TypeError:pic.set(old_pic)
                except Exception:pass
                for key,val in (('soulshot.preview_manifest',old_manifest),('soulshot.preview_manifest_resolved',old_resolved)):
                    try:
                        if val is None:pnode.destroyUserData(key)
                        else:pnode.setUserData(key,val)
                    except Exception:pass
            if manifest is not None:
                from . import preview_files
                try:preview_files.mark(manifest,'failed',error=str(exc))
                except Exception:pass
            raise
        if old and hasattr(tops,'deleteItems'):
            tops.deleteItems(tuple(old))
        else:
            for node in old:node.destroy()
        h._node_cache.clear()
        h.tag(final,project,'all_shots')
        tops.setUserData('soulshot.queue_scope',json.dumps(ids))
        tops.setUserData('soulshot.queue_mode',mode)
        for node,name in names:
            node.setName(name,unique_name=True)
        organize(root)
        return final


def build(root, ids=None, mode="both", snapshot=None):
    if mode not in ("render", "both", "comp"):
        raise ValueError("Unknown queue mode.")
    ids = None if ids is None else set(ids)
    project = h._read(root)
    shots = sorted((s for s in project.shots if ids is None or s.id in ids),key=shot_sort_key)
    shots = [s for s in shots if enabled_kinds(s,mode)]
    if not shots:
        raise ValueError("No enabled shots selected for this operation.")
    tops = h.tagged(root, "topnet")
    assert_idle(tops)
    queue = tops
    before = set(tops.children())
    x = max((n.position()[0] for n in before), default=-4) + 4
    try:
        label = shots[0].name if len(shots) == 1 else project.name + '_Selected'
        final = h.node_of(queue, ('merge',), h.slug(label) + '_' + mode.upper() + '_FINISHED')
        h.tag(final, project, 'batch_finish')
        tail = None
        history_id=uuid.uuid4().hex[:8]
        row=0
        for index, shot in enumerate(shots):
            kinds = enabled_kinds(shot,mode)
            for kind in kinds:
                if kind == "comp" and not shot.comp_enabled:
                    continue
                task = create_task(root, shot, kind, queue, snapshot)
                h.tag(task,project,'history_'+kind+':'+shot.id+':'+history_id)
                if tail is not None:
                    task.setInput(0, tail)
                task.setPosition(hou.Vector2((x, -row*3)));row+=1
                tail = task
            gate=create_completion(root,shot,queue)
            h.tag(gate,project,'history_continue:'+shot.id+':'+history_id)
            gate.destroyUserData('soulshot.canonical')
            gate.setInput(0,tail);gate.setPosition(hou.Vector2((x,-row*3)));row+=1
            tail=gate
        final.setInput(0,tail)
        final.setPosition(hou.Vector2((x, -row*3)))
        final.setDisplayFlag(True)
        return final, final
    except Exception:
        for node in tops.children():
            if node not in before:
                try:node.destroy()
                except hou.ObjectWasDeleted:pass
        h._node_cache.clear()
        raise


def _dir_target(parm, frame):
    from . import render_pipeline as rp, render_versions
    if parm is None:return None
    raw_val=rp.raw(parm)
    if raw_val==rp.CRYPTO_EXPRESSION and hasattr(parm,'evalAsStringAtFrame'):
        return Path(parm.evalAsStringAtFrame(frame)).parent
    if raw_val==rp.CRYPTO_EXPRESSION:
        return Path(parm.evalAsString()).parent
    return Path(render_versions.expand(raw_val,frame)).parent


@h.construction
def submit(root, ids, mode, backend=None, preflight_checked=False):
    from .settings_houdini import adopt, transaction
    from .settings import resolve_farm_settings
    from .graph import optional
    from . import farm, render_pipeline as rp, render_versions
    ids = None if ids is None else list(ids)
    tops=h.tagged(root,'topnet');assert_idle(tops)
    project = adopt(root,ids)
    project.validate()
    farm_cfg = resolve_farm_settings(project)
    machine_cfg = farm.load_machine_config()
    effective_backend = 'local' if mode == 'preview' else (backend or farm_cfg['backend'])
    skip_comp = bool(effective_backend != 'local' and farm_cfg.get('skip_comp_on_farm'))
    backend_obj = farm.get_backend(effective_backend)
    selected_ids = None if ids is None else set(ids)
    # Synchronize existing managed render nodes before validating paths/versioning.
    with transaction(root):
        for shot in project.shots:
            if selected_ids is None or shot.id in selected_ids: h.update_output_parameters(root,shot)
    ids = [s.id for s in project.shots if (selected_ids is None or s.id in selected_ids)
           and effective_kinds(s, mode, skip_comp=skip_comp)]
    if not ids:raise ValueError('No enabled shots selected for this operation.')
    tops=h.tagged(root,'topnet');assert_idle(tops)
    errors = [] if mode=='preview' else h.validate(root, ids, require_camera=False)
    for shot in project.shots:
        if shot.id in ids and 'render' in effective_kinds(shot, mode, skip_comp=skip_comp) and not shot.camera:
            errors.append(shot.name + ': no camera assigned')
    if errors:
        raise ValueError("\n".join(errors))
    source = Path(hou.hipFile.path())
    if hou.hipFile.isNewFile():
        raise ValueError("Save the HIP once before submitting a queue.")
    if effective_backend != 'local' and not preflight_checked:
        preflight_issues = backend_obj.preflight(root, project, ids, mode, farm_cfg, machine_cfg)
        pf_errors = [issue.message for issue in preflight_issues if issue.level == 'error']
        if pf_errors:
            raise ValueError("\n".join(pf_errors))
    # Same folder preserves $HIP-relative assets without rewriting paths.
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    snap_name = source.stem + "_SoulShot_job_" + stamp + source.suffix
    snap_dir_expr = (farm_cfg.get('snapshot_dir') or '').strip()
    if effective_backend != 'local' and snap_dir_expr:
        expanded_snap_dir = Path(hou.expandString(snap_dir_expr))
        snapshot = expanded_snap_dir / snap_name
    else:
        snapshot = source.with_name(snap_name)
    portable_snapshot = farm.portable_path(snapshot) if effective_backend != 'local' else str(snapshot)
    version_plan=None;launched=False;saved_hip=False;saved_skip=[];queue=None
    try:
        for shot in project.shots:
            if shot.id not in ids:
                continue
            if effective_kinds(shot, mode, skip_comp=skip_comp) == ["comp"]:
                native_node=optional(root,'render_native:'+shot.id)
                pic_parm=native_node.parm('picture') if native_node is not None else None
                pattern=(rp.raw(pic_parm) if pic_parm is not None else '') or project.output(shot)
                missing = render_versions.missing_frames([pattern],shot.render_range)
                if missing:
                    raise ValueError(f"{shot.name}: source renders missing at frame {missing[0]} "
                                     f"({len(missing)} missing).")
        if mode!='preview':
            render_ids=[shot.id for shot in project.shots if shot.id in ids and 'render' in effective_kinds(shot, mode, skip_comp=skip_comp)]
            version_plan=render_versions.plan(root,render_ids)
            with hou.undos.group('Version SoulShot renders'):
                version_plan.apply()
            project=h._read(root)
        if mode!='preview':
            # The ROP still owns the user's range. Protect completed products
            # while resuming an incomplete version; a complete version advances.
            from .settings_houdini import set_managed
            for shot in project.shots:
                if shot.id in ids and 'render' in effective_kinds(shot, mode, skip_comp=skip_comp):
                    rop=h.tagged(root,'render:'+shot.id)
                    skip_parm=h.parameter(rop,('skiprenderedframes',),('Skip Existing Frames',))
                    saved_skip.append((skip_parm,skip_parm.eval()))
                    set_managed(skip_parm,1)
        if effective_backend == 'local':
            queue = final = rebuild(root, ids, mode, snapshot, reuse=True)
        if mode!='preview':
            from .pipeline import prior_bypass
            for shot in project.shots:
                if shot.id not in ids:continue
                start_frame=shot.render_range[0]
                for kind in effective_kinds(shot, mode, skip_comp=skip_comp):
                    if kind=='render':
                        native=h.tagged(root,'render_native:'+shot.id)
                        folder=_dir_target(native.parm('picture'),start_frame)
                        if folder is not None:folder.mkdir(parents=True,exist_ok=True)
                        crypto=optional(root,'crypto:'+shot.id)
                        if crypto is not None and not prior_bypass(crypto):
                            cfolder=_dir_target(crypto.parm('cryptopicture'),start_frame)
                            if cfolder is not None:cfolder.mkdir(parents=True,exist_ok=True)
                    elif kind=='comp':
                        comp=h.tagged(root,'comp_output:'+shot.id)
                        parm=h.parameter(comp,('picture','filename','outputfile','copoutput'),('Output Picture','Output File','File Name'))
                        cfolder=_dir_target(parm,start_frame)
                        if cfolder is not None:cfolder.mkdir(parents=True,exist_ok=True)
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        hou.hipFile.save()
        saved_hip = True
        shutil.copy2(source, snapshot)
        if effective_backend == 'local':
            launched=True
            final.cookWorkItems(block=(mode=="preview" and not hou.isUIAvailable()))
            return queue
        result = backend_obj.submit(root, project, ids, mode, snapshot, portable_snapshot, farm_cfg, machine_cfg)
        launched = True
        farm.save_receipt(root, result)
        return result.queue if effective_backend == 'pdg_farm' else result
    except Exception as exc:
        # Restore paths/metadata if submission setup failed. Once workers may
        # have started, retain the selected version so retries resume it.
        if not launched:
            for parm,old_val in reversed(saved_skip):
                try:parm.set(old_val,follow_parm_reference=False)
                except TypeError:parm.set(old_val)
                except Exception:pass
            if version_plan is not None:version_plan.rollback()
            if saved_hip:
                try: hou.hipFile.save()
                except Exception: pass
            if mode=='preview' and queue is not None:
                manifest=queue.userData('soulshot.preview_manifest')
                if manifest:
                    from . import preview_files
                    try:preview_files.mark(manifest,'failed',error=str(exc))
                    except Exception:pass
        # Keep the graph and snapshot for diagnosis. Never delete an output.
        raise


def _inclusive(pair):
    return pair[0], pair[1] + 1


def _is_idle(tops):
    for node in tops.children():
        getter = getattr(node,'getPDGNode',None)
        pdg_node = getter() if getter else None
        ctx = getattr(pdg_node,'context',None) if pdg_node is not None else None
        if ctx is not None and (ctx.cooking or ctx.canceling):
            return False
    return True


def organize(root,synchronize=True):
    """Align generated streams without moving custom nodes or schedulers."""
    tops=h.tagged(root,'topnet')
    if tops.userData('soulshot.queue_mode')=='pdg_farm':
        return
    if tops.userData('soulshot.queue_mode')=='preview':
        project=h._read(root)
        nodes={n.userData(h.ROLE):n for n in tops.children() if n.userData(h.OWNER)==project.id}
        row=0
        guard=nodes.get('batch_preview_guard')
        if guard is not None:guard.setPosition(hou.Vector2((0,0)));row=1
        for shot in sorted(project.shots,key=shot_sort_key):
            task=nodes.get('batch_preview:'+shot.id)
            if task is not None:task.setPosition(hou.Vector2((0,-row*3)));row+=1
        final=nodes.get('all_shots')
        if final is not None:
            final.setPosition(hou.Vector2((0,-row*3)));final.setDisplayFlag(True)
        return
    if synchronize and not _is_idle(tops):
        synchronize=False
    final=sync_all_shots(root) if synchronize else h.tagged(root,'all_shots')
    row=0
    scope=json.loads(tops.userData('soulshot.queue_scope') or 'null')
    mode=tops.userData('soulshot.queue_mode') or 'both'
    nodes={n.userData(h.ROLE):n for n in tops.children() if n.userData('soulshot.canonical')}
    ordered_shots=sorted(h._read(root).shots,key=shot_sort_key)
    placed=set()
    for shot in ordered_shots:
        if scope is not None and shot.id not in scope:continue
        kinds=enabled_kinds(shot,mode)
        if not kinds:continue
        for kind in kinds:
            node=nodes.get('batch_'+kind+':'+shot.id)
            if node is not None:
                node.setPosition(hou.Vector2((4,-row*3)));placed.add(node);row+=1
        gate=nodes.get('batch_continue:'+shot.id)
        if gate is not None:
            gate.setPosition(hou.Vector2((4,-row*3)));placed.add(gate);row+=1
    final.setPosition(hou.Vector2((4,-row*3)))
    dormant_row=0
    for shot in ordered_shots:
        for prefix in ('batch_render:','batch_comp:','batch_continue:'):
            node=nodes.get(prefix+shot.id)
            if node is not None and node not in placed:
                node.setPosition(hou.Vector2((-2,-dormant_row*3)));placed.add(node);dormant_row+=1
    history=history_nodes(tops)
    for index,end in enumerate(sorted((n for n in history if n.userData(h.ROLE)=='batch_finish'),key=lambda n:n.name())):
        chain=[];pending=[end];seen=set()
        while pending:
            node=pending.pop()
            if node is None or node in seen or node not in history:continue
            seen.add(node);chain.append(node);pending.extend(node.inputs())
        for depth,node in enumerate(reversed(chain)):node.setPosition(hou.Vector2((12+index*6,-depth*3)))


def progress(queue):
    """Read existing PDG state/log locations without cooking or scanning outputs."""
    jobs=[];ordered=[];stack=[s for s in reversed(queue.inputs()) if s is not None];seen={queue}
    while stack:
        node=stack.pop()
        if node in seen:continue
        seen.add(node);ordered.append(node)
        stack.extend(source for source in reversed(node.inputs()) if source is not None)
    ordered.reverse()
    for node in ordered:
        if not node.userData('soulshot.canonical') or not (node.userData(h.ROLE) or '').startswith(('batch_render:','batch_comp:')):continue
        pdg_node=node.getPDGNode()
        for item in (getattr(pdg_node,'workItems',()) if pdg_node is not None else ()):
            jobs.append((node.name(),str(item.state),getattr(item,'logURI','')))
    graph=queue.getPDGNode()
    ctx=getattr(graph,'context',None) if graph is not None else None
    running=ctx is not None and (ctx.cooking or ctx.canceling)
    active=[];failed=[];cancelled=[];done=[];waiting_count=0
    for job in jobs:
        state_str=job[1]
        if state_str.endswith('Cooking'):active.append(job)
        elif 'Fail' in state_str:failed.append(job)
        elif 'Cancel' in state_str:cancelled.append(job)
        elif state_str.endswith(('CookedSuccess','CookedCache')):done.append(job)
        else:waiting_count+=1
    state='running' if running else 'failed' if failed else 'cancelled' if cancelled else 'incomplete' if waiting_count or active else 'finished' if jobs else 'not started'
    message='Final '+state+': '+str(len(active))+' running, '+str(waiting_count)+' waiting, '+str(len(done))+' finished'
    if failed:message+=', '+str(len(failed))+' failed'
    if cancelled:message+=', '+str(len(cancelled))+' cancelled'
    relevant=failed or active or cancelled
    if relevant:
        name,_,log=relevant[0];message+=' — '+name
        if log:message+='\nLog: '+str(log)
    if running and not jobs:message+=' (generating work items)'
    return message,bool(running)
