"""Managed USD output identity and Karma defaults and enforced output compression; no stage cooks."""
import json
import re
import hou
from . import houdini as h
FIELDS='soulshot.render_fields'
CRYPTO_EXPRESSION="__import__('soulshot.render_pipeline', fromlist=['crypto_output']).crypto_output(hou.pwd())"

def name(shot):
    value=h.slug(shot.name).replace('-','_')
    return ('_' if value[0].isdigit() else '')+value

def settings_path(shot):return '/Render/SoulShot/settings'
def product_path(shot):return '/Render/Products/Crypto'
def beauty_path(shot):return '/Render/Products/Beauty'

def validate_name(project,shot):
    if any(s.id!=shot.id and name(s).casefold()==name(shot).casefold() for s in project.shots):raise ValueError('This shot name conflicts with another shot USD render path.')

def _set_parm(parm, value):
    try:parm.set(value, follow_parm_reference=False)
    except TypeError:parm.set(value)


def choose(parm,tokens,labels):
    try:
        items=parm.menuItems()
        for token in tokens:
            match=next((i for i,v in enumerate(items) if v.casefold()==token.casefold()),None)
            if match is not None:
                template=parm.parmTemplate()
                if template.type()==hou.parmTemplateType.String:
                    value=items[match]
                elif getattr(template,'menuUseToken',lambda:False)():
                    try:
                        value=int(items[match])
                    except (TypeError,ValueError):
                        value=items[match]
                else:
                    value=match
                if parm.eval()!=value:_set_parm(parm,value)
                return
    except (AttributeError,getattr(hou,'OperationFailed',AttributeError)):pass
    h.set_menu(parm,labels)

def dwab(node, names=('image_exr_compression',)):
    """Output policy: beauty/AOVs and comp use DWAB; crypto is separate ZIP."""
    parm=h.parameter(node,names,('EXR Compression',))
    if parm.evalAsString().casefold()=='dwab':return
    choose(parm,('dwab',),('DWAB','DWAB (lossy)','DWAB (lossy, 256 scanlines)'))


def defaults(node):
    h.parameter(node,('dooutputcs',)).set(1)
    choose(h.parameter(node,('outputcs',)),('ACEScg','ACES - ACEScg'),('ACEScg','ACES - ACEScg'))
    for key,value in (('pathtracedsamples',64),('oracle_minsamples',16),('oracle_variance',.1)):
        h.parameter(node,(key,)).set(value)
    for key,tokens,labels in (
        ('denoiser',('off','none','disabled'),('No Denoiser','None','Disabled','Off')),
        ('image_exr_compression',('dwab',),('DWAB','DWAB (lossy)','DWAB (lossy, 256 scanlines)')),
        ('oracle',('variance',),('Variance',))):choose(h.parameter(node,(key,)),tokens,labels)
    node.setUserData('soulshot.karma_defaults','1')

def upgrade_output_color(node):
    """Explicit Update only: adopt ACEScg for unconfigured old native defaults."""
    enabled=node.parm('dooutputcs');space=node.parm('outputcs')
    if enabled is None or space is None:return False
    if enabled.evalAsInt()!=0 or raw(space).strip():return False
    for parm in (enabled,space):
        if getattr(parm,'keyframes',lambda:())():return False
        if getattr(parm,'getReferencedParm',lambda:parm)()!=parm:return False
    choose(space,('ACEScg','ACES - ACEScg'),('ACEScg','ACES - ACEScg'))
    enabled.set(1)
    return True


def raw(parm):
    try:return parm.rawValue()
    except AttributeError:return parm.evalAsString()

def owned(node,key,value,fresh=False,legacy=()):
    parm=h.parameter(node,(key,));fields=json.loads(node.userData(FIELDS) or '{}');current=raw(parm)
    if fresh or current==fields.get(key) or current==value or current in legacy:
        if current!=value:_set_parm(parm,value)
        fields[key]=value
        encoded=json.dumps(fields)
        if node.userData(FIELDS)!=encoded:node.setUserData(FIELDS,encoded)
        return True
    return False

