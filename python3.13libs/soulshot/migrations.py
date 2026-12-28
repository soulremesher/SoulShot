"""Explicit, conservative pipeline migrations. Never invoked on HIP load."""
import json
from contextlib import contextmanager
import hou
from . import houdini as h,render_pipeline as rp,graph,pipeline
CURRENT=5


def backup(root,node):
    """Retain old opinions inline, bypassed; transfer managed identity only."""
    role=node.userData(h.ROLE)
    node.setUserData('soulshot.legacy_role',role)
    node.setUserData(h.ROLE,'legacy:'+role)
    node.setName(node.name()+'_LEGACY',unique_name=True)
    if hasattr(node,'setComment'):node.setComment((node.comment()+'\n' if node.comment() else '')+'SoulShot legacy backup: replaced by Update. Original parameters retained.')
    pipeline.set_bypass(node,True)
    return role


def replace_node(root,node,kind):
    consumers=[(n,i) for n in h.network(root).children() for i,v in enumerate(n.inputs()) if v==node]
    oldname=node.name();role=node.userData(h.ROLE)
    if not hasattr(node,'bypass'):raise ValueError(node.path()+': cannot safely bypass this node.')
    # Create first: a missing node type must never disable a working original.
    if node.type().name().split('::')[0]==kind:
        new=hou.copyNodesTo((node,),h.network(root))[0]
    else:new=h.node_of(h.network(root),(kind,),oldname+'_UPDATED')
    backup(root,node)
    h.tag(new,h.load(root),role);new.setName(oldname,unique_name=True)
    new.setInput(0,node);pipeline.set_bypass(new,False)
    for consumer,index in consumers:consumer.setInput(index,new)
    return new


def _is_value_parm(p):
    try:
        tpl_type=p.parmTemplate().type()
        non_value=(getattr(hou.parmTemplateType,'FolderSet',object()),
                   getattr(hou.parmTemplateType,'Folder',object()),
                   getattr(hou.parmTemplateType,'Button',object()),
                   getattr(hou.parmTemplateType,'Label',object()),
                   getattr(hou.parmTemplateType,'Separator',object()),
                   getattr(hou.parmTemplateType,'Data',object()))
        if tpl_type in non_value:return False
    except Exception:pass
    return not getattr(p,'isLocked',lambda:False)()


def _is_string_parm(p):
    try:
        return p.parmTemplate().type() in (getattr(hou.parmTemplateType,'String','string'),'string')
    except Exception:return False


@contextmanager
def transaction(root,global_parameters=False):
    """Restore graph and touched configuration if a migration/cook fails."""
    top_nodes=tuple(h.network(root).children())
    nodes=tuple(dict.fromkeys((*top_nodes,*h.managed_nodes(root))))
    records={}
    global_names=tuple((h.load(root).global_aovs or {}).keys()) if global_parameters else ()
    comments={n:n.comment() for n in nodes if hasattr(n,"comment")}
    for n in nodes:
        data=dict(n.userDataDict()) if hasattr(n,'userDataDict') else dict(n.data)
        parms=[]
        role=n.userData(h.ROLE) or ''
        # Only helpers are edited in-place; originals being replaced retain values.
        if role.startswith(('beauty_','render:','comp_input:','comp_output:','char_animation:')):
            for p in (n.parms() if hasattr(n,'parms') else n.params.values()):
                if not _is_value_parm(p):continue
                try:
                    keys=p.keyframes() if hasattr(p,'keyframes') else ()
                    if keys:
                        parms.append((p,keys,None,False))
                    elif _is_string_parm(p):
                        val=p.unexpandedString() if hasattr(p,'unexpandedString') else p.eval()
                        parms.append((p,(),val,True))
                    else:
                        parms.append((p,(),p.eval(),False))
                except Exception:pass
        if global_parameters and role.startswith(('render_native:','crypto:')):
            if role.startswith('render_native:'):
                names=tuple(dict.fromkeys((*global_names,'dooutputcs','outputcs','picture','primpath','resolution','engine','samples')))
            else:
                names=('doprimcrypto','domtlcrypto')
            for name in names:
                p=n.parm(name)
                if p is None or not _is_value_parm(p):continue
                try:
                    keys=p.keyframes() if hasattr(p,'keyframes') else ()
                    if _is_string_parm(p):
                        val=p.unexpandedString() if hasattr(p,'unexpandedString') else p.eval()
                        parms.append((p,keys,val,True))
                    else:
                        parms.append((p,keys,p.eval(),False))
                except Exception:pass
        records[n]=(n.name(),n.position(),n.inputs(),data,
                    n.isBypassed() if hasattr(n,'isBypassed') else None,parms)
    try:yield
    except Exception:
        for n,(_,_,wires,_,_,_) in records.items():
            try:
                cur_len=len(n.inputs())
                for i in range(cur_len-1,len(wires)-1,-1):n.setInput(i,None)
                for i,src in enumerate(wires):
                    if (n.inputs()[i] if i<len(n.inputs()) else None)!=src:
                        n.setInput(i,src)
            except hou.ObjectWasDeleted:pass
        for n in reversed(tuple(dict.fromkeys((*h.network(root).children(),*h.managed_nodes(root))))):
            if n not in records:
                try:n.destroy()
                except hou.ObjectWasDeleted:pass
        prev_pipe_busy=pipeline._busy
        pipeline._busy=True
        try:
            for n,(name,pos,_,data,state,parms) in records.items():
                try:
                    n.setName(name,unique_name=True);n.setPosition(pos)
                    if n in comments:n.setComment(comments[n])
                    current=dict(n.userDataDict()) if hasattr(n,'userDataDict') else dict(n.data)
                    for key in current:
                        if key not in data:n.destroyUserData(key)
                    for key,value in data.items():n.setUserData(key,value)
                    if state is not None:n.bypass(state)
                    for parm,keys,value,is_str in parms:
                        if keys:
                            if tuple(parm.keyframes())!=tuple(keys):
                                parm.deleteAllKeyframes();parm.setKeyframes(keys)
                        else:
                            cur=parm.unexpandedString() if (is_str and hasattr(parm,'unexpandedString')) else parm.eval()
                            cur_keys=parm.keyframes() if hasattr(parm,'keyframes') else ()
                            if cur_keys or cur!=value:
                                if cur_keys:parm.deleteAllKeyframes()
                                try:parm.set(value,follow_parm_reference=False)
                                except TypeError:parm.set(value)
                except hou.ObjectWasDeleted:pass
        finally:
            pipeline._busy=prev_pipe_busy
        h._node_cache.clear()
        raise


