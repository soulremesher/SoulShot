"""SoulStory / production CSV shot list parser and scene importer."""
from dataclasses import dataclass, field
from pathlib import Path
import csv
import io
import re
from .model import Shot, slug

_CONTROL_CHAR_RE = re.compile(r'[\x00-\x08\x0b-\x1f]')
_SHOT_CODE_RE = re.compile(r'^(?:shot[\s_-]*|sh[\s_-]*)?0*(\d+)(?:[\s_-]*([A-Za-z]+))?$', re.IGNORECASE)
DEFAULT_SHOT_DURATION = 100

_SHOT_HEADERS = frozenset({
    'shot #', 'shot#', 'shot', 'shot number', 'shot_number',
    'shot no', 'shot no.', 'shot name', 'shot_name', 'shot id', 'shot_id',
})
_MERGED_PARTS_HEADERS = frozenset({'merged parts', 'merged_parts', 'parts', 'source shots', 'source_shots'})
_FRAMES_HEADERS = frozenset({'frames', 'frame count', 'frame_count', 'duration frames', 'duration_frames', 'frame duration', 'frame_duration'})
_CONTINUOUS_HEADERS = frozenset({'continuous', 'cont', 'cont.', 'is continuous', 'linked'})
_DESC_HEADERS = frozenset({'description', 'desc', 'desc.', 'action', 'notes', 'shot description', 'summary'})
_SCENE_HEADERS = frozenset({'scene', 'scene #', 'scene#', 'scene number', 'scene_number'})
_SCENE_TITLE_HEADERS = frozenset({'scene title', 'scene_title', 'title'})
_TRUTHY = frozenset({'yes', 'true', '1', 'y', 'x', 'continuous', 'cont'})


@dataclass
class ImportedShot:
    name: str
    source_shots: tuple[str, ...]
    description: str
    continuous_count: int
    duration: int | None = None
    scene: str = ''
    scene_title: str = ''


@dataclass
class CSVParseResult:
    path: str
    scene: str
    scene_title: str
    row_count: int
    shots: list[ImportedShot] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _clean_text(value):
    if not value:
        return ''
    text = value.replace('\r\n', '\n').replace('\r', '\n')
    text = _CONTROL_CHAR_RE.sub('', text)
    return text.strip()


def format_shot_name(raw_code):
    """Map SoulStory shot codes (e.g. '1', '2A', '12') to SoulShot names ('Shot_01_A', 'Shot_02_A')."""
    text = _clean_text(raw_code)
    if not text:
        raise ValueError('Shot number cannot be empty.')
    match = _SHOT_CODE_RE.match(text)
    if match:
        number = int(match.group(1))
        suffix = (match.group(2) or 'A').upper()
        return f'Shot_{number:02d}_{suffix}'
    return slug(text)


def _detect_delimiter(text):
    first_line = ''
    for line in text.splitlines():
        if line.strip():
            first_line = line
            break
    if not first_line:
        return ','
    in_quotes = False
    counts = {',': 0, ';': 0, '\t': 0}
    for ch in first_line:
        if ch == '"':
            in_quotes = not in_quotes
        elif not in_quotes and ch in counts:
            counts[ch] += 1
    best_delim = max((',', ';', '\t'), key=lambda d: (counts[d], d == ','))
    return best_delim if counts[best_delim] > 0 else ','


def _find_column(normalized_headers, candidates):
    for idx, name in enumerate(normalized_headers):
        if name in candidates:
            return idx
    return None


def _parse_frames(raw_value, line_no):
    text = _clean_text(raw_value)
    if not text:
        return None
    try:
        numeric = float(text)
    except ValueError:
        raise ValueError(f'Row {line_no}: Frames must be a positive integer (got {raw_value!r}).')
    if not numeric.is_integer() or int(numeric) < 1:
        raise ValueError(f'Row {line_no}: Frames must be a positive integer (got {raw_value!r}).')
    return int(numeric)


def _parse_merged_parts(raw_value, fallback_shot):
    text = _clean_text(raw_value)
    if not text:
        return [fallback_shot]
    parts = [part.strip() for part in text.split('+') if part.strip()]
    return parts or [fallback_shot]


