#!/usr/bin/env python3
"""Operator-only, model-free Harbor → ALW receipt control. Never assemble into v0."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import uuid

from receipt_verify import verify_receipt

TASK = 'sky130-adb-ota-5t-gain40-pm60-noise50uv-pvt-layout'


def gds(lib):
    """A single metal1 rectangle, 1 nm grid. Run-specific library name prevents stale receipts."""
    def rec(kind, data=b''):
        data += b'\0' * (len(data) % 2)
        return struct.pack('>HH', len(data) + 4, kind) + data
    date = struct.pack('>12h', *((2026, 1, 1, 0, 0, 0) * 2))
    xy = struct.pack('>10i', 0, 0, 17300, 0, 17300, 29100, 0, 29100, 0, 0)
    return b''.join((rec(0x0002, struct.pack('>h', 600)), rec(0x0102, date), rec(0x0206, lib.encode()),
                     rec(0x0305, bytes.fromhex('3e4189374bc6a7f03944b82fa09b5a54')), rec(0x0502, date),
                     rec(0x0606, b'ota_5t'), rec(0x0800), rec(0x0d02, b'\0D'), rec(0x0e02, b'\0\x14'),
                     rec(0x1003, xy), rec(0x1100), rec(0x0700), rec(0x0400)))


def select(base, prior):
    if prior:
        choices = [prior.resolve(strict=True)]
    else:
        choices = []
        for p in base.glob('hb-dsh-check.*'):
            if p.is_symlink() or not (p / 'evidence.json').is_file():
                continue
            e = json.loads((p / 'evidence.json').read_bytes())
            if e.get('requests') == 64 and e.get('completed_tool_pairs') == 71:
                choices.append(p)
    if len(choices) != 1:
        raise ValueError('cannot identify one prior check; pass its R directory explicitly')
    return choices[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('prior', nargs='?', type=Path, help='previous check R (read only)')
    args = ap.parse_args()
    base = Path(os.getenv('RUN_PARENT', '/localdata/' + getpass.getuser())).resolve(strict=True)
    prior = select(base, args.prior)
    scenario = prior / 'scenario'
    # Use the interpreter chosen by the previous server check (tomllib, Harbor dependencies).
    py = prior / 'bin/python3'
    site = json.loads((scenario / 'site.json').read_bytes())
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'USER', 'LANG', 'LC_ALL', 'DOCKER_HOST', 'DOCKER_CONFIG') if k in os.environ}
    env['PATH'] = os.pathsep.join((str(py.parent), str(Path(site['harbor']).parent), str(Path(site['alw']).parent), env['PATH']))
    env.update(HARBOR_TELEMETRY='0', PYTHONDONTWRITEBYTECODE='1')
    for p in (base, *base.parents):
        if (p / 'scenario.json').exists() or (p / 'ledger/ledger.jsonl').exists() or p == prior:
            raise ValueError('output parent overlaps existing scenario or experiment')
    r = Path(tempfile.mkdtemp(prefix='hb-dsh-receipt.', dir=base))
    print('New receipt directory:', r, flush=True)
    product, harness, public, private = [r / k for k in ('out','fixture-harness','score','private-score')]
    for p in (product, harness, public, private):
        p.mkdir()
    expected = gds('HB' + uuid.uuid4().hex[:20]); (harness / 'fixture.gds').write_bytes(expected)
    start = harness / 'start'
    start.write_text('#!/bin/sh\nset -eu\nmkdir -p /alb-workspace/submission\ncp /opt/hb-harness/fixture.gds /alb-workspace/submission/layout.gds\n')
    start.chmod(0o700)
    def invoke(label, module, **extra):
        print(label, flush=True)
        with (r / (label + '.log')).open('xb') as log:
            subprocess.run([str(py), '-B', str(scenario / module)], env=dict(env, HB_TASK=TASK, **extra),
                           stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, check=True)
    # The unchanged transport requires a gateway address; bind, but never listen or forward upstream.
    with socket.socket() as unused:
        unused.bind(('127.0.0.1', 0))
        invoke('collect', 'run.py', HB_OUT=str(product), HB_HARNESS=str(harness), HB_MODEL='receipt-no-model',
               HB_SETTING_reasoning_effort='max', HB_SECONDS=str(int(site['reserve_seconds']) + 120),
               HB_MODEL_KEY='offline-placeholder', HB_MODEL_URL='http://host.docker.internal:%d' % unused.getsockname()[1])
    submitted = product / 'submission/layout.gds'
    meta = json.loads((product / 'meta.json').read_bytes()); audit = json.loads((product / 'hb/isolation.json').read_bytes())
    if (not meta.get('agent_started') or meta.get('timed_out') is not False or meta['agent']['returncode'] != 0
            or audit.get('network_none') is not True or submitted.resolve() != submitted or submitted.read_bytes() != expected):
        raise ValueError('controlled file did not reach normal scoring input intact')
    invoke('score', 'score.py', HB_PRODUCT=str(product), HB_OUT=str(public), HB_PRIVATE_SCORE=str(private))
    receipt = verify_receipt(private / 'verify', expected)
    result = dict(status='PASS', scope='controlled_submission_receipt', model_requests=0,
                  collected_via=meta['submission_source'], expected_sha256=hashlib.sha256(expected).hexdigest(),
                  official_receipt=receipt)
    text = json.dumps(result, indent=2); (r / 'receipt.json').write_text(text+'\n'); print(text)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, RuntimeError) as exc:
        sys.exit('STOP: ' + str(exc))
