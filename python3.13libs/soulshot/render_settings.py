import hou
from . import houdini as h

_NON_VALUE_TEMPLATE_NAMES=('Button','Folder','FolderSet','Label','Separator','Data')
_SKIP_EXACT_NAMES = frozenset({
    'primpath', 'renderproductsparentprimpath', 'rendervarsparentprimpath',
    'picture', 'filename', 'outputfile', 'productname', 'camera',
    'resolution', 'resolutionx', 'resolutiony', 'pixelaspectratio',
})


def _is_non_value(parm):
    template=parm.parmTemplate()
    t=template.type() if hasattr(template,'type') else None
    types=getattr(hou,'parmTemplateType',None)
    if types is None or t is None:return False
    return any(t==getattr(types,name,None) for name in _NON_VALUE_TEMPLATE_NAMES if hasattr(types,name))


@h.construction
def copy_render_settings(root,source_id,target_id):
    """Explicit one-time native parameter copy, retaining destination identity."""
    if source_id == target_id:
        return
    from . import batch, aovs, preview
    from .graph import optional
    from .settings import resolve_shot_settings
    from .settings_houdini import adopt,transaction
    tops=optional(root,'topnet')
    if tops is not None:batch.assert_idle(tops)
    project=adopt(root,[source_id,target_id])
    source=h.tagged(root,'render_native:'+source_id)
    target=h.tagged(root,'render_native:'+target_id)
    had_crypto=optional(root,'crypto:'+target_id) is not None
    with hou.undos.group('Copy shot render settings'),transaction(root,[target_id]):
        for parm in source.parms():
            name=parm.name().lower()
            if name in _SKIP_EXACT_NAMES or name.endswith(('primpath','filepath','filename','picture','productname')):
                continue
            if _is_non_value(parm):
                continue
            template=parm.parmTemplate()
            if template.type()==hou.parmTemplateType.String and not getattr(template,'menuItems',lambda:())():
                continue
            other=target.parm(parm.name())
            if other is not None and not getattr(other,'isLocked',lambda:False)():
                try:other.setFromParm(parm)
                except getattr(hou,'Error',RuntimeError):pass
        target_shot=project.shot(target_id);source_shot=project.shot(source_id)
        eligible={'karma.engine','karma.samples','karma.min_samples','karma.variance_threshold',
                  'karma.denoise','karma.denoiser','crypto.primitives','crypto.materials'}
        eligible.update(k for k in target_shot.overrides.keys() | source_shot.overrides.keys() if k.startswith('aovs.'))
        for key in eligible:
            if key in source_shot.overrides:target_shot.overrides[key]=source_shot.overrides[key]
            else:target_shot.overrides.pop(key,None)
        target_shot.cryptomatte=any(resolve_shot_settings(project,target_shot)['crypto'].values())
        h.save(root,project)
        saved_shot=h.load(root).shot(target_id)
        h.configure_native_settings(target,project,saved_shot)
        aovs.sync_shot(root,saved_shot)
        render=optional(root,'render:'+target_id)
        if render is not None:
            renderer=h.parameter(render,('renderer',))
            value='BRAY_HdKarmaXPU' if resolve_shot_settings(project,saved_shot)['karma']['engine']=='xpu' else 'BRAY_HdKarma'
            if renderer.evalAsString()!=value:renderer.set(value)
        preview.ensure(root,saved_shot)
        if (optional(root,'crypto:'+target_id) is not None) != had_crypto:
            h.organize(root)
    h.notify()
