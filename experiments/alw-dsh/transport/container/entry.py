#!/usr/bin/env python3
"""Supervise the solver *inside* Harbor's task container; never interpret its prompt."""
import ctypes
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from forward import Server, Handler


def write_record(logs, record):
    tmp = logs / 'run.tmp'
    tmp.write_text(json.dumps(record, indent=2) + '\n')
    tmp.replace(logs / 'run.json')


def final_kind(stream):
    # Inspect only the tail: a noisy tool response can be many megabytes. Do not
    # mistake a tool echo of a final event for the product's terminal line.
    with stream.open('rb') as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - 1024 * 1024))
        lines = f.read().rstrip().rsplit(b'\n', 1)
    try:
        event = json.loads(lines[-1]); reason = event['reason']['kind']
        if event['type'] == 'final' and isinstance(reason, str):
            return reason
    except (ValueError, TypeError, KeyError):
        pass
    return None


def descendants():
    # With PR_SET_CHILD_SUBREAPER, even double-forked tool processes stay in
    # this tree. A process-group kill alone would miss detached jobs.
    parents = {}
    for p in Path('/proc').glob('[0-9]*/stat'):
        try:
            pid = int(p.parent.name)
            ppid = int(p.read_text().rsplit(')', 1)[1].split()[1])
            parents.setdefault(ppid, []).append(pid)
        except (OSError, ValueError, IndexError, UnicodeError):
            continue
    pending = [os.getpid()]
    while pending:
        children = parents.get(pending.pop(), [])
        pending.extend(children)
        yield from children


def stop(sig):
    for pid in descendants():
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass


def run(fixed, harness, logs, work, bridge, stdin):
    if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) != 0:  # Linux PR_SET_CHILD_SUBREAPER
        raise OSError(ctypes.get_errno(), 'cannot supervise DSH descendants')
    logs.mkdir(parents=True, exist_ok=True)
    seconds = float(fixed['agent_seconds'])
    record = {'started': False, 'agent_seconds': seconds, 'seconds': 0,
              'dsh_completed': False, 'timed_out': False, 'returncode': None}
    write_record(logs, record)
    # Binding before spawning start eliminates the startup/probe race. No
    # proxy selection, destination argument, or other host endpoint is exposed.
    with Server(('127.0.0.1', 0), Handler) as proxy, tempfile.TemporaryDirectory() as tmp:
        proxy.target = str(bridge / 'gateway.sock')
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        env = dict(os.environ, HB_HARNESS=str(harness), HB_AGENT_SECONDS=str(seconds),
                   HB_MODEL_URL=f'http://127.0.0.1:{proxy.server_address[1]}',
                   HB_MODEL=fixed['model'], HB_MODEL_KEY=(bridge / 'credential').read_text(),
                   HB_SETTING_REASONING_EFFORT='max', NO_PROXY='127.0.0.1,localhost',
                   no_proxy='127.0.0.1,localhost', TMPDIR=tmp)
        try:
            with (logs / 'dsh.ndjson').open('wb') as stdout, (logs / 'dsh.stderr').open('wb') as stderr:
                started = time.monotonic()
                proc = subprocess.Popen([str(harness / 'start')], cwd=work, env=env, stdin=stdin,
                                        stdout=stdout, stderr=stderr, start_new_session=True)
                record.update(started=True, started_unix=time.time())
                write_record(logs, record)
                try:
                    proc.wait(timeout=seconds)
                except subprocess.TimeoutExpired:
                    record['timed_out'] = True
                    stop(signal.SIGTERM)
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
                finally:
                    stop(signal.SIGKILL)
                    record.update(returncode=proc.wait(), seconds=round(time.monotonic() - started, 3))
        finally:
            proxy.shutdown()
        kind = final_kind(logs / 'dsh.ndjson')
        record.update(final_reason_kind=kind, dsh_completed=(record['returncode'] == 0 and
                      not record['timed_out'] and kind == 'completed'))
        write_record(logs, record)
        # Only session logs, never the private DSH_HOME's provider config/state.
        for path in Path(tmp).glob('alw-dsh-*/sessions/**/*.jsonl'):
            if path.resolve() == path and path.is_file():
                dest = logs / 'sessions' / path.relative_to(tmp)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, dest)
    # Harbor collects task-declared artifacts independently. Preserve the full
    # workspace as ALW does, also when DSH returned nonzero or ran out of time.
    try:
        shutil.copytree(work, logs / 'workspace', symlinks=True)
    except (shutil.Error, OSError) as e:
        record['workspace_copy_error'] = str(e)[:1000]
    write_record(logs, record)
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(run(json.loads(Path('/opt/hb/fixed.json').read_text()), Path('/opt/hb-harness'),
                 Path('/logs/agent/hb'), Path('/alb-workspace'), Path('/opt/hb-bridge'), sys.stdin.buffer))
