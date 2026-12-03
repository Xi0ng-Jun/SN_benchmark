"""Check the live solver against the host-generated compose overlay before use."""
import json
from pathlib import Path
import subprocess


# These are the only host inputs that a solver may see. The overlay supplies
# their per-run sources, not permission to introduce more destinations.
INPUTS = frozenset(('/opt/hb/bin', '/opt/hb/launch.py', '/opt/hb/product',
                    '/opt/hb-harness', '/opt/hb/fixed.json', '/opt/hb-bridge'))


def assess(info, expected, trial):
    mounts = info['Mounts']
    live = {m['Destination']: m for m in mounts}
    logs = {f'/logs/{name}': trial / name for name in ('agent', 'verifier', 'artifacts')}

    def matches(dst, src):
        mount = live.get(dst, {})
        return mount.get('Type') == 'bind' and mount.get('Source') == str(src)

    return {
        'network_none': info['HostConfig']['NetworkMode'] == 'none',
        'not_privileged': info['HostConfig']['Privileged'] is False,
        'required_mounts_readonly': expected.keys() == INPUTS and all(
            matches(dst, src) and live[dst]['RW'] is False for dst, src in expected.items()),
        'only_expected_mounts': len(live) == len(mounts) and all(
            dst in expected or (dst in logs and matches(dst, logs[dst])) for dst in live),
    }


def audit(logs_dir):
    logs = Path(logs_dir).absolute()
    trial = logs.parent
    job = trial.parent
    if (logs != logs.resolve() or logs.name != 'agent' or job.parent.name != 'harbor'
            or not job.name.startswith('hb-run-')):
        raise ValueError('unexpected Harbor trial log path')
    config = job.parent.parent / 'hb'
    service = json.loads((config / 'compose.yaml').read_bytes())['services']['main']
    expected = {}
    for vol in service['volumes']:
        src, dst, mode = vol.rsplit(':', 2)
        if mode != 'ro' or dst in expected or not Path(src).is_absolute():
            raise ValueError('invalid solver mount declaration')
        expected[dst] = Path(src)
    ids = subprocess.check_output(['docker', 'ps', '-q', '--filter', f'label=hb.run={job.name}'],
                                  text=True, timeout=15).split()
    if len(ids) != 1:
        raise RuntimeError('cannot identify one live solver container')
    info, = json.loads(subprocess.check_output(['docker', 'inspect', ids[0]], timeout=15))
    checks = assess(info, expected, trial)
    (config / 'isolation.json').write_text(json.dumps(checks) + '\n')
    if not all(checks.values()):
        raise RuntimeError('solver isolation check failed')
