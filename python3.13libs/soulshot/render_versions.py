"""Submit-time render versions: finish the latest sequence before advancing.

Only metadata and output strings change; no stage cooks, file moves or deletes.
"""
from dataclasses import dataclass,field
from pathlib import Path
import json
import os
import re
import hou
from . import houdini as h,render_pipeline as rp

VERSION=re.compile(r"[\\/]v([0-9]+)(?=[\\/])",re.IGNORECASE)
_VERSION_DIR_RE=re.compile(r'^v([0-9]+)$',re.IGNORECASE)

def expand(pattern,frame):
    text=getattr(hou,'text',None)
    fn=getattr(text,'expandStringAtFrame',None) or getattr(hou,'expandStringAtFrame',None)
    if fn is not None:return fn(pattern,frame)
    fallback=getattr(hou,'expandString',None)
    if fallback is not None:
        expanded=re.sub(r'\$F(\d*)',lambda m:f'-{abs(int(frame)):0{int(m[1] or "0")}d}' if frame<0 and m[1] else str(int(frame)).zfill(int(m[1] or '0')),pattern)
        return fallback(expanded)
    return hou.expandStringAtFrame(pattern,frame)

def version_path(pattern,number):
    matches=list(VERSION.finditer(pattern))
    if not matches:
        raise ValueError('Automatic render versioning needs a v001-style directory in the output path: '+pattern)
    match=matches[-1]
    return pattern[:match.start(1)]+str(number).zfill(max(3,len(match[1])))+pattern[match.end(1):]

def version_location(pattern,frame):
    matches=list(VERSION.finditer(pattern))
    if not matches:
        raise ValueError('Automatic render versioning needs a v001-style directory in the output path: '+pattern)
    match=matches[-1]
    prefix=pattern[:match.start()]
    if not prefix:
        parent_text=pattern[match.start()]
    else:
        parent_text=expand(prefix,frame)
        if not parent_text:
            raise ValueError('Output folder prefix expands to an empty path: '+pattern)
    parent=Path(parent_text)
    version=int(match[1])
    if version<1:
        raise ValueError('Render versions start at v001: '+pattern)
    return parent,version

def latest_version(parent,current):
    try:
        with os.scandir(parent) as entries:
            for entry in entries:
                match=_VERSION_DIR_RE.match(entry.name)
                try:
                    if match and entry.is_dir():current=max(current,int(match[1]))
                except OSError:continue
    except OSError:pass
    return current

def complete(patterns,frames):
    """Require nonempty regular files for every frame/product; scan each folder once."""
    if frames[1]<frames[0]:return False
    directories={}
    for frame in range(frames[0],frames[1]+1):
        for pattern in patterns:
            path=Path(expand(pattern,frame))
            if path.parent not in directories:
                try:
                    with os.scandir(path.parent) as entries:
                        directories[path.parent]={os.path.normcase(entry.name):entry for entry in entries}
                except OSError:return False
            entry=directories[path.parent].get(os.path.normcase(path.name))
            if entry is None:return False
            try:
                if not entry.is_file() or entry.stat().st_size==0:return False
            except OSError:return False
    return True

def literal(parm):
    if getattr(parm,'keyframes',lambda:())():
        raise ValueError(parm.path()+': animated or expression-based output preserved. Use a variable-based file path with a v001 directory for automatic versioning.')
    referenced=getattr(parm,'getReferencedParm',lambda:parm)()
    if referenced!=parm:
        raise ValueError(parm.path()+': referenced output preserved. Automatic versioning cannot safely rewrite this parameter reference.')
    return rp.raw(parm)

