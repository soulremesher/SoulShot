"""Serializable project data; deliberately independent of Houdini and Qt."""
from dataclasses import dataclass, field, fields, asdict
import json
import re
import uuid
import math


def validate_types(value, strings, integers, booleans=()):
    for name in strings:
        item = getattr(value, name)
        if not isinstance(item, str) or bool(_CONTROL_CHAR_RE.search(item)):
            raise ValueError(f"{name} must be text without control characters.")
    for name in integers:
        if type(getattr(value, name)) is not int:
            raise ValueError(f"{name} must be an integer.")
    for name in booleans:
        if type(getattr(value, name)) is not bool:
            raise ValueError(f"{name} must be true or false.")


_CONTROL_CHAR_RE = re.compile(r'[\x00-\x08\x0b-\x1f]')
_SINGLE_LINE_CTRL_RE = re.compile(r'[\x00-\x1f]')
_NON_WORD_RE = re.compile(r'[^a-zA-Z0-9_-]+')
_RESERVED_NAMES = frozenset({'CON', 'PRN', 'AUX', 'NUL', *[f'COM{i}' for i in range(1,10)], *[f'LPT{i}' for i in range(1,10)]})
_ID_RE = re.compile(r'^[a-f0-9]{12}$')
_KEY_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
_SHOT_NAME_RE = re.compile(r'^Shot_(\d+)(?:_([A-Za-z]+))?$', re.IGNORECASE)
_SHOT_PREFIX_RE = re.compile(r'^Shot_(\d+)(?:_|$)', re.IGNORECASE)


def identifier():
    return uuid.uuid4().hex[:12]


def slug(value):
    value = _NON_WORD_RE.sub('_', value.strip()).strip('_')
    if not value or value in {'.', '..'} or not any(ch.isalnum() for ch in value):
        raise ValueError('Use a name containing at least one letter or number.')
    if value.upper() in _RESERVED_NAMES:
        value = 'shot_' + value
    return value


def node_slug(value):
    """Houdini-safe node name segment (hyphens are disallowed in node names)."""
    return slug(value).replace('-', '_')


def validate_inheritance_cycles(by_id):
    """Validate section-scoped shot inheritance without false cross-section cycles."""
    visiting = set()
    done = set()

    def visit(sid, section):
        state = (sid, section)
        if state in visiting:
            raise ValueError('Shot inheritance cannot contain a cycle.')
        if state in done:
            return
        visiting.add(state)
        source = by_id[sid].inherit.get(section)
        if source is not None:
            if source not in by_id:
                raise ValueError('The inherited source shot no longer exists.')
            visit(source, section)
        visiting.remove(state)
        done.add(state)

    for sid, shot in by_id.items():
        for section, source in shot.inherit.items():
            if section not in ('layout', 'shading', 'lighting'):
                raise ValueError('Invalid inheritance source or section.')
            if source not in by_id:
                raise ValueError('Invalid inheritance source or section.')
            visit(sid, section)


