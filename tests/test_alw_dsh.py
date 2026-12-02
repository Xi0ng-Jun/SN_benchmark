"""Small host-side contract tests. No Docker, npm downloads or model calls."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / 'experiments/alw-dsh'


def test_request_audit_catches_secondary_routes_and_missing_evidence():
    issue = runpy.run_path(str(EXP / 'invalid.py'))['route_issue']
    def audit(*params, count=None):
        return issue({'requests': len(params) if count is None else count,
                      'request_params': [{'params': p, 'requests': 1} for p in params]}, 'solver')
    good = {'model': 'solver', 'thinking': {'type': 'enabled'}, 'output_config': {'effort': 'max'}}
    assert audit(good, good) is None
    assert audit(good, good | {'thinking': {'type': 'disabled'}})
    assert audit(good, good | {'model': 'different'})
    assert audit(good, None)
    assert audit(good, count=3)
    assert audit()


def test_assemble_keeps_solver_separate_from_developer_and_verifier(tmp_path):
    # Substitute a tiny source lock for this test. Never fetch or build DSH.
    exp = tmp_path / 'repo/experiments/alw-dsh'
    exp.parent.mkdir(parents=True)
    shutil.copytree(EXP, exp, ignore=shutil.ignore_patterns('__pycache__'))
    alw = tmp_path / 'repo/scenarios/alw'
    shutil.copytree(ROOT / 'scenarios/alw', alw)
    (exp / 'product/source-lock.json').write_text(json.dumps({'one.ts': hashlib.sha256(b'one').hexdigest()}))
    product = tmp_path / 'product'
    product.mkdir()
    (product / 'one.ts').write_bytes(b'one')
    (product / 'LICENSE').write_text('fixture')
    repo, dest = tmp_path / 'benchmark', tmp_path / 'candidate'
    facts = json.loads((alw / 'facts.json').read_text())
    for task in facts['practice'] + facts['exam']:
        d = repo / 'tasks' / task
        (d / 'environment').mkdir(parents=True)
        (d / 'task.toml').touch()
    tools = tmp_path / 'tools'
    tools.mkdir()
    for name in ('harbor', 'alw'):
        (tools / name).write_text('#!/bin/sh\nexit 99\n')
        (tools / name).chmod(0o755)
    cmd = [sys.executable, '-B', str(exp / 'assemble.py'), str(dest), '--product', str(product),
           '--solver-image', 'dsh-fixture', '--alw-repo', str(repo), '--developer-python', '/usr/bin/python3']
    env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ['PATH'])
    subprocess.run(cmd, check=True, env=env)
    s = json.loads((dest / 'scenario.json').read_text())
    assert s['models']['solver'] == 'ExternalAPI-Physical-Design-deepseek-v4-1-flash-volcengine-public'
    assert s['developer']['image'] == facts['site']['agent_image']
    assert json.loads((dest / 'site.json').read_text())['agent_image'] == 'dsh-fixture'
    assert set(x.name for x in (dest / 'tasks').iterdir()) == set(facts['practice'])
    assert (dest / 'score.py').read_bytes() == (alw / 'score.py').read_bytes()
    assert (dest / 'harness/start').stat().st_mode & 0o111
    assert (dest / 'container/launch.py').is_file() and (dest / 'dsh_agent.py').is_file()
    assert subprocess.run(cmd, env=env, capture_output=True).returncode != 0  # no overwrite
    (product / 'one.ts').write_text('edited')
    cmd[3] += '-different'
    assert 'not a clean v0' in subprocess.run(cmd, env=env, capture_output=True, text=True).stderr
