#!/usr/bin/env python3
"""No paid requests. Exercise fresh TS snapshots with clean HOME and no service credentials."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--npm', type=Path, default=Path('/opt/hb-dsh/runtime'))
p.add_argument('--node', default='/opt/hb-dsh/bin/node')
p.add_argument('--image-entry', action='store_true', help='test the installed fixed launcher')
a = p.parse_args()
cli = a.npm.resolve()
command = (['/opt/hb-dsh/bin/dsh-from-snapshot'] if a.image_entry else
           [a.node, '--max-old-space-size=256', str(HERE/'run.mjs'), str(cli)])

with tempfile.TemporaryDirectory(prefix='hb-dsh-probe-') as tmp:
    root = Path(tmp)
    subprocess.run([a.node, str(HERE/'prepare.mjs'), '--npm', str(cli), str(root/'product')], check=True)
    def run(*args):
        with tempfile.TemporaryDirectory(dir=root) as home:
            env = dict(PATH='/usr/bin:/bin', HOME=home, DSH_HOME=home+'/dsh', HB_HARNESS=tmp,
                       DSH_TELEMETRY_DISABLED='1', DEEPSEEK_BASE_URL='http://127.0.0.1:1')
            return subprocess.run([*command, *args], cwd=home, env=env, capture_output=True, text=True, timeout=30)
    def expect(test, result):
        if not test:
            raise SystemExit(f'unexpected status {result.returncode}: {result.stdout[-1500:]}\n{result.stderr[-3000:]}')
    r = run('--version'); expect(r.returncode == 0 and r.stdout.strip() == '0.2.2-rc.3', r)
    r = run('--profile','headless','--help'); expect(r.returncode == 0 and '--approval-policy' in r.stdout, r)
    print('PASS pristine CLI version + full headless help')
    agent = root/'product/packages/core/agent-loop/src/agent.ts'
    pristine = agent.read_text()
    sig = 'private async turn(): Promise<boolean> {'
    if pristine.count(sig) != 1: raise SystemExit('wrong baseline agent turn')
    task = ['--profile','headless','--json','--approval-policy','never','probe']
    # Exit before model dispatch, but only *inside* the first real driver turn.
    agent.write_text(pristine.replace(sig, sig + '\n    process.stderr.write("HB_REAL_TURN\\n"); process.exit(73);'))
    r = run(*task); expect(r.returncode == 73 and 'HB_REAL_TURN' in r.stderr, r)
    print('PASS edited agent turn executed (marker + status 73)')
    agent.write_text(pristine + '\nthrow new Error("HB_REQUIRED_LOOP_FAILED");\n')
    r = run(*task); expect(r.returncode == 1 and 'HB_REQUIRED_LOOP_FAILED' in r.stderr and 'agent-loop' in r.stderr, r)
    print('PASS broken agent-loop rejected, no fallback (status 1)')
