"""On-demand path inspection; no LOP cooks or external layer writes."""
import traceback
import glob
import os
import re
from dataclasses import dataclass,replace
from pathlib import Path
import hou

_FORMAT_SPEC_RE = re.compile(r'%0?\d*d')
_HASH_SPEC_RE = re.compile(r'#+')
_FRAME_SPEC_RE = re.compile(r'\$(?:\{(?:F\d*|FF|SF|N)\}|(?:FF|F\d*|SF|N)(?![A-Za-z0-9_]))')
_ABS_PATH_RE = re.compile(r'^(?:[A-Za-z]:[/\\]|[/\\]{2}[^/\\]+[/\\]|/(?!/))')
_ASSET_FIELD_RE = re.compile(r'file|asset|texture|map|cache')

@dataclass
class Asset:
    name:str
    original:str
    resolved:str
    status:str
    source:str
    kind:str
    parm:object=None
    editable:bool=False
    reason:str=''

def availability(path):
    if not path or '$' in path or '`' in path:return 'Unresolved'
    if path.startswith(('op:','opdef:','oplib:','temp:')):return 'Internal'
    lower_path=path.lower()
    if '.usdz[' in lower_path:
        pkg=path[:lower_path.find('.usdz[')+5]
        return 'Package asset' if os.path.isfile(pkg) else 'Missing package'
    if '://' in path:return 'Resolver asset'
    has_udim='<udim>' in lower_path
    has_fmt=bool(_FORMAT_SPEC_RE.search(path))
    has_hash=bool(_HASH_SPEC_RE.search(path))
    has_wild='*' in path or '?' in path
    if has_udim or has_fmt or has_hash or has_wild:
        pattern=glob.escape(path)
        pattern=re.sub(r'<udim>', '[0-9][0-9][0-9][0-9]', pattern, flags=re.IGNORECASE)
        pattern=_FORMAT_SPEC_RE.sub('*',pattern);pattern=_HASH_SPEC_RE.sub('*',pattern)
        if has_wild:
            pattern=pattern.replace('[*]','*').replace('[?]','?')
        return 'Pattern matches' if next(glob.iglob(pattern),None) else 'Missing pattern'
    return 'Available' if os.path.isfile(path) else 'Missing'

def writable(parm):
    try:
        if getattr(parm,'isLocked',lambda:False)():return False,'Locked parameter'
    except AttributeError:pass
    except Exception as exc:return False,str(exc)
    try:
        node=parm.node()
        if getattr(node,'isInsideLockedHDA',lambda:False)():return False,'Inside a locked asset'
    except AttributeError:pass
    except Exception as exc:return False,str(exc)
    try:
        if getattr(parm,'keyframes',lambda:())():return False,'Expression or animated parameter; edit in Houdini'
    except AttributeError:pass
    except Exception as exc:return False,str(exc)
    try:
        if getattr(parm,'getReferencedParm',lambda:parm)()!=parm:return False,'Parameter reference; edit its source'
    except AttributeError:pass
    except Exception as exc:return False,str(exc)
    try:
        if getattr(parm,'isDisabled',lambda:False)():return False,'Disabled parameter'
    except AttributeError:pass
    except Exception as exc:return False,str(exc)
    return True,''

# Only authored, machine-specific file inputs belong in this repair inventory.
# The resolved path is deliberately not used: $HIP/$JOB aliases are portable.
_ASSET_EXTENSIONS = frozenset(('usd usda usdc usdz abc bgeo bgeo.sc bgeo.gz geo geo.sc geo.gz '
    'obj fbx gltf glb ply stl vdb nvdb vdb.gz sim pc pcd ptex tex rat tx mtlx ocio '
    'exr hdr pic picnc png jpg jpeg tif tiff tga bmp sgi dds psd ies '
    'vpic mp4 mov avi wav aiff aif mp3 ogg bclip bclip.sc clip').split())
_INTERNAL = ('op:', 'opdef:', 'oplib:', 'temp:', 'http:', 'https:')
_ASSET_SUFFIXES=tuple('.'+ext for ext in _ASSET_EXTENSIONS)

def absolute_asset_path(raw):
    """Literal absolute path; never turn an alias/expression into a warning."""
    if not raw or raw != raw.strip() or '`' in raw:return False
    # Frame counters do not make a hardcoded drive/share path portable.
    without_frames=_FRAME_SPEC_RE.sub('',raw)
    if '$' in without_frames:return False
    if raw.lower().startswith(_INTERNAL):return False
    return bool(_ABS_PATH_RE.match(raw))