@dataclass
class Shot:
    name: str = "Shot_01_A"
    id: str = field(default_factory=identifier)
    key: str = ""
    start: int = 1001
    duration: int = 100
    render_start: int | None = None
    render_end: int | None = None
    camera: str = ""
    obj_camera: str = ""
    autofocus: bool = False
    sections_enabled: dict = field(default_factory=dict)
    characters: list = field(default_factory=list)
    description: str = ""
    handles_before: int = 0
    handles_after: int = 0
    width: int = 0
    height: int = 0
    pixel_aspect: float = 0.0
    render_enabled: bool = True
    comp_enabled: bool = False
    preview_enabled: bool = True
    cryptomatte: bool = False
    overrides: dict = field(default_factory=dict)
    inherit: dict = field(default_factory=dict)
    render_version: int = 1
    comp_version: int = 1
    status: str = "Pending"

    def __post_init__(self):
        if not self.key:
            self.key = slug(self.name)

    @property
    def end(self):
        return self.start + self.duration - 1

    @property
    def full_range(self):
        return self.start - self.handles_before, self.end + self.handles_after

    @property
    def render_range(self):
        if self.render_start is None and self.render_end is None:
            return self.full_range
        return self.render_start, self.render_end

    def validate(self):
        validate_types(self, ('name','id','key','camera','obj_camera','description','status'),
                       ('start','duration','handles_before','handles_after','width','height',
                        'render_version','comp_version'), ('render_enabled','comp_enabled','preview_enabled','cryptomatte','autofocus'))
        for field_name in ('name', 'status', 'camera', 'obj_camera'):
            if _SINGLE_LINE_CTRL_RE.search(getattr(self, field_name)):
                raise ValueError(f'{field_name} cannot contain newlines or control characters.')
        if not isinstance(self.characters,list) or any(not isinstance(v,str) for v in self.characters) or len(set(self.characters))!=len(self.characters):
            raise ValueError('Invalid character assignments.')
        from .pipeline import KEYS
        if (not isinstance(self.sections_enabled,dict) or any(k not in KEYS or type(v) is not bool
                for k,v in self.sections_enabled.items())):
            raise ValueError('Invalid pipeline section switches.')
        if not isinstance(self.inherit,dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in self.inherit.items()):
            raise ValueError('Invalid inheritance links.')
        from .settings import validate_overrides
        validate_overrides(self.overrides)
        slug(self.name)
        if not _ID_RE.match(self.id):
            raise ValueError("Invalid internal shot ID.")
        if slug(self.key) != self.key:
            raise ValueError("Invalid shot output key.")
        if (self.render_start is None) != (self.render_end is None):
            raise ValueError('Set both render range endpoints, or use the full shot range.')
        if self.render_start is not None:
            if type(self.render_start) is not int or type(self.render_end) is not int:
                raise ValueError('Render range endpoints must be integers.')
            if self.render_end < self.render_start:
                raise ValueError('Render end must be greater than or equal to render start.')
        if self.duration < 1:
            raise ValueError("Duration must be at least one frame.")
        if min(self.handles_before, self.handles_after) < 0:
            raise ValueError("Handles cannot be negative.")
        if bool(self.width) != bool(self.height) or min(self.width, self.height) < 0:
            raise ValueError("Set both resolution dimensions, or both to zero to inherit.")
        if (type(self.pixel_aspect) not in (int,float) or not math.isfinite(self.pixel_aspect)
                or self.pixel_aspect < 0):
            raise ValueError('Shot pixel aspect must be zero (inherit) or a positive finite number.')
        if min(self.render_version, self.comp_version) < 1:
            raise ValueError("Versions start at 1.")
        if self.camera and (not self.camera.startswith("/") or " " in self.camera):
            raise ValueError("Camera must be an absolute USD prim path, e.g. /cameras/main.")
        if self.obj_camera and (not self.obj_camera.startswith('/obj/') or any(c.isspace() for c in self.obj_camera)):
            raise ValueError('OBJ camera must be an absolute camera node path under /obj.')


@dataclass
class Character:
    name: str
    path: str
    id: str = field(default_factory=identifier)
    key: str = ''
    rig_path: str = ''

    def __post_init__(self):
        if not self.key:
            value=slug(self.name).replace('-','_')
            self.key=('_' if value[0].isdigit() else '')+value

    def validate(self):
        validate_types(self,('name','path','id','key','rig_path'),())
        for field_name in ('name', 'path', 'rig_path'):
            if _SINGLE_LINE_CTRL_RE.search(getattr(self, field_name)):
                raise ValueError(f'{field_name} cannot contain newlines or control characters.')
        slug(self.name)
        if not self.path.strip():raise ValueError('Enter a character USD path.')
        if not _ID_RE.match(self.id):raise ValueError('Invalid character ID.')
        if not _KEY_RE.match(self.key):raise ValueError('Invalid character namespace.')