def observe(root):
    from .graph import optional
    project=h._read(root)
    for shot in project.shots:
        node=optional(root,'render_native:'+shot.id)
        if node is None:continue
        fields=json.loads(node.userData(FIELDS) or '{}')
        pic_parm=node.parm('picture');prim_parm=node.parm('primpath')
        picture=raw(pic_parm) if pic_parm is not None else ''
        prim=raw(prim_parm) if prim_parm is not None else ''
        if pic_parm is not None and 'picture' not in fields and picture==project.output(shot):fields['picture']=picture
        if prim_parm is not None and 'primpath' not in fields and prim in ('/Render/SoulShot/settings',settings_path(shot)):fields['primpath']=prim
        encoded=json.dumps(fields)
        if node.userData(FIELDS)!=encoded:node.setUserData(FIELDS,encoded)

def identity(node,project,shot,fresh=False,legacy_outputs=()):
    validate_name(project,shot)
    dwab(node)
    owned(node,'primpath',settings_path(shot),fresh,('/Render/SoulShot/settings',))
    owned(node,'picture',project.output(shot),fresh,legacy_outputs)
    owned(node,'renderproductsparentprimpath','/Render/Products',fresh)
    owned(node,'rendervarsparentprimpath','/Render/Vars',fresh)

def product_links(settings,old,new):
    parts=[p for p in settings.split('/') if p];lines=['#usda 1.0']
    for depth,part in enumerate(parts):lines.append('    '*depth+'over '+json.dumps(part)+' {')
    indent='    '*len(parts)
    lines.extend((indent+'delete rel products = [<'+old+'>]',indent+'append rel products = [<'+new+'>]'))
    for depth in reversed(range(len(parts))):lines.append('    '*depth+'}')
    return '\n'.join(lines)+'\n'

def _cleanup_created(created):
    for node in reversed(created):
        try:node.destroy()
        except Exception:pass
    for scope in h._role_scopes.values():
        roles=scope.get('roles')
        if roles:
            for key in [k for k,v in roles.items() if v in created or getattr(v,'destroyed',False)]:
                roles.pop(key,None)
    h._node_cache.clear()


def ensure_beauty(root,shot,create=False):
    from .graph import optional
    node=optional(root,'beauty_product:'+shot.id);native=h.tagged(root,'render_native:'+shot.id)
    if node is None and not create:return native
    created=[]
    try:
        if node is None:
            node=h.tag(h.node_of(native.parent(),('restructurescenegraph',),h.slug(shot.name)+'_BEAUTY_PRODUCT'),h.load(root),'beauty_product:'+shot.id)
            created.append(node)
            node.setInput(0,native);node.setPosition(native.position()+hou.Vector2((0,-1.25)))
            choose(h.parameter(node,('op',)),('renameprims','rename'),('Rename Primitives',))
            h.parameter(node,('flatteninput',)).set(1)
            h.parameter(node,('primoldname',)).set('@name')
        parent_parm=native.parm('renderproductsparentprimpath')
        parent=(parent_parm.evalAsString().rstrip('/') if parent_parm is not None else '/Render/Products') or '/Render/Products'
        for key,value in (('primpattern',parent+'/renderproduct'),('primnewname','Beauty')):
            parm=h.parameter(node,(key,))
            if raw(parm)!=value:_set_parm(parm,value)
        links=optional(root,'beauty_links:'+shot.id)
        if links is None:
            consumers=[(n,i) for n in native.parent().children() if n!=node for i,s in enumerate(n.inputs()) if s==node]
            links=h.tag(h.node_of(native.parent(),('inlineusd',),h.slug(shot.name)+'_LINK_BEAUTY'),h.load(root),'beauty_links:'+shot.id)
            created.append(links)
            links.setInput(0,node);links.setPosition(node.position()+hou.Vector2((0,-1.25)))
            for consumer,index in consumers:consumer.setInput(index,links)
        usd_parm=h.parameter(links,('usdsource',))
        if raw(usd_parm)!=LAYER_EXPRESSION:usd_parm.setExpression(LAYER_EXPRESSION,language=hou.exprLanguage.Python)
        return links
    except Exception:
        _cleanup_created(created)
        raise

