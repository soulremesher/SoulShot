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


@contextmanager
def transaction(root,global_parameters=False):
    """Restore graph and touched configuration if a migration/cook fails."""
    nodes=tuple(h.network(root).children())
    records={}
    global_names=tuple((h.load(root).global_aovs or {}).keys()) if global_parameters else ()
    comments={n:n.comment() for n in nodes if hasattr(n,"comment")}
    for n in nodes:
        data=dict(n.userDataDict()) if hasattr(n,'userDataDict') else dict(n.data)
        parms=[]
        # Only helpers are edited in-place; originals being replaced retain values.
        if (n.userData(h.ROLE) or '').startswith(('beauty_','render:','comp_input:')):
            for p in (n.parms() if hasattr(n,'parms') else n.params.values()):
                try:parms.append((p,p.keyframes(),p.eval()))
                except Exception:pass
        if global_parameters and (n.userData(h.ROLE) or '').startswith(('render_native:','crypto:')):
            names=global_names if (n.userData(h.ROLE) or '').startswith('render_native:') else ('doprimcrypto','domtlcrypto')
            for name in names:
                p=n.parm(name)
                if p is None:continue
                try:parms.append((p,p.keyframes() if hasattr(p,'keyframes') else (),p.evalAsInt()))
                except Exception:pass
        records[n]=(n.name(),n.position(),n.inputs(),data,
                    n.isBypassed() if hasattr(n,'isBypassed') else None,parms)
    try:yield
    except Exception:
        for n,(_,_,wires,_,_,_) in records.items():
            for i in range(max(len(n.inputs()),len(wires))):n.setInput(i,wires[i] if i<len(wires) else None)
        for n in reversed(h.network(root).children()):
            if n not in records:n.destroy()
        for n,(name,pos,_,data,state,parms) in records.items():
            n.setName(name,unique_name=True);n.setPosition(pos)
            if n in comments:n.setComment(comments[n])
            current=dict(n.userDataDict()) if hasattr(n,'userDataDict') else dict(n.data)
            for key in current:
                if key not in data:n.destroyUserData(key)
            for key,value in data.items():n.setUserData(key,value)
            if state is not None:n.bypass(state)
            for parm,keys,value in parms:
                parm.deleteAllKeyframes()
                if keys:parm.setKeyframes(keys)
                else:parm.set(value,follow_parm_reference=False)
        h._node_cache.clear()
        raise


def compatible(native,shot):
    return (native.type().name().split('::')[0]=='karmarendersettings' and
            rp.raw(native.parm('primpath'))==rp.settings_path(shot) and
            native.parm('renderproductsparentprimpath').evalAsString()=='/Render/Products' and
            native.parm('rendervarsparentprimpath').evalAsString()=='/Render/Vars')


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
        correct=(crypto.parm('rendersettings').evalAsString()==rp.settings_path(shot) and
                 crypto.parm('renderproductpath').evalAsString()==expected and
                 crypto.parm('renderproductmode').evalAsInt()==1)
        if not correct:
            path=crypto.parm('renderproductpath').evalAsString()
            tracked=json.loads(crypto.userData(rp.FIELDS) or '{}')
            if path not in ('',expected,'/Render/Products/'+rp.name(shot),'/Render/Products/'+rp.name(shot)+'_Crypto',tracked.get('renderproductpath')) and 'SoulShot' not in path:
                warnings.append(shot.name+': customized Cryptomatte product retained: '+path);return False
            picture=crypto.parm('cryptopicture');old_picture=rp.raw(picture)
            custom=(not picture.isAtDefault() and old_picture not in ('',rp.CRYPTO_EXPRESSION,crypto.userData('soulshot.crypto_expression')))
            keys=picture.keyframes() if custom else ()
            crypto=replace_node(root,crypto,'karmacryptomatte')
            rp.crypto(root,shot,crypto,fresh=True)
            if custom:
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
    mode=hou.updateModeSetting()
    try:
        hou.setUpdateMode(hou.updateMode.AutoUpdate)
        hou.setContextOption(project.option,shot.id)
        output.cook(force=True)
        stage=output.stage(use_last_cook_context_options=False)
    finally:
        hou.setContextOption(project.option,previous)
        hou.setUpdateMode(mode)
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
def update(root):
    from . import batch,animation
    from .settings_houdini import adopt
    project=adopt(root);project.validate()
    if project.pipeline_version>CURRENT:raise ValueError('This HIP uses a newer SoulShot pipeline. Update the addon first.')
    batch.assert_idle(h.tagged(root,'topnet'))
    if not h.is_flat(root):raise ValueError('Legacy subnet architecture cannot be migrated safely in place; project left unchanged.')
    warnings=[]
    with hou.undos.group('Update SoulShot pipeline'),transaction(root,global_parameters=True):
        # Repair from saved wire records; ambiguous artist graphs remain reported.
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
        warnings.extend((root.userData('soulshot.obj_warnings') or '').splitlines())
        if not warnings:
            project=h.load(root);project.pipeline_version=CURRENT;h.save(root,project)
        root.setUserData('soulshot.update_report','\n'.join(dict.fromkeys(warnings)))
    h.notify()
    return ('Update completed. '+str(len(project.shots))+' shots checked.' if not warnings else
            'Update completed with preserved conflicts:\n'+'\n'.join(dict.fromkeys(warnings)))