@dataclass
class Plan:
    root: object
    project: object
    original: str
    parameters: list=field(default_factory=list)
    metadata: list=field(default_factory=list)
    changed: bool=False
    started: bool=False
    applied_parameters: list=field(default_factory=list)
    applied_metadata: list=field(default_factory=list)

    def apply(self):
        if not self.changed:return
        if self.root.userData(h.DATA)!=self.original:
            raise ValueError('Shot data changed while preparing output versions. Submit again.')
        self.started=True
        try:
            for parm,old,new in self.parameters:
                if old!=new:
                    parm.set(new,follow_parm_reference=False)
                    self.applied_parameters.append((parm,old,new))
            for node,key,old,new in self.metadata:
                if old!=new:
                    node.setUserData(key,new)
                    self.applied_metadata.append((node,key,old,new))
            h.save(self.root,self.project)
        except Exception:
            self.rollback();raise

    def rollback(self):
        if not self.started:return
        errors=[]
        for parm,old,new in reversed(self.applied_parameters):
            try:parm.set(old,follow_parm_reference=False)
            except Exception as exc:
                try:label=parm.path()
                except Exception:label='<deleted parameter>'
                errors.append(label+': '+str(exc))
        for node,key,old,new in reversed(self.applied_metadata):
            try:
                if old is None:node.destroyUserData(key)
                else:node.setUserData(key,old)
            except Exception as exc:
                try:label=node.path()
                except Exception:label='<deleted node>'
                errors.append(label+': '+str(exc))
        self.root.setUserData(h.DATA,self.original)
        self.applied_parameters.clear();self.applied_metadata.clear();self.started=False
        if errors:raise RuntimeError('Could not fully restore output versions: '+'; '.join(errors))


def plan(root,ids):
    """Read disk state without allocating directories or modifying any nodes."""
    from .graph import optional
    from .pipeline import prior_bypass
    selected_ids=set(ids)
    project=h.load(root);result=Plan(root,project,root.userData(h.DATA))
    for shot in project.shots:
        if shot.id not in selected_ids or not shot.render_enabled:continue
        native=h.tagged(root,'render_native:'+shot.id);picture=h.parameter(native,('picture',))
        beauty=literal(picture)
        managed_beauty=beauty==project.output(shot)
        parent,current=version_location(beauty,shot.start)
        current=latest_version(parent,current)
        patterns=[version_path(beauty,current)]
        crypto=optional(root,'crypto:'+shot.id)
        crypto_parm=None;crypto_raw=None
        if crypto is not None and not prior_bypass(crypto):
            crypto_parm=h.parameter(crypto,('cryptopicture',));crypto_raw=rp.raw(crypto_parm)
            if crypto_raw==rp.CRYPTO_EXPRESSION:
                patterns.append(rp.crypto_picture(patterns[0]))
            else:
                crypto_raw=literal(crypto_parm)
                crypto_parent,crypto_version=version_location(crypto_raw,shot.start)
                current=max(current,latest_version(crypto_parent,crypto_version))
                patterns[0]=version_path(beauty,current)
                patterns.append(version_path(crypto_raw,current))
        full=shot.full_range;rr=shot.render_range
        check_range=(min(full[0],rr[0]),max(full[1],rr[1]))
        number=current+1 if complete(patterns,check_range) else current
        new=version_path(beauty,number)
        result.parameters.append((picture,beauty,new))
        if managed_beauty:
            fields=json.loads(native.userData(rp.FIELDS) or '{}');fields['picture']=new
            result.metadata.append((native,rp.FIELDS,native.userData(rp.FIELDS),json.dumps(fields)))
        if crypto_parm is not None and crypto_raw!=rp.CRYPTO_EXPRESSION:
            result.parameters.append((crypto_parm,crypto_raw,version_path(crypto_raw,number)))
        # Managed comp outputs follow their source render version. Artist-custom
        # comp paths stay untouched; its input reference follows beauty directly.
        output=optional(root,'comp_output:'+shot.id)
        if output is not None:
            comp=h.parameter(output,('picture','filename','outputfile'),('Output Picture','Output File','File Name'))
            old_comp=rp.raw(comp)
            if old_comp==project.output(shot,'comp'):
                shot.comp_version=number
                new_comp=project.output(shot,'comp')
                result.parameters.append((comp,old_comp,new_comp))
                fields=json.loads(output.userData(rp.FIELDS) or '{}');fields[comp.name()]=new_comp
                result.metadata.append((output,rp.FIELDS,output.userData(rp.FIELDS),json.dumps(fields)))
        shot.render_version=number
        result.changed=True
    project.validate()
    return result
