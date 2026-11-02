"""Read Houdini's own FBres menu without duplicating its preset list."""
import math
import shlex
_installed_cache=None


def parse(text):
    entries = []
    for line in text.splitlines():
        try:
            tokens = shlex.split(line, comments=True)
            if len(tokens) != 2:
                continue
            value, label = tokens
            if value == '_separator_':
                entries.append(None)
                continue
            width, height, aspect = value.split()
            width, height, aspect = int(width), int(height), float(aspect)
            if width > 0 and height > 0 and math.isfinite(aspect) and aspect > 0:
                entries.append((label, width, height, aspect))
        except (ValueError, TypeError):
            continue
    return entries


def installed():
    global _installed_cache
    import hou
    from pathlib import Path
    path=Path(hou.findFile('FBres'))
    stat=path.stat();signature=(str(path),stat.st_mtime_ns,stat.st_size)
    if _installed_cache is None or _installed_cache[0]!=signature:
        _installed_cache=(signature,tuple(parse(path.read_text(encoding='utf-8-sig'))))
    return list(_installed_cache[1])
