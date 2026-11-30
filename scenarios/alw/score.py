#!/usr/bin/env python3
"""ALW official scoring. With HB_PRIVATE_SCORE the verifier only writes in that
unmounted audit directory, then selected outcome JSONs are copied byte-for-byte to
HB_OUT/verify. A direct invocation omitting it retains the complete legacy output
in HB_OUT/verify and must not expose that directory to a developer agent.
"""
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import common as c

PUBLIC = ('summary.json', 'verifier/evaluation/metrics.json',
          'verifier/evaluation/drc/result.json', 'verifier/evaluation/lvs/result.json',
          'verifier/evaluation/area/result.json')


def project(src, dst):
    for rel in PUBLIC:
        p = src / rel
        if p != p.resolve():
            c.die('unsafe link in verifier outcome')
        if not p.exists():  # failed/incomplete scoring may not produce all outcomes
            continue
        st = p.stat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            c.die('unsafe file in verifier outcome')
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with p.open('rb') as source, target.open('xb') as dest:
            shutil.copyfileobj(source, dest)


s = c.site()
task, product, out = c.need('HB_TASK'), Path(c.need('HB_PRODUCT')), Path(c.need('HB_OUT'))
c.task_dir(s, task)
sub = product / 'submission'
# Do not resolve through an agent-created link, even when the target exists.
if sub.absolute() != sub.resolve() or sub.is_symlink():
    c.die('submission must not be a symbolic link')
private = os.environ.get('HB_PRIVATE_SCORE')
root = out if private is None else Path(private)
if private is not None:
    if (root != root.resolve() or not root.is_dir() or any(root.iterdir())
            or any(root.is_relative_to(p.resolve()) or p.resolve().is_relative_to(root)
                   for p in (product, out))):
        c.die('private score directory must be fresh, absolute and separate')
if not sub.is_dir():  # nothing handed in: the verifier receives an empty directory
    sub = root / 'no_submission'
    sub.mkdir()
cmd = [s['alw'], '--repository', s['alw_repo'], 'verify', '--task', task,
       '--submission', str(sub), '--out', str(root / 'verify'),
       '--cpus', str(s['verify_cpus']), '--memory', str(s['verify_memory'])]
if private is None:
    print('score:', ' '.join(cmd), flush=True)
    rc = subprocess.run(cmd, cwd=s['alw_repo'], stdin=subprocess.DEVNULL).returncode
else:
    with (root / 'alw.log').open('xb') as log:
        rc = subprocess.run(cmd, cwd=s['alw_repo'], stdin=subprocess.DEVNULL, stdout=log,
                            stderr=subprocess.STDOUT).returncode
c.chown_back(s, root)
if private is not None:
    project(root / 'verify', out / 'verify')
print(f'score: alw verify ended with {rc}')
sys.exit(0 if rc in (0, 1) else (rc if rc > 0 else 3))
