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
            parts = value.split()
            if len(parts) == 2:
                parts.append('1.0')
            elif len(parts) != 3:
                continue
            width, height, aspect = int(parts[0]), int(parts[1]), float(parts[2])
            if width > 0 and height > 0 and math.isfinite(aspect) and aspect > 0:
                entries.append((label, width, height, aspect))
        except (ValueError, TypeError):
            continue
    return entries


def installed():
    global _installed_cache
    import hou
    from pathlib import Path
    try:
        found = hou.findFile('FBres')
    except Exception:
        return []
    if not found:
        return []
    path=Path(found)
    if not path.is_file():
        return []
    stat=path.stat();signature=(str(path),stat.st_mtime_ns,stat.st_size)
    if _installed_cache is None or _installed_cache[0]!=signature:
        _installed_cache=(signature,tuple(parse(path.read_text(encoding='utf-8-sig',errors='replace'))))
    return list(_installed_cache[1])
