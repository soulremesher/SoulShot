"""Synchronize the existing per-shot COP2 graph without rebuilding artist work."""
import hou
from . import houdini as h
from .graph import optional

SOURCE='soulshot.comp_source'


def file_parm(node):
    return h.parameter(node,('filename','file'),('File','File Name','Filename'))


def link(node,source,fresh=False,legacy=()):
    """Adopt generated inputs, but retain an explicitly replaced artist input."""
    from .render_pipeline import raw
    parm=file_parm(node)
    previous=node.userData(SOURCE)
    target=source.path()
    referenced=parm.getReferencedParm()
    ref_node=referenced.node() if hasattr(referenced,'node') else None
    src_node=source.node() if hasattr(source,'node') else None
    same_legacy=(ref_node is not None and src_node is not None
                 and ref_node!=src_node
                 and ref_node.userData(h.OWNER)==src_node.userData(h.OWNER)
                 and ref_node.userData('soulshot.legacy_role')==src_node.userData(h.ROLE)
                 and referenced.name()==source.name())
    if (fresh or referenced==source or same_legacy
            or (previous and referenced.path()==previous)
            or raw(parm) in legacy):
        if referenced!=source:
            try:parm.set(source,follow_parm_reference=False)
            except TypeError:parm.set(source)
        if previous!=target:node.setUserData(SOURCE,target)
        return True
    return False


def optional_control(node,names=(),labels=(),inventory=None):
    """COP help headings are not guaranteed to be HOM parameter labels."""
    if inventory is None:
        for name in names:
            parm=node.parm(name)
            if parm is not None:return parm
        if not labels:return None
        parms=tuple(node.parms())
    elif isinstance(inventory,dict):
        for name in names:
            if name in inventory:return inventory[name]
        if not labels:return None
        parms=tuple(inventory.values())
    else:
        parms=tuple(inventory)
        by_name={parm.name():parm for parm in parms}
        for name in names:
            if name in by_name:return by_name[name]
        if not labels:return None
    normalize=lambda text:' '.join(text.replace('&','').replace(':','').casefold().split())
    accepted={normalize(label) for label in labels}
    matches=[parm for parm in parms if normalize(parm.parmTemplate().label()) in accepted]
    return matches[0] if len(matches)==1 else None


def sequence(node,shot):
    """Best-effort optional timing; absent COP controls must never abort init."""
    start,end=shot.render_range
    missing=[]
    inventory={parm.name():parm for parm in node.parms()}
    for names,labels,value in (
            (('overriderange',),('Override Frame Range','Override Range'),1),
            (('filestart',),('File Range Start',),start),
            (('filelength','length'),('File Range Length',),end-start+1),
            (('start',),('Shift to Start at Frame',),start),
            (('still',),('Still Image',),0)):
        parm=optional_control(node,names,labels,inventory)
        if parm is None:missing.append(labels[0]);continue
        try:
            if parm.eval()!=value:
                try:parm.set(value,follow_parm_reference=False)
                except TypeError:parm.set(value)
        except getattr(hou,'Error',RuntimeError) as exc:
            missing.append(labels[0]+' ('+str(exc)+')')
    message=('Optional File COP timing controls unavailable: '+', '.join(missing)) if missing else ''
    if node.userData('soulshot.comp_timing_warning')!=message:
        node.setUserData('soulshot.comp_timing_warning',message)
    return not missing


@h.role_scoped
def synchronize(root,shot,fresh=False,legacy_project=None):
    from . import render_pipeline as rp
    from .pipeline import prior_bypass,set_bypass
    project=h._read(root)
    legacy_shot=legacy_project.find_shot(shot.id) if legacy_project is not None else None
    beauty=optional(root,'comp_input:'+shot.id)
    if beauty is None:return
    native=h.tagged(root,'render_native:'+shot.id)
    beauty_picture=h.parameter(native,('picture',))
    legacy_renders=[project.output(shot)]
    if legacy_project is not None and legacy_shot is not None:
        legacy_renders.append(legacy_project.output(legacy_shot))
    if link(beauty,beauty_picture,fresh,tuple(legacy_renders)):
        sequence(beauty,shot)
    output=optional(root,'comp_output:'+shot.id)
    if output is not None:
        rp.dwab(output,('vm_image_exr_compression','image_exr_compression'))
        parm=h.parameter(output,('picture','filename','outputfile','copoutput'),('Output Picture','Output File','File Name'))
        legacy_comps=[project.output(shot,'comp')]
        if legacy_project is not None and legacy_shot is not None:
            legacy_comps.append(legacy_project.output(legacy_shot,'comp'))
        rp.owned(output,parm.name(),project.output(shot,'comp'),fresh,tuple(legacy_comps))
        h.set_range(output,*shot.render_range)
    crypto=optional(root,'crypto:'+shot.id)
    enabled=(crypto is not None and not prior_bypass(crypto) and
             any((p is not None and p.evalAsInt()) for p in (crypto.parm('doprimcrypto'),crypto.parm('domtlcrypto'))))
    reader=optional(root,'comp_crypto_input:'+shot.id)
    selector=optional(root,'comp_crypto:'+shot.id)
    created=[]
    try:
        if enabled and reader is None:
            reader=h.tag(h.node_of(beauty.parent(),('file',),h.slug(shot.name)+'_READ_CRYPTO'),project,'comp_crypto_input:'+shot.id)
            created.append(reader)
            reader.setPosition(beauty.position()+hou.Vector2((4,0)))
            # IDs must remain untransformed and at the file's natural precision.
            linear=optional_control(reader,('linearize',),('Linearize Non-linear Images',))
            if linear is not None:
                try:linear.set(0,follow_parm_reference=False)
                except TypeError:linear.set(0)
            depth=optional_control(reader,labels=('File Raster Depth','Raster Depth'))
            if depth is not None:
                try:rp.choose(depth,('natural','file'),('Natural Depth','Use File Depth'))
                except h.CompatibilityError as exc:reader.setUserData('soulshot.comp_data_warning',str(exc))
            reader.setComment('Cryptomatte EXR data; follows this shot render output/version.')
        if enabled and selector is None:
            selector=h.tag(h.node_of(beauty.parent(),('cryptomatte',),h.slug(shot.name)+'_CRYPTOMATTE'),project,'comp_crypto:'+shot.id)
            created.append(selector)
            selector.setInput(0,reader)
            selector.setPosition(reader.position()+hou.Vector2((0,-2)))
            selector.setComment('Select objects/materials here. Matte output is alpha; beauty processing is preserved.')
        if reader is not None:
            if enabled and crypto is not None:
                crypto_pic=h.parameter(crypto,('cryptopicture',))
                legacy_cryptos=[]
                for old_beauty in legacy_renders:
                    try:legacy_cryptos.append(rp.crypto_picture(old_beauty))
                    except ValueError:pass
                if link(reader,crypto_pic,reader in created,tuple(legacy_cryptos)):sequence(reader,shot)
            set_bypass(reader,not enabled)
        if selector is not None:set_bypass(selector,not enabled)
    except Exception:
        for node in reversed(created):
            try:node.destroy()
            except Exception:pass
        for scope in h._role_scopes.values():
            roles=scope.get('roles')
            if roles:
                for key in [k for k,v in roles.items() if v in created or getattr(v,'destroyed',False)]:
                    roles.pop(key,None)
        h._node_cache.clear()
        raise