@dataclass
class Project:
    name: str
    output_root: str
    id: str = field(default_factory=identifier)
    key: str = ""
    schema: int = 1
    pipeline_version: int = 0
    settings_version: int = 1
    karma: dict = field(default_factory=dict)
    fps: float = 24.0
    render_engine: str = "xpu"
    base_enabled: bool = True
    global_aovs: dict | None = None
    crypto_primitives: bool = False
    crypto_materials: bool = False
    start: int = 1001
    width: int = 1920
    height: int = 1080
    pixel_aspect: float = 1.0
    active: str = ""
    shots: list = field(default_factory=list)
    characters: list = field(default_factory=list)
    farm: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.key:
            self.key = slug(self.name)

    @property
    def option(self):
        return "soulshot_" + self.id

    def find_shot(self, shot_id):
        return next((s for s in self.shots if s.id == shot_id), None)

    def shot(self, shot_id):
        return next(s for s in self.shots if s.id == shot_id)

    def validate(self):
        validate_types(self, ('name','output_root','id','key','active'),
                       ('schema','pipeline_version','settings_version','start','width','height'), ('base_enabled','crypto_primitives','crypto_materials'))
        for field_name in ('name', 'output_root', 'key', 'active'):
            if _SINGLE_LINE_CTRL_RE.search(getattr(self, field_name)):
                raise ValueError(f'{field_name} cannot contain newlines or control characters.')
        if self.global_aovs is not None and (not isinstance(self.global_aovs,dict) or any(not isinstance(k,str) or type(v) is not bool for k,v in self.global_aovs.items())):
            raise ValueError('Invalid project AOV selection.')
        from .settings import resolve_shot_settings, validate_karma, validate_farm
        validate_karma(self.karma)
        validate_farm(self.farm)
        if self.render_engine not in ('cpu', 'xpu'):
            raise ValueError('Choose Karma CPU or XPU.')
        if self.schema != 1 or not _ID_RE.match(self.id) or slug(self.key) != self.key:
            raise ValueError('Invalid project schema, ID or output key.')
        if type(self.fps) not in (int, float) or not math.isfinite(self.fps):
            raise ValueError('FPS must be a finite number.')
        if type(self.pixel_aspect) not in (int, float) or not math.isfinite(self.pixel_aspect) or self.pixel_aspect <= 0:
            raise ValueError('Pixel aspect must be a positive finite number.')
        if any(c in self.output_root for c in '`\n\r'):
            raise ValueError('Output paths cannot contain expressions or newlines.')
        slug(self.name)
        if not self.output_root.strip():
            raise ValueError("Choose a render output folder.")
        if self.fps <= 0 or min(self.width, self.height) < 1:
            raise ValueError("FPS and project resolution must be positive.")
        resolve_shot_settings(self)
        if len({s.id for s in self.shots}) != len(self.shots):
            raise ValueError("Duplicate shot IDs.")
        if len({s.key.casefold() for s in self.shots}) != len(self.shots):
            raise ValueError("Shot output names must be unique (case insensitive).")
        if len({s.name.casefold() for s in self.shots}) != len(self.shots):
            raise ValueError("Shot names must be unique.")
        ids={c.id for c in self.characters}
        if len(ids)!=len(self.characters) or len({c.key.casefold() for c in self.characters})!=len(self.characters) or len({c.name.casefold() for c in self.characters})!=len(self.characters):
            raise ValueError('Character IDs, names and namespaces must be unique.')
        for character in self.characters:character.validate()
        for shot in self.shots:
            shot.validate()
            if not set(shot.characters)<=ids:raise ValueError('Unknown character assignment.')
            resolve_shot_settings(self, shot)
        by_id={s.id:s for s in self.shots}
        validate_inheritance_cycles(by_id)
        if self.active and self.active not in {s.id for s in self.shots}:
            raise ValueError("Active shot is missing.")

    def dumps(self):
        self.validate()
        data={name:getattr(self,name) for name in _PROJECT_FIELD_NAMES}
        data['shots']=[{name:getattr(shot,name) for name in _SHOT_FIELD_NAMES} for shot in self.shots]
        data['characters']=[{name:getattr(character,name) for name in _CHARACTER_FIELD_NAMES} for character in self.characters]
        return json.dumps(data, ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or data.get("schema") != 1:
            raise ValueError("Unsupported Soul Shot project version.")
        raw_shots = data.get("shots")
        if not isinstance(raw_shots, list):
            raise ValueError("Project shots must be a list.")
        raw_chars = data.get("characters", [])
        if not isinstance(raw_chars, list):
            raise ValueError("Project characters must be a list.")
        copied = dict(data)
        copied.setdefault("settings_version", 0)
        copied.setdefault("farm", {})
        try:
            copied["shots"] = [Shot(**s) for s in raw_shots]
            copied["characters"] = [Character(**c) for c in raw_chars]
            project = cls(**copied)
        except TypeError as exc:
            raise ValueError(f"Malformed Soul Shot project data: {exc}") from exc
        project.validate()
        return project

    @classmethod
    def loads(cls, text):
        if not isinstance(text, (str, bytes, bytearray)):
            raise ValueError("Soul Shot project metadata is missing or unreadable.")
        data = json.loads(text)
        return cls.from_dict(data)

    def output(self, shot, kind="render", frame="$F4"):
        if kind not in {"render", "comp"}:
            raise ValueError("Unknown output kind.")
        version = shot.render_version if kind == "render" else shot.comp_version
        from .settings import resolve_shot_settings
        root = resolve_shot_settings(self, shot)["output_root"].replace("\\", "/").rstrip("/")
        return f"{root}/{self.key}/{shot.key}/{kind}/v{version:03d}/{shot.key}_{kind}.{frame}.exr"

    @property
    def preview_root(self):
        return self.output_root.replace('\\','/').rstrip('/')+'/'+self.key+'/previews'

    def duplicate(self, shot_id, name):
        data = asdict(self.shot(shot_id))
        data.update(id=identifier(), name=name, key=slug(name))
        shot = Shot(**data)
        if any(s.key.casefold() == shot.key.casefold() for s in self.shots):
            raise ValueError("That output name is already used.")
        return shot


_SHOT_FIELD_NAMES = tuple(f.name for f in fields(Shot))
_CHARACTER_FIELD_NAMES = tuple(f.name for f in fields(Character))
_PROJECT_FIELD_NAMES = tuple(f.name for f in fields(Project))


def shot_sort_key(shot):
    """Numeric sequence, then case-insensitive alphabetical suffix; IDs never change."""
    match = _SHOT_NAME_RE.match(shot.name)
    if match:
        return (0, int(match[1]), (match[2] or '').casefold(), shot.id)
    return (1, 0, shot.name.casefold(), shot.id)


def next_shot_name(shots):
    numbers = [int(m[1]) for s in shots
               if (m := _SHOT_PREFIX_RE.match(s.name))]
    return f"Shot_{max(numbers, default=0)+1:02d}_A"