def parse_csv_text(text, source=''):
    """Parse SoulStory CSV text, supporting pre-merged timing sheets and legacy continuous rows."""
    clean = (text or '').lstrip('\ufeff')
    if not clean.strip():
        raise ValueError('CSV file is empty.')
    delimiter = _detect_delimiter(clean)
    rows = list(csv.reader(io.StringIO(clean, newline=''), delimiter=delimiter))
    header_idx = next((i for i, row in enumerate(rows) if any(cell.strip() for cell in row)), None)
    if header_idx is None:
        raise ValueError('CSV file has no header row.')
    raw_headers = rows[header_idx]
    headers = [' '.join(cell.lstrip('\ufeff').strip().casefold().split()) for cell in raw_headers]
    shot_col = _find_column(headers, _SHOT_HEADERS)
    if shot_col is None:
        raise ValueError('CSV must include a "Shot #" (or "Shot") column.')
    merged_col = _find_column(headers, _MERGED_PARTS_HEADERS)
    frames_col = _find_column(headers, _FRAMES_HEADERS)
    cont_col = _find_column(headers, _CONTINUOUS_HEADERS)
    desc_col = _find_column(headers, _DESC_HEADERS)
    scene_col = _find_column(headers, _SCENE_HEADERS)
    title_col = _find_column(headers, _SCENE_TITLE_HEADERS)

    warnings = []
    scenes = []
    scene_titles = []
    groups = []
    seen_names = {}
    row_count = 0

    for line_no, row in enumerate(rows[header_idx + 1:], start=header_idx + 2):
        if not any(cell.strip() for cell in row):
            continue
        row_count += 1
        cell = lambda idx: row[idx] if idx is not None and idx < len(row) else ''
        raw_shot = _clean_text(cell(shot_col))
        if not raw_shot:
            raise ValueError(f'Row {line_no}: missing value in Shot column.')
        frames_val = _parse_frames(cell(frames_col), line_no) if frames_col is not None else None
        parts = _parse_merged_parts(cell(merged_col), raw_shot) if merged_col is not None else [raw_shot]
        raw_cont = _clean_text(cell(cont_col)).casefold()
        is_continuous = raw_cont in _TRUTHY
        desc = _clean_text(cell(desc_col))
        scene_val = _clean_text(cell(scene_col))
        title_val = _clean_text(cell(title_col))
        if scene_val and scene_val not in scenes:
            scenes.append(scene_val)
        if title_val and title_val not in scene_titles:
            scene_titles.append(title_val)

        if is_continuous:
            if not groups:
                canonical = format_shot_name(raw_shot)
                warnings.append(
                    f"Row {line_no} ({raw_shot!r}): marked Continuous without a preceding shot; imported as {canonical}."
                )
                groups.append({
                    'name': canonical,
                    'sources': list(parts),
                    'descriptions': [desc] if desc else [],
                    'duration': frames_val,
                    'scene': scene_val,
                    'scene_title': title_val,
                })
                seen_names[canonical.casefold()] = line_no
            else:
                current = groups[-1]
                current['sources'].extend(parts)
                if desc:
                    current['descriptions'].append(desc)
                if frames_val is not None:
                    if current['duration'] is None and len(current['sources']) > len(parts):
                        warnings.append(
                            f"Row {line_no} ({raw_shot!r}): continuous shot mixes blank and explicit Frames; summing explicit values."
                        )
                    current['duration'] = (current['duration'] or 0) + frames_val
                elif current['duration'] is not None:
                    warnings.append(
                        f"Row {line_no} ({raw_shot!r}): continuous shot has blank Frames while preceding part has {current['duration']}f."
                    )
                if not current['scene'] and scene_val:
                    current['scene'] = scene_val
                if not current['scene_title'] and title_val:
                    current['scene_title'] = title_val
            continue

        canonical = format_shot_name(raw_shot)
        key = canonical.casefold()
        if key in seen_names:
            raise ValueError(
                f"Duplicate non-continuous shot '{canonical}' at row {line_no} (already defined at row {seen_names[key]})."
            )
        seen_names[key] = line_no
        groups.append({
            'name': canonical,
            'sources': list(parts),
            'descriptions': [desc] if desc else [],
            'duration': frames_val,
            'scene': scene_val,
            'scene_title': title_val,
        })

    if not groups:
        raise ValueError('CSV contains no shots to import.')
    if len(scenes) > 1:
        warnings.append(
            f"CSV lists multiple scenes ({', '.join(scenes)}). SoulShot maps one CSV to one Houdini scene."
        )

    shots = [
        ImportedShot(
            name=g['name'],
            source_shots=tuple(g['sources']),
            description='\n'.join(g['descriptions']),
            continuous_count=len(g['sources']),
            duration=g['duration'],
            scene=g['scene'],
            scene_title=g['scene_title'],
        )
        for g in groups
    ]
    return CSVParseResult(
        path=str(source or ''),
        scene=scenes[0] if scenes else '',
        scene_title=scene_titles[0] if scene_titles else '',
        row_count=row_count,
        shots=shots,
        warnings=warnings,
    )


