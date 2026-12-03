"""Project a stopped native Harbor trial into the public score directory."""
import json
import math
from pathlib import Path
import shutil
import stat


def regular(path):
    if path != path.resolve(strict=True):
        raise ValueError('linked path in verifier outcome')
    st = path.stat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise ValueError('unsafe file in verifier outcome')
    return path


def publish(trial, out, *, reward_key='reward', public_files=()):
    """Publish one numeric reward and only explicitly listed verifier files."""
    if out.resolve(strict=True) != out or not out.is_dir() or any(out.iterdir()):
        raise ValueError('public score output must be a fresh directory')
    result = json.loads(regular(trial / 'result.json').read_bytes())
    if result.get('exception_info') is not None:
        raise ValueError('Harbor trial failed')
    rewards = (result.get('verifier_result') or {}).get('rewards') or {}
    value = rewards.get(reward_key)
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('missing or nonfinite native reward')
    sources = []
    for name in public_files:
        rel = Path(name)
        if rel.is_absolute() or '..' in rel.parts or not rel.parts or str(rel) != name:
            raise ValueError('invalid public verifier path')
        src = trial / 'verifier' / rel
        if src.resolve() != src:
            raise ValueError('linked path in verifier outcome')
        if src.exists():
            sources.append((regular(src), out / 'verifier' / rel))
    for src, dst in sources:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with src.open('rb') as input_file, dst.open('xb') as output_file:
            shutil.copyfileobj(input_file, output_file)
    (out / 'score.json').write_text(json.dumps({'score': value}, allow_nan=False) + '\n')