def crypto_picture(beauty):
    directory,sep,filename=beauty.replace('\\','/').rpartition('/')
    if not filename or filename.lower() in ('ip','md','idisplay'):raise ValueError('Cryptomatte needs a file beauty output.')
    stem=re.sub(r'\.[^./\\]+$','',filename)
    frame=re.search(r'([._-](?:\$(?:\{F\d*\}|F\d*)|%0?\d*d|#+|<frame>|-?\d+))$',stem)
    stem=stem[:frame.start()]+'_crypto'+stem[frame.start():] if frame else stem+'_crypto'
    return (directory+sep if sep else '')+stem+'.exr'

def crypto_output(node):
    root=h.project_root(node);sid=(node.userData(h.ROLE) or '').rsplit(':',1)[-1]
    return crypto_picture(h.parameter(h.tagged(root,'render_native:'+sid),('picture',)).evalAsString())

def crypto(root,shot,node,fresh=False):
    beauty=h.tagged(root,'render_native:'+shot.id)
    legacy=node.parm('renderproducts') is not None and raw(node.parm('renderproducts'))=='%renderproducts(/Render/SoulShot/settings)'
    choose(h.parameter(node,('renderproductmode',)),('create','new','createproduct'),('Create Render Product',))
    rs_parm=h.parameter(node,('rendersettings',));prim_parm=h.parameter(beauty,('primpath',))
    if rs_parm.getReferencedParm()!=prim_parm:
        _set_parm(rs_parm,prim_parm)
    field=h.parameter(node,('renderproductpath',));isdefault=getattr(field,'isAtDefault',lambda:False)()
    owned(node,'renderproductpath',product_path(shot),fresh or (legacy and isdefault))
    picture=h.parameter(node,('cryptopicture',));current=raw(picture);previous=node.userData('soulshot.crypto_expression')
    if fresh or current==previous or current==CRYPTO_EXPRESSION or (legacy and getattr(picture,'isAtDefault',lambda:False)()):
        if current!=CRYPTO_EXPRESSION:picture.setExpression(CRYPTO_EXPRESSION,language=hou.exprLanguage.Python)
        node.setUserData('soulshot.crypto_expression',CRYPTO_EXPRESSION)
    compression=h.parameter(node,('xn__driverparametersOpenEXRcompression_gwbkh','driver:parameters:OpenEXR:compression'),('EXR Compression',))
    choose(compression,('zip',),('ZIP','ZIP (Multi-scanline blocks)','ZIP (16 scanlines)'))

def rop(root,shot):
    node=h.tagged(root,'render:'+shot.id);native=h.tagged(root,'render_native:'+shot.id)
    parm=h.parameter(node,('rendersettings','rendersettingsprim'),('Render Settings','Render Settings Prim'))
    prim_parm=h.parameter(native,('primpath',))
    if parm.getReferencedParm()!=prim_parm:_set_parm(parm,prim_parm)

def link_comp(root,shot,fresh=False,legacy_project=None):
    from .compositor import synchronize
    synchronize(root,shot,fresh,legacy_project=legacy_project)


LAYER_EXPRESSION="__import__('soulshot.render_pipeline',fromlist=['output_layer']).output_layer(hou.pwd(),hou.frame())"

def layer_text(records):
    """Build a single valid USDA tree even when several records share /Render."""
    tree={}
    for path,kind,fields in records:
        parts=[p for p in path.split('/') if p]
        if not parts:continue
        branch=tree
        for part in parts:
            entry=branch.setdefault(part,{'kind':'','fields':[],'children':{}});branch=entry['children']
        entry['kind']=kind or entry['kind'];entry['fields'].extend(fields)
    lines=['#usda 1.0']
    def emit(branch,depth):
        for part,entry in branch.items():
            prefix=('def '+entry['kind']) if entry['kind'] else 'over'
            lines.append('    '*depth+prefix+' '+json.dumps(part)+' {')
            lines.extend('    '*(depth+1)+field for field in entry['fields'])
            emit(entry['children'],depth+1);lines.append('    '*depth+'}')
    emit(tree,0)
    return '\n'.join(lines)+'\n'

def _eval_at(parm,frame):
    if parm is None:return ''
    if frame is not None and hasattr(parm,'evalAsStringAtFrame'):
        return parm.evalAsStringAtFrame(frame)
    return parm.evalAsString()