def compatible(native,shot):
    prim=native.parm('primpath')
    prods=native.parm('renderproductsparentprimpath')
    rvars=native.parm('rendervarsparentprimpath')
    return (native.type().name().split('::')[0]=='karmarendersettings' and
            prim is not None and rp.raw(prim)==rp.settings_path(shot) and
            prods is not None and prods.evalAsString()=='/Render/Products' and
            rvars is not None and rvars.evalAsString()=='/Render/Vars')


def migrate_shot(root,shot,warnings):
    native=graph.optional(root,'render_native:'+shot.id)
    if native is None:
        h.ensure_native_settings(root,shot);native=h.tagged(root,'render_native:'+shot.id)
    if pipeline.prior_bypass(native) or not pipeline.enabled(shot,'render'):
        warnings.append(shot.name+': disabled rendering retained; enable it before migrating render opinions.');return False
    if not compatible(native,shot):
        path=rp.raw(native.parm('primpath')) if native.parm('primpath') is not None else ''
        tracked=json.loads(native.userData(rp.FIELDS) or '{}')
        # Arbitrary custom prims cannot safely be reinterpreted as obsolete defaults.
        if path not in ('','/Render/SoulShot/settings','/Render/'+rp.name(shot),rp.settings_path(shot),tracked.get('primpath')):
            warnings.append(shot.name+': customized Render Settings prim retained: '+path);return False
        picture=native.parm('picture')
        keys=picture.keyframes() if picture is not None and hasattr(picture,'keyframes') else ()
        raw=rp.raw(picture) if picture is not None else h.load(root).output(shot)
        native=replace_node(root,native,'karmarendersettings')
        rp.owned(native,'primpath',rp.settings_path(shot),fresh=True)
        rp.owned(native,'renderproductsparentprimpath','/Render/Products',fresh=True)
        rp.owned(native,'rendervarsparentprimpath','/Render/Vars',fresh=True)
        if keys:native.parm('picture').setKeyframes(keys)
        else:native.parm('picture').set(raw,follow_parm_reference=False)
        fields=json.loads(native.userData(rp.FIELDS) or '{}');fields['picture']=raw
        native.setUserData(rp.FIELDS,json.dumps(fields))
    crypto=graph.optional(root,'crypto:'+shot.id)
    if crypto is not None:
        expected=rp.product_path(shot)
        rs_parm=crypto.parm('rendersettings')
        rp_parm=crypto.parm('renderproductpath')
        rpm_parm=crypto.parm('renderproductmode')
        rpm_ok=False
        if rpm_parm is not None:
            if rpm_parm.evalAsString().casefold() in ('create','new','createproduct','1'):
                rpm_ok=True
            elif not _is_string_parm(rpm_parm):
                try:rpm_ok=(rpm_parm.evalAsInt()==1)
                except (getattr(hou,'OperationFailed',RuntimeError),TypeError,ValueError):rpm_ok=False
        correct=(rs_parm is not None and rs_parm.evalAsString()==rp.settings_path(shot) and
                 rp_parm is not None and rp_parm.evalAsString()==expected and rpm_ok)
        if not correct:
            path=rp_parm.evalAsString() if rp_parm is not None else ''
            tracked=json.loads(crypto.userData(rp.FIELDS) or '{}')
            if path not in ('',expected,'/Render/Products/'+rp.name(shot),'/Render/Products/'+rp.name(shot)+'_Crypto',tracked.get('renderproductpath')) and 'SoulShot' not in path:
                warnings.append(shot.name+': customized Cryptomatte product retained: '+path);return False
            picture=crypto.parm('cryptopicture');old_picture=rp.raw(picture) if picture is not None else ''
            custom=(picture is not None and not getattr(picture,'isAtDefault',lambda:False)() and old_picture not in ('',rp.CRYPTO_EXPRESSION,crypto.userData('soulshot.crypto_expression')))
            keys=picture.keyframes() if custom and hasattr(picture,'keyframes') else ()
            crypto=replace_node(root,crypto,'karmacryptomatte')
            rp.crypto(root,shot,crypto,fresh=True)
            if custom and crypto.parm('cryptopicture') is not None:
                if keys:crypto.parm('cryptopicture').setKeyframes(keys)
                else:crypto.parm('cryptopicture').set(old_picture,follow_parm_reference=False)
            pipeline.set_bypass(crypto,not shot.cryptomatte)
    missing=graph.optional(root,'beauty_product:'+shot.id) is None
    consumers=[(n,i) for n in h.network(root).children() for i,v in enumerate(n.inputs()) if v==native]
    rp.ensure_beauty(root,shot,create=True)
    if missing:
        helper=h.tagged(root,'beauty_product:'+shot.id)
        for node,index in consumers:node.setInput(index,helper)
    rp.finish_links(root,shot,create=True)
    rp.rop(root,shot)
    if shot.cryptomatte and crypto is None:h.ensure_cryptomatte(root,shot)
    return True