def parse_csv(path):
    """Read and parse a SoulStory CSV shot list from disk."""
    file_path = Path(path)
    if not file_path.is_file():
        raise ValueError('CSV file not found: ' + str(file_path))
    raw_bytes = file_path.read_bytes()
    if raw_bytes.startswith((b'\xff\xfe', b'\xfe\xff')):
        try:
            text = raw_bytes.decode('utf-16')
        except UnicodeDecodeError as exc:
            raise ValueError(f'Could not decode UTF-16 CSV file: {exc}') from exc
    else:
        try:
            text = raw_bytes.decode('utf-8-sig')
        except UnicodeDecodeError:
            try:
                text = raw_bytes.decode('cp1252')
            except UnicodeDecodeError as exc:
                raise ValueError(f'Could not decode CSV file encoding: {exc}') from exc
    return parse_csv_text(text, source=str(file_path))


def build_import_plan(project, parsed, selected_names=None, update_existing_descriptions=True, update_existing_durations=None):
    """Prepare new Shot objects and description/duration updates against an existing Project."""
    update_dur = update_existing_descriptions if update_existing_durations is None else update_existing_durations
    selected_keys = None if selected_names is None else {n.casefold() for n in selected_names}
    existing_by_name = {}
    existing_by_slug = {}
    for shot in project.shots:
        existing_by_name[shot.name.casefold()] = shot
        existing_by_slug[shot.key.casefold()] = shot

    new_shots = []
    description_updates = {}
    duration_updates = {}
    skipped = []
    seen_new_slugs = set()

    for entry in parsed.shots:
        if selected_keys is not None and entry.name.casefold() not in selected_keys:
            continue
        shot_key = slug(entry.name).casefold()
        match = existing_by_name.get(entry.name.casefold()) or existing_by_slug.get(shot_key)
        if match is not None:
            desc_changed = bool(update_existing_descriptions and entry.description and match.description != entry.description)
            dur_changed = bool(update_dur and entry.duration is not None and match.duration != entry.duration)
            if desc_changed:
                description_updates[match.id] = entry.description
            if dur_changed:
                duration_updates[match.id] = entry.duration
            if not desc_changed and not dur_changed:
                skipped.append(entry.name)
            continue
        if shot_key in seen_new_slugs:
            raise ValueError(f"Imported shot name '{entry.name}' conflicts with another shot in the CSV.")
        seen_new_slugs.add(shot_key)
        duration = entry.duration if entry.duration is not None else DEFAULT_SHOT_DURATION
        new_shots.append(
            Shot(
                name=entry.name,
                start=project.start,
                duration=duration,
                status='Pending',
                description=entry.description,
                render_enabled=True,
                comp_enabled=False,
                preview_enabled=True,
            )
        )
    return new_shots, description_updates, duration_updates, skipped


def apply_import_plan(root, parsed, selected_names=None, update_existing_descriptions=True, update_existing_durations=None):
    """Apply the selected CSV shots to the Houdini scene in one atomic undoable batch."""
    from . import houdini as h
    project = h.load(root)
    new_shots, description_updates, duration_updates, _ = build_import_plan(
        project,
        parsed,
        selected_names=selected_names,
        update_existing_descriptions=update_existing_descriptions,
        update_existing_durations=update_existing_durations,
    )
    return h.add_shots(
        root,
        new_shots,
        description_updates=description_updates,
        duration_updates=duration_updates,
    )


def import_csv(root, path, selected_names=None, update_existing_descriptions=True, update_existing_durations=None):
    """Convenience API: parse a CSV file on disk and populate the SoulShot scene."""
    parsed = parse_csv(path)
    return apply_import_plan(
        root,
        parsed,
        selected_names=selected_names,
        update_existing_descriptions=update_existing_descriptions,
        update_existing_durations=update_existing_durations,
    )
