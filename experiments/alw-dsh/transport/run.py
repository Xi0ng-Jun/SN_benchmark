#!/usr/bin/env python3
"""One official ALW Harbor task, run by a custom DeepSeek Harness agent."""
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time

import common as c
from container.forward import pump


def dump(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def gateway_port(url):
    # HB starts this listener locally. Never resolve a caller-chosen host, route
    # via ambient proxies or allow the agent to select its own upstream.
    match = re.fullmatch(r'http://host\.docker\.internal:(\d{1,5})/?', url)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise ValueError('expected HB gateway http://host.docker.internal:<port>')
    return int(match[1])


@contextmanager
def bridge_for(port, key):
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            with socket.create_connection(('127.0.0.1', port), timeout=10) as upstream:
                upstream.settimeout(None)  # streaming requests can run for minutes
                reader = threading.Thread(target=pump, args=(upstream, self.request), daemon=True)
                reader.start()
                pump(self.request, upstream)
                reader.join()

    class Relay(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    # Never use HB_OUT: no socket or credential may enter the permanent record.
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='hb-alw-') as directory:
        path = Path(directory)
        cred = path / 'credential'
        cred.touch(mode=0o600); cred.write_text(key)  # HB per-run token, not the upstream key
        with Relay(str(path / 'gateway.sock'), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                yield path
            finally:
                server.shutdown()


def configure(s, task, harness, out, bridge, meta, name):
    fixed = out / 'hb'; fixed.mkdir()
    dump(fixed / 'fixed.json', {k: meta[k] for k in ('agent_seconds', 'model', 'settings')})
    overlay = fixed / 'compose.yaml'
    # JSON is a YAML subset. Only task files baked into the official Dockerfile,
    # not the host task checkout / verifier, are visible to the product.
    main = {'network_mode': 'none', 'labels': {'hb.run': name}, 'volumes': [
        f'{c.HERE / "container"}:/opt/harness/bin:ro', f'{harness}:/opt/hb-harness:ro',
        f'{fixed / "fixed.json"}:/opt/hb/fixed.json:ro', f'{bridge}:/opt/hb-bridge:ro'],
        'build': {'args': {'ALW_BASE_IMAGE': s['agent_image']}}}
    dump(overlay, {'services': {'main': main}})
    job = {'job_name': name, 'jobs_dir': str(out / 'harbor'), 'n_attempts': 1,
           'n_concurrent_trials': 1, 'retry': {'max_retries': 0}, 'verifier': {'disable': True},
           'environment': {'type': 'docker', 'delete': True, 'extra_docker_compose': [str(overlay)]},
           'agents': [{'import_path': 'dsh_agent:DSHAgent', 'model_name': meta['model'],
                       'override_timeout_sec': meta['agent_seconds'] + float(s['stop_grace_seconds'])}],
           'tasks': [{'path': str(c.task_dir(s, task))}]}
    cfg = fixed / 'harbor_job.json'; dump(cfg, job)
    return cfg


def read_record(path):
    try:
        if path == path.resolve() and path.is_file() and path.stat().st_size <= 65536:
            value = json.loads(path.read_bytes())
            return value
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def copy_submission(src, dst):
    # Do not follow host symlinks originating in the task. Only normal files
    # enter the scoring input; preserve nested directories and partial files.
    if src != src.resolve() or not src.is_dir():
        return False
    shutil.copytree(src, dst, ignore=lambda d, ns: [n for n in ns if (p := Path(d) / n).is_symlink()
                                                   or not (p.is_dir() or p.is_file())])
    return True


def collect(out, name):
    agent, source = None, None
    # Exactly one local task and one attempt. Don't recurse through untrusted workspaces.
    root = out / 'harbor' / name
    for trial in sorted(root.iterdir()) if root.is_dir() else ():
        if not trial.is_dir() or trial.is_symlink():
            continue
        logs = trial / 'agent' / 'hb'
        record = read_record(logs / 'run.json')
        agent = record if isinstance(record, dict) else None
        artifacts = trial / 'artifacts'
        manifest = read_record(artifacts / 'manifest.json')
        official = (isinstance(manifest, list) and any(isinstance(e, dict) and
                    e.get('source') == '/alb-workspace/submission' and e.get('status') == 'ok'
                    for e in manifest))
        folders = (artifacts / 'submission', logs / 'workspace' / 'submission')
        for folder in folders if official else reversed(folders):
            if copy_submission(folder, out / 'submission'):
                source = str(folder.relative_to(out)); break
        if agent or source:
            break
    return {'agent': agent, 'agent_started': bool(agent and agent.get('started')),
            'dsh_completed': bool(agent and agent.get('dsh_completed')),
            'timed_out': agent.get('timed_out') if agent else None,
            'submission_source': source, 'submission_present': (out / 'submission/layout.gds').is_file()}


def main():
    s, task = c.site(), c.need('HB_TASK')
    out = Path(c.need('HB_OUT')).resolve(); harness = Path(c.need('HB_HARNESS')).resolve()
    model = c.need('HB_MODEL'); port = gateway_port(c.need('HB_MODEL_URL'))
    settings = {k.removeprefix('HB_SETTING_'): v for k, v in os.environ.items() if k.startswith('HB_SETTING_')}
    if settings != {'reasoning_effort': 'max'}:
        c.die('requires exactly HB_SETTING_reasoning_effort=max')
    task_seconds = float(c.task_toml(s, task)['agent']['timeout_sec'])
    limit = float(os.environ['HB_SECONDS']) if 'HB_SECONDS' in os.environ else None
    if limit is not None and not math.isfinite(limit):
        c.die('HB_SECONDS must be finite')
    seconds = task_seconds if limit is None else min(task_seconds, limit - s['reserve_seconds'])
    meta = {'task': task, 'model': model, 'settings': settings, 'agent_image': s['agent_image'],
            'run_limit_seconds': limit, 'task_agent_seconds': task_seconds, 'agent_seconds': seconds,
            'reserve_seconds': s['reserve_seconds'], 'stop_grace_seconds': s['stop_grace_seconds'],
            'agent_started': False, 'dsh_completed': False, 'submission_present': False,
            'transport': 'harbor:dsh_agent:DSHAgent', 'network_mode': 'none'}
    if seconds < 60:
        dump(out / 'meta.json', dict(meta, refused='time limit too short'))
        c.die(f'at least {s["reserve_seconds"]} + 60 seconds required')
    dump(out / 'meta.json', meta)
    name = f'hb-dsh-{os.getpid()}-{int(time.time())}'
    started = time.monotonic()
    stopped = None
    proc = None

    def on_signal(signum, _frame):
        nonlocal stopped
        stopped = signum
        if proc and proc.poll() is None:
            proc.terminate()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    rc = None
    try:
        with bridge_for(port, c.need('HB_MODEL_KEY')) as bridge:
            cfg = configure(s, task, harness, out, bridge, meta, name)
            # Harbor imports the custom module in its own interpreter. Disable
            # pycache in the immutable scenario. Strip all model/provider env.
            env = c.host_env({'HARBOR_TELEMETRY': '0', 'PYTHONPATH': str(c.HERE),
                              'PYTHONDONTWRITEBYTECODE': '1'})
            proc = subprocess.Popen([s['harbor'], 'run', '--config', str(cfg)], env=env,
                                    stdin=subprocess.DEVNULL)
            while stopped is None and rc is None:
                try:
                    rc = proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass
    finally:
        if stopped is not None:
            # The outside HB deadline kills this process group shortly; hand
            # container teardown to the same detached cleaner as scenarios/alw.
            subprocess.Popen([sys.executable, '-B', str(c.HERE / 'common.py'), 'cleanup',
                              f'hb.run={name}', str(out)], env=c.host_env(), start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            c.remove_containers(f'hb.run={name}')
            c.chown_back(s, out)
        meta.update(harbor_exit_code=rc, stopped_by_signal=stopped,
                    harbor_seconds=round(time.monotonic() - started, 3))
        dump(out / 'meta.json', meta)
        meta.update(collect(out, name)); dump(out / 'meta.json', meta)
    print(json.dumps({k: meta[k] for k in ('harbor_exit_code', 'agent_started', 'dsh_completed',
                                          'submission_present', 'agent_seconds', 'timed_out')}))
    # Product failure is a scoreable attempt. Never require a valid layout or
    # DSH success here: the official verifier + ALW invalid rules decide that.
    return 0 if rc == 0 and meta['agent_started'] and stopped is None else 1


if __name__ == '__main__':
    sys.exit(main())