def production_input(parm,raw):
    if not absolute_asset_path(raw):return False
    node=parm.node()
    if node.isInsideLockedHDA():return False
    template=parm.parmTemplate();tags=template.tags()
    mode=tags.get('filechooser_mode','').lower()
    node_type=node.type().name().lower()
    cache_input='filecache' in node_type or 'file_cache' in node_type
    if mode=='write' and not cache_input:return False
    name=parm.name().lower()
    # Native file pickers can also represent directories and executable/scripts.
    if tags.get('filechooser_pattern','').lower() in ('*.py','*.cmd','*.exe','*.bat'):
        return False
    lower_raw=raw.lower()
    usdz_idx=lower_raw.find('.usdz[')
    lower=lower_raw[:usdz_idx+5] if usdz_idx>=0 else lower_raw
    asset_suffix=lower.endswith(_ASSET_SUFFIXES)
    try:
        file_picker=template.stringType()==hou.stringParmType.FileReference
    except (AttributeError,TypeError):file_picker=False
    asset_field=file_picker or mode in ('read','readwrite') or tags.get('usdvaluetype')=='asset' or 'chooser_file' in tags.get('script_action_icon','') or bool(_ASSET_FIELD_RE.search(name))
    if not asset_field or (not asset_suffix and not file_picker):return False
    # Reject file outputs even for operators without filechooser_mode metadata.
    if name in ('picture','vm_picture','outputimage','outputpicture','outputfile',
                'outputfilepath','sopoutput','soho_diskfile','filenameout','copoutput','lopoutput','cryptopicture'):
        return False
    if any(word in name for word in ('directory','folder','icon','script','command')):
        return False
    return asset_suffix or mode in ('read','readwrite')


def file_template_names(templates):
    """Include file pickers with arbitrary names, without scanning every parm."""
    for template in templates:
        if hasattr(template,'parmTemplates'):
            yield from file_template_names(template.parmTemplates())
        elif template.type()==hou.parmTemplateType.String:
            tags=template.tags()
            if (template.stringType()==hou.stringParmType.FileReference or
                tags.get('usdvaluetype')=='asset' or
                tags.get('filechooser_mode') in ('read','readwrite') or
                'chooser_file' in tags.get('script_action_icon','')):
                yield template.name().replace('#','*')


def collect_iter(cancelled=lambda:False):
    """Yield one candidate at a time on the main thread; no scene cooks or I/O.

    Node globbing filters thousands of irrelevant Karma properties in native code.
    The caller may yield to Qt between items, keeping large scenes responsive.
    """
    scene=hou.node('/')
    if scene is None:return
    patterns={}
    # Iterative DFS yields per node immediately instead of materializing allSubChildren upfront.
    pending = list(reversed(scene.children())) if hasattr(scene, 'children') else list(scene.allSubChildren(recurse_in_locked_nodes=False))
    while pending:
        if cancelled():return
        node = pending.pop()
        try:
            if node.isInsideLockedHDA():continue
            if not getattr(node, 'isLockedHDA', lambda: False)() and hasattr(node, 'children'):
                kids = node.children()
                if kids:
                    pending.extend(reversed(kids))
            # Match labels too: custom file pickers need not be named 'file'.
            node_type=node.type()
            if node_type not in patterns:
                try:patterns[node_type]='*file* *asset* *texture* *map* *cache* '+' '.join(file_template_names(node_type.parmTemplates()))
                except AttributeError:patterns[node_type]='*file* *asset* *texture* *map* *cache* '
            pattern=patterns[node_type]
            parms=list(node.globParms(pattern,ignore_case=True,search_label=True))
            seen=set(parms)
            try:spares=node.spareParms()
            except AttributeError:spares=()
            for parm in spares:
                if parm not in seen:parms.append(parm);seen.add(parm)
        except hou.Error:
            continue

        for parm in parms:
            if cancelled():return
            try:
                if parm.parmTemplate().type()!=hou.parmTemplateType.String:continue
                try:raw=parm.unexpandedString()
                except hou.Error:continue
                if not production_input(parm,raw):continue
                editable,reason=writable(parm)
                try:resolved=parm.evalAsString()
                except hou.Error:resolved=''
                yield Asset(Path(raw.replace('\\','/')).name,raw,resolved,'Pending',
                            parm.path(),'Houdini parameter',parm,editable,reason)
            except hou.Error:
                # A node can be removed while a chunked scan is in progress.
                continue
        yield None  # give Qt a chance even when this node has no eligible files


def collect():
    return [row for row in collect_iter() if row is not None]


