"""Staged HB run command: one local Harbor task, one attempt, no verifier."""
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib
from uuid import uuid4

if __package__:
    from .artifacts import artifact_names, collect_artifacts
    from .bridge import bridge_for
else:
    from artifacts import artifact_names, collect_artifacts
    from bridge import bridge_for

HERE = Path(__file__).resolve().parent
CHECKS = ('network_none', 'not_privileged', 'required_mounts_readonly', 'only_expected_mounts')
HOST_ENV = ('PATH', 'HOME', 'USER', 'LANG', 'LC_ALL', 'TMPDIR', 'DOCKER_HOST', 'DOCKER_CONFIG', 'VIRTUAL_ENV')


def dump(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def positive(value):
    n = float(value)
    if not math.isfinite(n) or n <= 0:
        raise ValueError('expected a finite positive time limit')
    return n


def read_record(path):
    if path.resolve() != path or not path.is_file() or path.stat().st_size > 65536:
        return {}
    value = json.loads(path.read_bytes())
    return value if isinstance(value, dict) else {}


def configure(site, task, out, harness, bridge, name, fixed, task_env):
    hb = out / 'hb'
    hb.mkdir()
    dump(hb / 'fixed.json', fixed)
    mounts = [(HERE / 'container', '/opt/hb/bin'), (HERE / 'launch.py', '/opt/hb/launch.py'),
              (Path(site['product_runtime']), '/opt/hb/product'), (harness, '/opt/hb-harness'),
              (hb / 'fixed.json', '/opt/hb/fixed.json'), (bridge, '/opt/hb-bridge')]
    volumes = []
    for path, dest in mounts:
        src = str(path.resolve(strict=True))
        if ':' in src or '$' in src:
            raise ValueError('unsupported character in compose mount source')
        volumes.append(f'{src}:{dest}:ro')
    service = {'network_mode': 'none', 'labels': {'hb.run': name}, 'volumes': volumes}
    if 'cpus' in task_env:
        service['cpus'] = task_env['cpus']
    if 'memory_mb' in task_env:
        service['mem_limit'] = f"{int(task_env['memory_mb'])}m"
    if site.get('build_args'):
        service['build'] = {'args': site['build_args']}
    overlay = hb / 'compose.yaml'
    dump(overlay, {'services': {'main': service}})
    job = {'job_name': name, 'jobs_dir': str(out / 'harbor'), 'n_attempts': 1,
           'n_concurrent_trials': 1, 'retry': {'max_retries': 0}, 'verifier': {'disable': True},
           'environment': {'type': 'docker', 'delete': True, 'extra_docker_compose': [str(overlay)]},
           'agents': [{'import_path': 'hb_agents:SolverAgent', 'model_name': fixed['model'],
                       'override_timeout_sec': fixed['agent_seconds'] + positive(site['stop_grace_seconds'])}],
           'tasks': [{'path': str(task)}]}
    cfg = hb / 'harbor_job.json'
    dump(cfg, job)
    return cfg


def main():
    site = json.loads((HERE / 'site.json').read_bytes())
    task_id = os.environ['HB_TASK']
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', task_id):
        raise ValueError('invalid task id')
    root = (HERE / site['tasks_dir']).resolve(strict=True)
    task = root / task_id
    if task.resolve() != task:
        raise ValueError('unexpected task directory')
    with (task / 'task.toml').open('rb') as stream:
        spec = tomllib.load(stream)
    paths = spec.get('artifacts', site.get('artifacts'))
    artifact_names(paths)
    task_env = spec.get('environment', {})
    seconds = positive(spec['agent']['timeout_sec'])
    if 'HB_SECONDS' in os.environ:
        seconds = positive(min(seconds, positive(os.environ['HB_SECONDS']) - positive(site['reserve_seconds'])))
    fixed = {'agent_seconds': seconds, 'model': os.environ['HB_MODEL'], 'workdir': task_env.get('workdir'),
             'settings': {k.removeprefix('HB_SETTING_'): v for k, v in os.environ.items() if k.startswith('HB_SETTING_')}}
    out = Path(os.environ['HB_OUT']).resolve(strict=True)
    harness = Path(os.environ['HB_HARNESS']).resolve(strict=True)
    name = 'hb-run-' + uuid4().hex
    meta = {'task': task_id, 'job': name, **fixed, 'agent_started': False, 'isolation_passed': False}
    dump(out / 'meta.json', meta)
    with bridge_for(os.environ['HB_MODEL_URL'], os.environ['HB_MODEL_KEY']) as bridge:
        cfg = configure(site, task, out, harness, bridge, name, fixed, task_env)
        env = {k: os.environ[k] for k in HOST_ENV if k in os.environ}
        env.update(HARBOR_TELEMETRY='0', PYTHONPATH=str(HERE), PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([site['harbor'], 'run', '--config', str(cfg)], env=env, stdin=subprocess.DEVNULL)
    meta['harbor_exit_code'] = result.returncode
    checks = read_record(out / 'hb/isolation.json')
    meta['isolation_passed'] = all(checks.get(k) is True for k in CHECKS)
    job = out / 'harbor' / name
    if meta['isolation_passed'] and job.resolve() == job and job.is_dir():
        trials = [d for d in job.iterdir() if d.is_dir() and not d.is_symlink()]
        if len(trials) == 1:
            trial = trials[0]
            record = read_record(trial / 'agent/hb/run.json')
            meta.update(agent_started=record.get('started') is True, timed_out=record.get('timed_out'),
                        solver_exit_code=record.get('returncode'), artifacts=collect_artifacts(trial, out, paths))
    dump(out / 'meta.json', meta)
    return 0 if meta['agent_started'] and result.returncode == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
