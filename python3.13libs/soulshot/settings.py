"""One pure resolver for scene defaults, legacy fields and sparse shot overrides."""
import math
import re

_CONTROL_CHAR_RE = re.compile(r'[\x00-\x08\x0b-\x1f]')
_SINGLE_LINE_CTRL_RE = re.compile(r'[\x00-\x1f]')

KARMA_DEFAULTS = dict(samples=64, min_samples=16, variance_threshold=0.1,
                      denoise=False, denoiser='')
KARMA_KEYS = {'engine', 'resolution', 'pixel_aspect', *KARMA_DEFAULTS}

FARM_BACKENDS = ('local', 'hqueue', 'pdg_farm', 'deadline')
FARM_DEFAULTS = dict(
    backend='local',
    chunk_size=1,
    comp_chunk_size=10,
    client_group='',
    comp_client_group='',
    priority=5,
    concurrent_tasks=1,
    sync_wait_seconds=60,
    skip_comp_on_farm=False,
    snapshot_dir='',
    scheduler_node='',
)
FARM_KEYS = set(FARM_DEFAULTS)


def validate_farm(values):
    if not isinstance(values, dict) or set(values) - FARM_KEYS:
        raise ValueError('Unknown farm setting.')
    for key, value in values.items():
        if key == 'backend':
            if value not in FARM_BACKENDS:
                raise ValueError('Choose Local, HQueue, PDG Farm, or Deadline.')
        elif key in ('chunk_size', 'comp_chunk_size', 'concurrent_tasks'):
            if type(value) is not int or value < 1:
                raise ValueError(f'{key} must be a positive integer.')
        elif key == 'priority':
            if type(value) is not int or not (0 <= value <= 100):
                raise ValueError('Farm priority must be between 0 and 100.')
        elif key == 'sync_wait_seconds':
            if type(value) is not int or not (0 <= value <= 600):
                raise ValueError('Sync wait seconds must be between 0 and 600.')
        elif key == 'skip_comp_on_farm':
            if type(value) is not bool:
                raise ValueError('Skip comp on farm must be true or false.')
        elif key in ('client_group', 'comp_client_group', 'snapshot_dir', 'scheduler_node'):
            if not isinstance(value, str) or _SINGLE_LINE_CTRL_RE.search(value):
                raise ValueError(f'{key} must be text without control characters.')
            if key == 'snapshot_dir' and any(c in value for c in '`\n\r'):
                raise ValueError('Snapshot folder cannot contain expressions or newlines.')


def resolve_farm_settings(project):
    values = getattr(project, 'farm', None) or {}
    validate_farm(values)
    return dict(FARM_DEFAULTS, **values)


def validate_karma(values):
    if not isinstance(values, dict) or set(values) - KARMA_KEYS:
        raise ValueError('Unknown Karma setting.')
    for key, value in values.items():
        if key == 'engine':
            if value not in ('cpu', 'xpu'): raise ValueError('Choose Karma CPU or XPU.')
        elif key == 'resolution':
            if not isinstance(value, (tuple, list)) or len(value) != 2 or any(type(v) is not int or v < 1 for v in value):
                raise ValueError('Resolution must contain two positive integers.')
        elif key in ('samples', 'min_samples'):
            if type(value) is not int or value < 1: raise ValueError('Samples must be positive integers.')
        elif key in ('pixel_aspect', 'variance_threshold'):
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError(key + ' must be positive and finite.')
        elif key == 'denoise':
            if type(value) is not bool: raise ValueError('Denoising must be boolean.')
        elif key == 'denoiser':
            if not isinstance(value, str) or _SINGLE_LINE_CTRL_RE.search(value): raise ValueError('Denoiser must be a native menu token.')


def validate_overrides(values):
    if not isinstance(values, dict): raise ValueError('Shot overrides must be a dictionary.')
    karma = {}
    for key, value in values.items():
        if not isinstance(key, str) or _CONTROL_CHAR_RE.search(key):
            raise ValueError('Shot override keys must be valid strings.')
        if key.startswith('karma.'):
            karma[key[6:]] = value
        elif (key.startswith('aovs.') and len(key) > 5) or key in ('crypto.primitives', 'crypto.materials'):
            if type(value) is not bool: raise ValueError('AOV overrides must be boolean.')
        elif key == 'output_root':
            if not isinstance(value, str) or not value.strip() or any(c in value for c in '`\n\r') or _CONTROL_CHAR_RE.search(value):
                raise ValueError('Enter a valid output folder expression.')
        else: raise ValueError('Unknown shot override: ' + key)
    validate_karma(karma)


def resolve_shot_settings(project, shot=None):
    karma = dict(KARMA_DEFAULTS, engine=project.render_engine,
                 resolution=[project.width, project.height], pixel_aspect=project.pixel_aspect)
    if project.karma:
        validate_karma(project.karma)
        for k, v in project.karma.items():
            karma[k] = list(v) if isinstance(v, (list, tuple)) else v
    result = dict(output_root=project.output_root, fps=project.fps, start=project.start,
                  karma=karma, aovs=dict(project.global_aovs or {}),
                  crypto=dict(primitives=project.crypto_primitives, materials=project.crypto_materials))
    if shot is not None:
        # Legacy resolution fields remain readable; new UI writes sparse overrides.
        if shot.width: karma['resolution'] = [shot.width, shot.height]
        if shot.pixel_aspect: karma['pixel_aspect'] = shot.pixel_aspect
        validate_overrides(shot.overrides)
        for key, value in shot.overrides.items():
            val = list(value) if isinstance(value, (list, tuple)) else value
            if '.' in key:
                section, name = key.split('.', 1)
                result[section][name] = val
            else: result[key] = val
    validate_karma(karma)
    if karma['min_samples'] > karma['samples']:
        raise ValueError((shot.name + ': ' if shot else '') + 'Minimum samples exceed primary samples.')
    return result