def inspect(rows,cancelled=lambda:False):
    checked=[];statuses={}
    for row in rows:
        if cancelled():return [],[]
        if row.status=='Pending':
            if row.resolved not in statuses:statuses[row.resolved]=availability(row.resolved)
            checked.append(replace(row,status=statuses[row.resolved]))
        else:checked.append(row)
    # Linked Assets is an operator-input inventory, not a recursive USD browser.
    # Do not open external layers or expand their entire asset dependency graphs.
    return checked,[]

def external(rows,cancelled=lambda:False):
    try:from pxr import Sdf,Ar
    except ImportError:return [],['USD dependency inspection is unavailable in this runtime.']
    owners={}
    for row in rows:
        if row.status in ('Output','Unresolved','Internal'):continue
        if Path(row.resolved).suffix.lower() in ('.usd','.usda','.usdc','.usdz'):owners.setdefault(row.resolved,set()).add(row.source)
    queue=[(path,frozenset(sources)) for path,sources in owners.items()];seen=set();avail_cache={};result=[];warnings=[]
    while queue and not cancelled():
        path,sources=queue.pop()
        if path in seen:continue
        seen.add(path)
        if path not in avail_cache:avail_cache[path]=availability(path)
        if avail_cache[path] not in ('Available','Resolver asset','Package asset'):continue
        try:
            layer=Sdf.Layer.FindOrOpen(path)
            if layer is None:continue
            refs=set(layer.GetCompositionAssetDependencies())
            def assets(value):
                if isinstance(value,Sdf.AssetPath):
                    if value.path:refs.add(value.path)
                elif isinstance(value,dict):
                    for v in value.values():assets(v)
                elif isinstance(value,(tuple,list)) or type(value).__name__=='AssetPathArray':
                    for v in value:assets(v)
            def visit(attr_path):
                if cancelled():return
                attr=layer.GetAttributeAtPath(attr_path)
                if attr is None or attr.typeName not in (Sdf.ValueTypeNames.Asset,Sdf.ValueTypeNames.AssetArray):return
                assets(attr.default)
                for t in layer.ListTimeSamplesForPath(attr_path):
                    if cancelled():return
                    assets(layer.QueryTimeSample(attr_path,t))
            layer.Traverse(Sdf.Path.absoluteRootPath,visit)
            for raw in sorted(refs):
                if cancelled():break
                try:
                    anchored=Sdf.ComputeAssetPathRelativeToLayer(layer,raw)
                    resolved=str(Ar.GetResolver().Resolve(anchored)) or anchored
                    if resolved not in avail_cache:avail_cache[resolved]=availability(resolved)
                    result.append(Asset(Path(raw.replace('\\','/')).name,raw,resolved,avail_cache[resolved],path+' | via '+', '.join(sorted(sources)),'USD layer',reason='Authored inside an external USD layer; read-only'))
                    if Path(resolved).suffix.lower() in ('.usd','.usda','.usdc','.usdz'):queue.append((resolved,sources))
                except Exception as exc:
                    traceback.print_exc()
                    detail=path+' | asset '+repr(raw)+': '+str(exc);warnings.append(detail)
                    result.append(Asset(Path(raw).name,raw,'','Scan error',path,'USD layer',reason=detail))
        except Exception as exc:
            traceback.print_exc();warnings.append(path+': '+str(exc))
    return result,warnings

def preview(rows,old,new):
    if not old:raise ValueError('Enter a non-empty path prefix.')
    return [(r,new+r.original[len(old):]) for r in rows if r.editable and r.original.startswith(old)]

def apply(changes):
    changes=list(changes);paths=set()
    for row,value in changes:
        if not row.editable or row.parm is None:raise ValueError('This dependency is read-only.')
        if not isinstance(value,str) or any(c in value for c in '\r\n\x00'):raise ValueError('Invalid asset path.')
        if row.parm.path() in paths:raise ValueError('Duplicate parameter in replacement plan.')
        paths.add(row.parm.path());allowed,reason=writable(row.parm)
        if not allowed:raise ValueError(reason)
        if row.parm.unexpandedString()!=row.original:raise ValueError('The path changed since this preview. Refresh Linked Assets.')
    from . import houdini as h,characters
    roots=h.projects();saved={r:r.userData(h.DATA) for r in roots};done=[]
    with hou.undos.group('Soul Shot asset paths'):
        try:
            for row,value in changes:
                row.parm.set(value,follow_parm_reference=False)
                done.append(row)
                for root in roots:
                    if row.parm.node().userData(h.OWNER)==h._read(root).id:characters.path_edited(root,row.parm.node(),value)
        except Exception:
            for row in reversed(done):
                try:row.parm.set(row.original,follow_parm_reference=False)
                except Exception:pass
            for root,data in saved.items():
                try:root.setUserData(h.DATA,data)
                except Exception:pass
            raise
    h.notify()
