"""Package completed, quiescent ALW practice baselines, never an entire state tree.

The diagnostic projection has no metadata outside its 12 pairs. Development adds
only named run evidence and two bounded solver-side trees. We never walk the
verifier output tree: even apparently innocuous subdirectories may hold the hidden
testbench. Input must be a trusted local baseline, not an adversarial upload;
scanning for known credentials is not a general-purpose declassification oracle.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import stat
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
METRICS = 'score/verify/verifier/evaluation/metrics.json'
PAIR = {'trajectory.json', 'metrics.json'}
MAX_FILE = 256 * 1024**2
MAX_TOTAL = 4 * 1024**3
MAX_FILES = 100_000
SECRET_NAMES = ('SSAP_UPSTREAM_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_API_KEY',
                'HB_MODEL_KEY', 'ALW_RUN_KEY', 'OPENAI_API_KEY')
# Include gateway-issued historical per-run keys (no longer present in the host env).
TOKEN = re.compile(rb'(?<![\w-])(?:hb-[A-Za-z0-9_-]{32,}|sk-(?:ant-)?[A-Za-z0-9_-]{20,})|-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----')


def _tasks():
    facts = json.loads((HERE / 'facts.json').read_bytes())
    ids = facts['practice']
    if (len(ids) != 12 or len(set(ids)) != 12 or set(ids) & set(facts['exam_candidates'])
            or set(ids) & set(facts['exam']) or not all(re.fullmatch(r'[a-z0-9-]+', t) for t in ids)):
        raise ValueError('invalid ALW practice allowlist')
    return ids


def _plain(p: Path) -> Path:
    # Reject links in ancestors as well as the final component, including dangling links.
    if p.absolute() != p.resolve() or p.is_symlink():
        raise ValueError(f'symlink or non-canonical path: {p}')
    return p


def _check_name(name):
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise ValueError('control character in evidence filename')


class _Copy:
    def __init__(self):
        self.bytes = self.count = 0
        self.secrets = [os.fsencode(os.environ[k]) for k in SECRET_NAMES if os.environ.get(k)]

    def scan(self, raw):
        if any(k in raw for k in self.secrets) or TOKEN.search(raw):
            raise ValueError('possible credential in selected practice evidence; refusing export')

    def file(self, src, dst=None, *, parse=False):
        _plain(src)
        st = src.lstat()
        self.bytes += st.st_size
        self.count += 1
        if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > MAX_FILE
                or self.bytes > MAX_TOTAL or self.count > MAX_FILES):
            raise ValueError(f'not a single regular file or evidence exceeds limits: {src.name}')
        raw = src.read_bytes()
        if len(raw) != st.st_size:
            raise ValueError('evidence changed during packaging')
        self.scan(raw)
        obj = json.loads(raw) if parse else None
        if parse and not isinstance(obj, dict):
            raise ValueError(f'expected JSON object: {src.name}')
        if dst is not None:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(raw)
        return obj

    def tree(self, src, dst, omitted, rel=Path()):
        # Only two solver-side locations ever reach this function. Never follow links
        # (solver workspaces may have PDK links), archive devices, or traverse caches.
        if len(rel.parts) > 40:
            raise ValueError('workspace exceeds depth limit')
        dst.mkdir(parents=True, exist_ok=True)
        for p in _plain(src).iterdir():
            self.count += 1
            if self.count > MAX_FILES:
                raise ValueError('workspace exceeds entry limit')
            _check_name(p.name)
            self.scan(os.fsencode(p.name))
            path = rel / p.name
            low = p.name.lower()
            if (p.is_symlink() or low.startswith('.') or low in {
                    'tests', 'verifier', '__pycache__', 'node_modules', 'credentials',
                    'credentials.json', 'id_rsa', 'id_ed25519'} or low.endswith(('.key', '.pem', '.p12'))):
                omitted.append(str(path))
            elif p.is_dir():
                self.tree(p, dst / p.name, omitted, path)
            else:
                self.file(p, dst / p.name)


def _pair(c, trajectory, metrics, dst=None):
    tr = c.file(trajectory, dst / 'trajectory.json' if dst else None, parse=True)
    if not isinstance(tr.get('steps'), list) or not tr['steps']:
        raise ValueError('empty or malformed trajectory')
    m = c.file(metrics, dst / 'metrics.json' if dst else None, parse=True)
    score = m.get('score')
    if type(score) not in (float, int) or not math.isfinite(score) or not 0 <= score <= 1:
        raise ValueError('missing or invalid official ALW score')
    return score


def validate_diagnostic(root: Path) -> None:
    """Validate exactly the existing materials/{task}/{trajectory,metrics}.json format."""
    root = _plain(Path(root))
    tasks = _tasks()
    if {p.name for p in root.iterdir()} != set(tasks):
        raise ValueError('diagnostic root must contain exactly the practice task directories')
    c = _Copy()
    for t in tasks:
        folder = _plain(root / t)
        if {p.name for p in folder.iterdir()} != PAIR:
            raise ValueError(f'{t}: expected only trajectory.json and metrics.json')
        _pair(c, folder / 'trajectory.json', folder / 'metrics.json')


def _agent(out):
    # Fixed Harbor depth, not a recursive glob (workspace can contain its own trajectories).
    trials = []
    for job in _plain(out / 'harbor').iterdir():
        if job.is_symlink():
            raise ValueError('symlink in Harbor job listing')
        if job.is_dir():
            for trial in job.iterdir():
                if trial.is_symlink():
                    raise ValueError('symlink in Harbor trial listing')
                if trial.is_dir() and _plain(trial / 'agent').is_dir():
                    trials.append(trial / 'agent')
    if len(trials) != 1:
        raise ValueError(f'expected one Harbor trial, found {len(trials)}')
    return trials[0]


def build_materials(base: Path, dest: Path, *, diagnostic: bool = False) -> Path:
    """Publish to a new sibling-staged directory. Refuse ambiguous/non-v0 baselines."""
    tasks = _tasks()
    base, dest = _plain(Path(base).absolute()), _plain(Path(dest).absolute())
    if dest.exists() or dest.is_relative_to(base) or base.is_relative_to(dest):
        raise ValueError('destination must be new and separate from the baseline')
    manifest, c, hashes = {}, _Copy(), set()
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix='.alw-pack-') as tmp:
        stage = Path(tmp) / 'bundle'
        stage.mkdir(mode=0o700)
        if not diagnostic:
            c.file(HERE / 'materials' / 'README.md', stage / 'README.md')
        for t in tasks:
            runs = _plain(base / t / 'try' / 'runs')
            if {p.name for p in runs.iterdir()} != {'r0001'}:
                raise ValueError(f'{t}: expected exactly one r0001 baseline')
            run = _plain(runs / 'r0001')
            out, d = run / 'out', stage / t
            rec = c.file(run / 'record.json', None if diagnostic else d / 'record.json', parse=True)
            if ((rec.get('task'), rec.get('run'), rec.get('version'), rec.get('area'))
                    != (t, 'r0001', 'v0', 'try') or not re.fullmatch('[a-f0-9]{64}', rec.get('harness_hash', ''))):
                raise ValueError(f'{t}: incorrect baseline record identity')
            hashes.add(rec['harness_hash'])
            if len(hashes) != 1:
                raise ValueError('baseline harness hash differs across runs')
            agent = _agent(out)
            score = _pair(c, agent / 'trajectory.json', run / METRICS, d)
            if diagnostic:
                continue
            meta = c.file(out / 'meta.json', d / 'meta.json', parse=True)
            if meta.get('task') != t or type(meta.get('submission_present')) is not bool:
                raise ValueError(f'{t}: inconsistent ALW run metadata')
            for src in (run / 'usage.json', agent / 'hb/run.json', out / 'hb/fixed.json',
                        agent / 'claude-code.txt'):
                c.file(src, d / src.name, parse=src.suffix == '.json')
            # Raw official metrics above, other known outcome files if produced. Do not
            # copy reconstructed verifier inputs, hidden task copies, or build logs.
            for rel in ('summary.json', 'verifier/evaluation/drc/result.json',
                        'verifier/evaluation/lvs/result.json', 'verifier/evaluation/area/result.json'):
                p = _plain(run / 'score/verify' / rel)
                if p.exists():
                    c.file(p, d / 'verify' / rel, parse=True)
            omit = []
            c.tree(agent / 'hb/workspace', d / 'workspace', omit, Path('workspace'))
            sub = _plain(out / 'submission')
            if sub.exists():
                c.tree(sub, d / 'submission', omit, Path('submission'))
            if meta['submission_present'] != (d / 'submission/layout.gds').is_file():
                raise ValueError(f'{t}: missing or unsafe recorded submission')
            manifest[t] = {'run': str(run.relative_to(base)), 'agent': str(agent.relative_to(run)),
                           'version': 'v0', 'harness_hash': rec['harness_hash'], 'score': score,
                           'omitted_workspace_entries': sorted(omit)}
        if not diagnostic:
            (stage / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        if dest.exists() or dest.is_symlink():
            raise ValueError('destination appeared during build')
        stage.rename(dest)
    return dest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('dest', type=Path)
    parser.add_argument('--diagnostic', action='store_true')
    args = parser.parse_args()
    try:
        print(build_materials(args.base, args.dest, diagnostic=args.diagnostic))
    except (ValueError, OSError) as e:
        parser.exit(1, f'practice materials refused: {e}\n')
