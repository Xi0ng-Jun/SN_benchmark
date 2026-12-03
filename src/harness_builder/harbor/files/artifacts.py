"""Collect a stopped trial's declared submissions, never its entire workspace."""
import json
from pathlib import Path, PurePosixPath
import shutil
import stat


def artifact_names(paths):
    """Map absolute container paths to unambiguous Harbor download basenames."""
    if not isinstance(paths, list) or not paths:
        raise ValueError('task must declare at least one artifact')
    result = {}
    for value in paths:
        if not isinstance(value, str) or not value.startswith('/') or '\0' in value:
            raise ValueError(f'invalid container artifact path: {value!r}')
        path = PurePosixPath(value)
        if str(path) != value or not path.name or path.anchor != '/' or '..' in path.parts:
            raise ValueError(f'invalid container artifact path: {value!r}')
        if path.name == 'manifest.json' or path.name in result.values():
            raise ValueError(f'ambiguous Harbor artifact basename: {path.name!r}')
        result[value] = path.name
    return result


def _copy_regular(src, dst):
    # The trial must be stopped before collection: no solver can race these checks.
    try:
        mode = src.lstat().st_mode
    except FileNotFoundError:
        return False
    if stat.S_ISREG(mode):
        shutil.copyfile(src, dst)
    elif stat.S_ISDIR(mode):
        dst.mkdir()
        for child in src.iterdir():
            _copy_regular(child, dst / child.name)
    else:
        return False
    return True


def collect_artifacts(trial: Path, out: Path, paths: list[str]):
    """Return source -> relative scoring input (None for missing/failed downloads)."""
    names = artifact_names(paths)
    dest = out / 'artifacts'
    dest.mkdir()  # fresh host-owned directory, never merge into prior scoring inputs
    result = dict.fromkeys(names)
    downloads = trial / 'artifacts'
    manifest = downloads / 'manifest.json'
    if downloads != downloads.resolve() or manifest.is_symlink() or not manifest.is_file():
        return result
    if manifest.stat().st_size > 1024 * 1024:
        raise ValueError('oversized Harbor artifact manifest')
    entries = json.loads(manifest.read_bytes())
    if not isinstance(entries, list):
        raise ValueError('invalid Harbor artifact manifest')
    successful = {e['source'] for e in entries if isinstance(e, dict) and
                  e.get('status') == 'ok' and isinstance(e.get('source'), str)}
    for source, name in names.items():
        if source in successful and _copy_regular(downloads / name, dest / name):
            result[source] = f'artifacts/{name}'
    return result
