"""Portable, versioned metadata. No executable code or node definitions."""
from dataclasses import asdict, replace
import copy
from pathlib import Path
import json
import os
import tempfile
from .model import Project, Shot, identifier, slug

FORMAT = 'soulshot.config'
MAX_BYTES = 8 * 1024 * 1024


def write(path, value):
    """Atomic replacement: a failed write never truncates the previous config."""
    path = Path(path)
    text = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name+'.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def export_project(path, project):
    project.validate()
    write(path, dict(format=FORMAT, version=1, kind='project', project=asdict(project)))


def export_shots(path, shots):
    if not shots:
        raise ValueError('Select at least one shot.')
    for shot in shots:
        shot.validate()
    write(path, dict(format=FORMAT, version=1, kind='shots', shots=[asdict(s) for s in shots]))


def read(path):
    with Path(path).open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('Config exceeds 8 MiB.')
    data = json.loads(raw.decode('utf-8-sig'))
    if not isinstance(data, dict) or data.get('format') != FORMAT or data.get('version') != 1:
        raise ValueError('Unsupported Soul Shot config format or version.')
    if data.get('kind') == 'project':
        if not isinstance(data.get('project'), dict):
            raise ValueError('Config is missing project data.')
        return Project.from_dict(data['project'])
    if data.get('kind') == 'shots' and isinstance(data.get('shots'), list):
        try:
            shots = [Shot(**s) for s in data['shots']]
        except TypeError as exc:
            raise ValueError(f'Malformed shots config: {exc}') from exc
        for shot in shots:
            shot.validate()
        return shots
    raise ValueError('Expected a project or shots config.')


def import_copies(project, shots):
    """Preflight an entire import. Preserve existing shots; resolve name collisions."""
    names = {s.name.casefold() for s in project.shots}
    keys = {s.key.casefold() for s in project.shots}
    result = []
    for original in shots:
        original.validate()
        name, index = original.name, 1
        while name.casefold() in names or slug(name).casefold() in keys:
            name = original.name + f'_import{index}'
            index += 1
        shot = replace(copy.deepcopy(original), id=identifier(), name=name, key=slug(name),
                       characters=[], inherit={}, obj_camera='')
        names.add(name.casefold())
        keys.add(shot.key.casefold())
        result.append(shot)
    replace(project, shots=project.shots + result).validate()
    return result
