"""Host-side gate for the live, specifically labelled Harbor solver (before model use)."""
import json
from pathlib import Path
import subprocess


def assess(info, expected, trial):
    mounts = info['Mounts']
    seen = {m['Destination']: m for m in mounts}
    required = all(dst in seen and seen[dst]['Type'] == 'bind' and seen[dst]['RW'] is False
                   and Path(seen[dst]['Source']).resolve() == src.resolve() for dst, src in expected.items())
    # Harbor can bind its own trial-scoped logs or download them after the run.
    logs = {f'/logs/{n}': (trial / n).resolve() for n in ('agent', 'verifier', 'artifacts')}
    other = all(m['Destination'] in expected or
                (m['Destination'] in logs and Path(m['Source']).resolve().is_relative_to(trial.resolve())
                 and m['Type'] == 'bind') for m in mounts)
    return {'network_none': info['HostConfig']['NetworkMode'] == 'none',
            'not_privileged': info['HostConfig']['Privileged'] is False,
            'required_mounts_readonly': required, 'only_expected_mounts': other}


def audit(logs_dir):
    # .../out/harbor/<job>/<trial>/agent; store the verdict in host-only out/hb.
    trial = Path(logs_dir).resolve().parent
    job, out = trial.parent, trial.parents[2]
    fixed = out / 'hb'
    if job.parent != out / 'harbor' or not job.name.startswith('hb-dsh-'):
        raise ValueError('unexpected Harbor logs layout')
    configured = json.loads((fixed / 'compose.yaml').read_text())['services']['main']
    expected = {dst: Path(src) for src, dst, mode in (v.rsplit(':', 2) for v in configured['volumes']) if mode == 'ro'}
    ids = subprocess.check_output(['docker', 'ps', '-q', '--filter', f'label=hb.run={job.name}'], text=True, timeout=15).split()
    if len(ids) != 1:
        raise RuntimeError('cannot identify one live solver container')
    info, = json.loads(subprocess.check_output(['docker', 'inspect', ids[0]], timeout=15))
    checks = assess(info, expected, trial)
    (fixed / 'isolation.json').write_text(json.dumps(checks) + '\n')
    if not all(checks.values()):
        raise RuntimeError('live solver isolation check failed; see out/hb/isolation.json')