def validate_stage(root,shot):
    """Check actual opinions, not just parameter spelling and wiring."""
    from pxr import UsdRender,Sdf
    output=h.tagged(root,'settings:'+shot.id)
    project=h.load(root);previous=hou.contextOption(project.option)
    prev_busy=h._busy;h._busy=True
    try:
        hou.setContextOption(project.option,shot.id)
        output.cook(force=True)
        stage=output.stage(use_last_cook_context_options=False)
    finally:
        h._busy=prev_busy
        if previous is None:
            if project.option in hou.contextOptionNames():hou.removeContextOption(project.option)
        else:hou.setContextOption(project.option,previous)
    if stage is None or output.errors():raise ValueError(shot.name+': composed stage failed: '+str(output.errors()))
    settings=UsdRender.Settings.Get(stage,rp.settings_path(shot))
    if not settings:raise ValueError(shot.name+': missing composed Render Settings.')
    targets=set(settings.GetProductsRel().GetTargets())
    required={Sdf.Path(rp.beauty_path(shot))}
    if shot.cryptomatte:required.add(Sdf.Path(rp.product_path(shot)))
    if not required<=targets:raise ValueError(shot.name+': missing composed beauty/Cryptomatte product links.')
    for path in required:
        if not UsdRender.Product.Get(stage,path):raise ValueError('Missing RenderProduct: '+str(path))


@h.construction
@h.role_scoped
def update(root):
    from . import batch,animation,sections
    from .settings_houdini import adopt
    initial=h._read(root)
    if initial.pipeline_version>CURRENT:raise ValueError('This HIP uses a newer SoulShot pipeline. Update the addon first.')
    batch.assert_idle(h.tagged(root,'topnet'))
    if not h.is_flat(root):raise ValueError('Legacy subnet architecture cannot be migrated safely in place; project left unchanged.')
    warnings=[]
    with hou.undos.group('Update SoulShot pipeline'),transaction(root,global_parameters=True):
        project=adopt(root);project.validate()
        # Repair from saved wire records; ambiguous artist graphs remain reported.
        sections.upgrade(root)
        graph.repair(root)
        h._node_cache.clear()
        from . import aovs
        project=aovs.seed(root)
        for shot in project.shots:
            animation.ensure(root,shot)
            if project.pipeline_version<4:
                if migrate_shot(root,shot,warnings):validate_stage(root,shot)
            if project.pipeline_version<5:
                native=graph.optional(root,'render_native:'+shot.id)
                if native is not None and not pipeline.prior_bypass(native) and pipeline.enabled(shot,'render'):
                    rp.upgrade_output_color(native)
        for shot in h.load(root).shots:h.update_output_parameters(root,shot)
        for node in h.managed_nodes(root):
            if (node.userData(h.ROLE) or '').startswith('char_animation:'):
                h.set_menu(h.parameter(node,('sublayertype',)),('Sublayer Files and Inputs',))
        h.organize(root)
        warnings.extend((root.userData('soulshot.warnings') or '').splitlines())
        obj_warns=[w for w in (root.userData('soulshot.obj_warnings') or '').splitlines() if 'preserved' not in w]
        warnings.extend(obj_warns)
        if not warnings:
            project=h.load(root);project.pipeline_version=CURRENT;h.save(root,project)
        root.setUserData('soulshot.update_report','\n'.join(dict.fromkeys(warnings)))
    h.notify()
    return ('Update completed. '+str(len(project.shots))+' shots checked.' if not warnings else
            'Update completed with preserved conflicts:\n'+'\n'.join(dict.fromkeys(warnings)))

