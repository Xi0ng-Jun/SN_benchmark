"""Exercise the orchestration only. No network, Docker daemon, site, npm or model is used."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


ENTRY = Path(__file__).resolve().parents[1] / 'server-check.sh'
TASK = 'sky130-adb-ota-5t-gain40-pm60-noise50uv-pvt-layout'
TOKEN = 'TEST-not-a-real-key-87e1'


def write(p, text='', executable=False):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    if executable:
        p.chmod(0o755)


@pytest.fixture
def site(tmp_path):
    code = tmp_path / 'shipped'  # deliberately no .git
    e = code / 'experiments/alw-dsh'
    e.mkdir(parents=True)
    shutil.copy2(ENTRY, e / ENTRY.name)
    shutil.copy2(ENTRY.with_name('solver-deployment.txt'), e)
    for f in ('product/source-lock.json', 'product/stage-image.sh', 'route/probe.py', 'route/plugin-probe.py'):
        write(e / f)
    write(e / 'v0/start', executable=True)
    write(e / 'assemble.py', 'import sys;from pathlib import Path;(Path(sys.argv[1])/"harness").mkdir(parents=True)')
    write(e / 'evidence.py', 'print(\'{"status":"not-passed"}\');raise SystemExit(1)')
    write(code / 'src/harness_builder/check.py')
    write(code / 'src/harness_builder/__init__.py')
    write(code / 'src/harness_builder/__main__.py', 'import os;assert os.environ["SSAP_UPSTREAM_KEY"];print("{} ");raise SystemExit(7)')
    cli = tmp_path / 'cli'
    write(cli / 'package.json'); (cli / 'node_modules').mkdir()
    alw = tmp_path / 'alwrepo'; write(alw / 'tasks' / TASK / 'environment/Dockerfile')
    tools = tmp_path / 'site-tools'
    # Site probes and Docker must NOT even inherit the fake upstream key.
    prefix = '#!/bin/sh\nset -eu\ntest -z "${SSAP_UPSTREAM_KEY:-}${SSAP_GATEWAY:-}"\n'
    write(tools / 'alw', prefix, True)
    write(tools / 'harbor', prefix + 'echo "${HARBOR_VER:-0.24.0}"', True)
    write(tools / 'docker', prefix + '''printf '%s\\n' "$*" >> "$TRACE"
case "$1" in
context) echo unix:///tmp/mock-docker.sock;;
compose) echo 2.0.0;;
info) echo linux;;
image) echo sha256:mock;;
build) :;;
run) case "$*" in *plugin-probe.py*) exit "${PLUGIN_RC:-0}";; *) echo '{}' ;; esac;;
*) exit 99;;
esac
''', True)
    config = tmp_path / 'site.json'
    config.write_text(json.dumps({'alw_repo': str(alw), 'harbor': str(tools / 'harbor'), 'alw': str(tools / 'alw')}))
    env = dict(PATH='/usr/bin:/bin', HOME=str(tmp_path), RUN_PARENT=str(tmp_path), SITE_JSON=str(config),
               HB_PYTHON=sys.executable, SSAP_GATEWAY='https://dummy.invalid', SSAP_UPSTREAM_KEY=TOKEN,
               CLI=str(cli), TRACE=str(tmp_path / 'docker-trace'))

    def run(dest, **overrides):
        p = subprocess.run([e / ENTRY.name, dest], env={**env, **overrides}, cwd=tmp_path,
                           capture_output=True, text=True, timeout=10)
        assert TOKEN not in p.stdout + p.stderr
        return p

    return run, code


def test_stop_before_creating_unsafe_or_reused_destinations(site, tmp_path):
    run, code = site
    dest = tmp_path / 'new'
    assert run(dest, SSAP_UPSTREAM_KEY='').returncode and not dest.exists()
    existing = tmp_path / 'old'; existing.mkdir()
    assert run(existing).returncode and not list(existing.iterdir())
    for p in (code / 'new', tmp_path / 'alwrepo/new'):
        assert run(p).returncode and not p.exists()
    assert not (tmp_path / 'docker-trace').exists()


def test_wrong_harbor_stops_before_docker(site, tmp_path):
    run, _ = site; dest = tmp_path / 'new'
    assert run(dest, HARBOR_VER='0.24.0.post1').returncode
    assert (dest / 'phase').read_text().strip() == 'site-preflight'
    assert not (tmp_path / 'docker-trace').exists()


def test_offline_plugin_failure_blocks_online_and_evidence(site, tmp_path):
    run, _ = site; dest = tmp_path / 'new'
    assert run(dest, PLUGIN_RC='1').returncode
    assert (dest / 'phase').read_text().strip() == 'offline-plugin'
    assert not (dest / 'check.json').exists() and not (dest / 'evidence.json').exists()
    trace = (tmp_path / 'docker-trace').read_text()
    assert 'build --pull=false --network=none' in trace
    dep = 'ExternalAPI-Physical-Design-deepseek-v4-1-flash-volcengine-public'
    assert f'/probe/probe.py --harness /input --hb-gateway --model {dep}' in trace
    assert f'/probe/plugin-probe.py --harness /input --model {dep}' in trace and TOKEN not in trace


def test_online_failure_still_generates_evidence(site, tmp_path):
    run, _ = site; dest = tmp_path / 'new'
    assert run(dest).returncode
    assert (dest / 'check.exit').read_text().strip() == '7'
    assert json.loads((dest / 'evidence.json').read_text())['status'] == 'not-passed'
    assert 'no Git metadata' in (dest / 'code.rev').read_text()
