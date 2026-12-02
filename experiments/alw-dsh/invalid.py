#!/usr/bin/env python3
"""Original verifier/infra criteria, plus an independent audit of forwarded solver settings."""
import json
import os
from pathlib import Path
import subprocess
import sys


def route_issue(usage, model):
    groups = usage.get('request_params') or []
    if not groups or sum(g['requests'] for g in groups) != usage.get('requests'):
        return 'incomplete gateway request accounting'
    for group in groups:
        params = group.get('params') or {}
        if (params.get('model') != model or (params.get('output_config') or {}).get('effort') != 'max'
                or (params.get('thinking') or {}).get('type') != 'enabled'):
            return 'gateway did not observe the fixed model and max effort on every request'
    return None


def main():
    rc = subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('alw_invalid.py'))]).returncode
    if rc or os.environ.get('HB_NO_MODEL'):
        return rc
    run = Path(os.environ['HB_RUN'])
    meta = json.loads((run / 'out/meta.json').read_text())
    if meta.get('refused'):
        return 0
    msg = route_issue(json.loads((run / 'usage.json').read_text()), meta['model'])
    if msg:
        print(msg)
        return 10
    return 0


if __name__ == '__main__':
    sys.exit(main())
