"""Keep explicitly supplied Houdini path aliases when a browser returns a file."""
import os
import ntpath
import posixpath
import re
import hou

_VAR_PREFIX_RE = re.compile(r'^(\$(?:\{[A-Za-z_]\w*\}|[A-Za-z_]\w*))(?=/|\\|$)')
_WIN_DRIVE_RE = re.compile(r'^[A-Za-z]:/')
_SET_VAR_RE = re.compile(r'^\s*(?:set\s+-[gs]\s+|setenv\s+)?([A-Za-z_]\w*)\s*=', re.M)
_VALID_VAR_RE = re.compile(r'^[A-Za-z_]\w*$')
_DRIVE_ONLY_RE = re.compile(r'^[A-Za-z]:$')


def _strip_root(normalized, root, windows):
    n_clean = normalized.rstrip('/')
    r_clean = root.rstrip('/')
    if not r_clean:
        return None
    compare = str.casefold if windows else lambda value: value
    n_parts = n_clean.split('/')
    r_parts = r_clean.split('/')
    if len(n_parts) < len(r_parts):
        return None
    if [compare(p) for p in n_parts[:len(r_parts)]] != [compare(p) for p in r_parts]:
        return None
    return '/'.join(n_parts[len(r_parts):])


def preserve_alias(selected, original):
    selected = selected.replace('\\','/')
    match = _VAR_PREFIX_RE.match(original)
    if not match or selected.startswith('$'): return selected
    alias = match[1]
    expanded = hou.expandString(alias).replace('\\','/')
    if not expanded or '$' in expanded or '`' in expanded: return selected
    windows = bool(_WIN_DRIVE_RE.match(expanded) or expanded.startswith('//'))
    module = ntpath if windows else posixpath
    normalized = module.normpath(selected).replace('\\','/')
    root = module.normpath(expanded).replace('\\','/').rstrip('/')
    suffix = _strip_root(normalized, root, windows)
    if suffix is None: return selected
    return alias + '/' + suffix if suffix else alias


_BUILTINS = frozenset(('HIP','JOB','HOME','USERPROFILE','HFS','HH','HSITE',
    'TEMP','TMP','TMPDIR','HOUDINI_TEMP_DIR','HIPFILE','POSE'))
_OS_ENV_DENYLIST = frozenset(('ONEDRIVE','ONEDRIVECOMMERCIAL','ONEDRIVECONSUMER',
    'APPDATA','LOCALAPPDATA','PUBLIC','PROGRAMDATA','PROGRAMFILES','PROGRAMFILES(X86)',
    'COMMONPROGRAMFILES','COMMONPROGRAMFILES(X86)','WINDIR','SYSTEMROOT','HOMEPATH',
    'USERPROFILE','HOME','TEMP','TMP','TMPDIR','HFS','HH','H','HOUDINI_USER_PREF_DIR',
    'HOUDINI_TEMP_DIR','CUDA_PATH',
    'COMSPEC','SOULSHOT_ROOT','SOULSHOT','SOULASSETLIB'))


def variable_roots(exclude=()):
    """Directory aliases available at Save time, including HIP/global variables."""
    excluded = {name.upper() for name in exclude}
    names=set(os.environ)|{'HIP','JOB'}
    # Python caches os.environ; Houdini's putenv/packages can change the native
    # process environment afterwards. Qt reads a fresh, read-only snapshot.
    try:
        from PySide6.QtCore import QProcessEnvironment
        names.update(QProcessEnvironment.systemEnvironment().keys())
    except ImportError:pass
    # HScript globals can be stored in the HIP without appearing in os.environ.
    command=getattr(hou,'hscript',None)
    if command is not None:
        for name_command in ('set','setenv'):
            try:listing=command(name_command)[0]
            except Exception:continue
            if isinstance(listing,str):
                names.update(_SET_VAR_RE.findall(listing))
    roots=[]
    for name in names:
        if not _VALID_VAR_RE.match(name) or name.upper() in _OS_ENV_DENYLIST or name.upper() in excluded:continue
        try:value=hou.expandString('$'+name)
        except Exception:value=os.environ.get(name,'')
        if not isinstance(value,str) or not value or any(c in value for c in '$`;\r\n'):continue
        value=value.replace('\\','/')
        windows=bool(_WIN_DRIVE_RE.match(value) or value.startswith('//'))
        if not windows and not value.startswith('/'):continue
        if not windows and ':' in value:continue # search path lists are not roots
        module=ntpath if windows else posixpath
        value=module.normpath(value).replace('\\','/').rstrip('/')
        if value in ('','/') or _DRIVE_ONLY_RE.match(value):continue
        # Longest prefix first; custom project aliases win ties against builtins.
        roots.append((name,value,windows))
    return sorted(roots,key=lambda row:(-len(row[1]),row[0] in _BUILTINS,row[0]))


def automatic_alias(path,roots=None):
    """Replace only a full leading directory prefix; preserve authored expressions."""
    if not path or path.startswith('$') or '`' in path:return path
    selected=path.replace('\\','/')
    for name,root,windows in variable_roots() if roots is None else roots:
        module=ntpath if windows else posixpath
        normalized=module.normpath(selected).replace('\\','/')
        suffix=_strip_root(normalized,root,windows)
        if suffix is None:continue
        return '$'+name+'/'+suffix if suffix else '$'+name
    return path
