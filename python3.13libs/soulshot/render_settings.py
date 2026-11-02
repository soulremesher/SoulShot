import hou
from . import houdini as h

@h.construction
def copy_render_settings(root,source_id,target_id):
    """Explicit one-time native parameter copy, retaining destination identity."""
    from .settings_houdini import adopt
    project=adopt(root,[source_id,target_id])
    source=h.tagged(root,'render_native:'+source_id)
    target=h.tagged(root,'render_native:'+target_id)
    with hou.undos.group('Copy shot render settings'):
        for parm in source.parms():
            name=parm.name().lower()
            if any(token in name for token in ('path','picture','filename','productname','camera','resolution','pixelaspect')):
                continue
            if parm.parmTemplate().type()==hou.parmTemplateType.String and not parm.parmTemplate().menuItems():
                continue
            other=target.parm(parm.name())
            if other is not None and not other.isLocked():
                other.setFromParm(parm)
        target_shot=project.shot(target_id);source_shot=project.shot(source_id)
        eligible={'karma.engine','karma.samples','karma.min_samples','karma.variance_threshold',
                  'karma.denoise','karma.denoiser','crypto.primitives','crypto.materials'}
        eligible.update(k for k in target_shot.overrides.keys() | source_shot.overrides.keys() if k.startswith('aovs.'))
        for key in eligible:
            if key in source_shot.overrides:target_shot.overrides[key]=source_shot.overrides[key]
            else:target_shot.overrides.pop(key,None)
        h.save(root,project)
        h.configure_native_settings(target,project,project.shot(target_id))
        from . import aovs
        aovs.sync_shot(root,h.load(root).shot(target_id))
    h.notify()