def _eval_int_at(parm,frame):
    if parm is None:return None
    if frame is not None and hasattr(parm,'evalAsIntAtFrame'):
        return parm.evalAsIntAtFrame(frame)
    return parm.evalAsInt()

def output_layer(node,frame=None):
    from .graph import optional
    from .pipeline import prior_bypass
    root=h.project_root(node);sid=(node.userData(h.ROLE) or '').rsplit(':',1)[-1]
    shot=h._read(root).shot(sid);native=h.tagged(root,'render_native:'+sid)
    parent_parm=native.parm('renderproductsparentprimpath')
    parent=(_eval_at(parent_parm,frame) if parent_parm is not None else '/Render/Products').rstrip('/') or '/Render/Products'
    old=parent+'/renderproduct'
    helper=optional(root,'beauty_product:'+sid)
    new_name=(_eval_at(helper.parm('primnewname'),frame).strip() if helper is not None and helper.parm('primnewname') is not None else '')
    beauty=(parent+'/'+new_name) if new_name else old
    beauty_pic=_eval_at(native.parm('picture'),frame)
    records=[]
    if old!=beauty:
        records.append((_eval_at(native.parm('primpath'),frame) or settings_path(shot),'',['delete rel products = [<'+old+'>]','append rel products = [<'+beauty+'>]']))
    records.append((beauty,'RenderProduct',[
        'token productName = '+json.dumps(beauty_pic),
        'string driver:parameters:OpenEXR:compression = "dwab"',
        'string driver:parameters:husk:OpenEXR:compression = "dwab"']))
    matte=optional(root,'crypto:'+sid)
    if matte is not None and not prior_bypass(matte):
        p_parm=matte.parm('doprimcrypto');m_parm=matte.parm('domtlcrypto')
        toggles_on=True
        if ((p_parm is not None and p_parm.eval() is not None)
                or (m_parm is not None and m_parm.eval() is not None)):
            toggles_on=bool((p_parm is not None and _eval_int_at(p_parm,frame)) or (m_parm is not None and _eval_int_at(m_parm,frame)))
        if toggles_on:
            path=_eval_at(matte.parm('renderproductpath'),frame) or product_path(shot)
            picture=matte.parm('cryptopicture')
            filename=None
            if picture is not None and raw(picture)==CRYPTO_EXPRESSION:
                leaf=beauty_pic.replace('\\','/').rpartition('/')[-1].strip().lower()
                if leaf and leaf not in ('ip','md','idisplay'):
                    try:filename=crypto_picture(beauty_pic)
                    except ValueError:filename=None
            elif picture is not None:
                filename=_eval_at(picture,frame)
            if filename:
                records.append((path,'RenderProduct',[
                    'token productName = '+json.dumps(filename),
                    'string driver:parameters:OpenEXR:compression = "zip"',
                    'string driver:parameters:husk:OpenEXR:compression = "zip"']))
    return layer_text(records)

def finish_links(root,shot,create=False):
    """Keep the managed metadata layer last; splice only this managed node."""
    from .graph import optional
    links=optional(root,'beauty_links:'+shot.id)
    output=h.tagged(root,'settings:'+shot.id)
    created=[]
    try:
        if links is None:
            if not create:return
            links=h.tag(h.node_of(h.network(root),('inlineusd',),h.slug(shot.name)+'_LINK_OUTPUTS'),h.load(root),'beauty_links:'+shot.id)
            created.append(links)
            h.parameter(links,('usdsource',)).setExpression(LAYER_EXPRESSION,language=hou.exprLanguage.Python)
        elif raw(h.parameter(links,('usdsource',)))!=LAYER_EXPRESSION:
            # These are internal generated layers; their job is product linking only.
            h.parameter(links,('usdsource',)).setExpression(LAYER_EXPRESSION,language=hou.exprLanguage.Python)
    except Exception:
        _cleanup_created(created)
        raise
    if output.inputs() and output.inputs()[0]==links:return
    source=links.inputs()[0] if links.inputs() else None
    for node in links.parent().children():
        if node==links:continue
        for index,value in enumerate(node.inputs()):
            if value==links:node.setInput(index,source)
    tail=output.inputs()[0] if output.inputs() else None
    links.setInput(0,tail);output.setInput(0,links)
