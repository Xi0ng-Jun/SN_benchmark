import json
import os
import shutil
import subprocess
import sys

import pytest

from harness_builder.harbor.files import job


HARBOR = '''
import asyncio, json, os, shlex, subprocess, sys
from pathlib import Path
from types import SimpleNamespace
sys.modules['harbor.agents.base'] = SimpleNamespace(BaseAgent=object)
from enter_agent import CommandAgent
import isolation
cfg = json.loads(Path(sys.argv[3]).read_bytes())
assert cfg['verifier'] == {'disable': True}
assert cfg['agents'] == [{'import_path': 'enter_agent:CommandAgent'}]
assert not any(k.startswith('HB_') for k in os.environ)
service = json.loads(Path(cfg['environment']['extra_docker_compose'][0]).read_bytes())['services']['main']
assert service['cpus'] == 2 and service['mem_limit'] == '512m'
vol, = service['volumes']; work, dst, mode = vol.rsplit(':', 2)
assert dst == '/hb-work' and mode == 'rw'
logs = Path(cfg['jobs_dir']) / cfg['job_name'] / 'trial' / 'agent'; logs.mkdir(parents=True)
mounts = [{'Source': work, 'Destination': dst, 'RW': Path(work).name != 'wrong-mode', 'Type':'bind'},
          {'Source': str(logs), 'Destination':'/logs/agent', 'RW':True, 'Type':'bind'}]
def docker(argv, **kwargs):
    if argv[:2] == ['docker','ps']:
        return 'test'
    assert argv == ['docker','inspect','test']
    return json.dumps([{'Mounts': mounts, 'HostConfig': {'NetworkMode':'none','Privileged':False}}])
isolation.subprocess.check_output = docker
class Env:
    async def exec(self, cmd, cwd):
        assert cwd == dst
        rc = subprocess.run(cmd.replace('/logs/agent/', shlex.quote(str(logs)) + '/'), shell=True, cwd=work).returncode
        return SimpleNamespace(return_code=rc)
env, agent = Env(), CommandAgent(); agent.logs_dir = logs
asyncio.run(agent.setup(env)); asyncio.run(agent.run('unused', env, SimpleNamespace()))
print('private harbor chatter')
'''


@pytest.mark.parametrize('bad_mount', [False, True])
def test_enter_exchange_and_exit(tmp_path, bad_mount):
    stage = tmp_path / 'stage'
    shutil.copytree(job.HERE, stage, ignore=shutil.ignore_patterns('__pycache__'))
    task = stage / 'tasks/sample'; task.mkdir(parents=True)
    (task / 'task.toml').write_text('[environment]\ncpus=2\nmemory_mb=512\n')
    fake = tmp_path / 'harbor'; fake.write_text(f'#!{sys.executable}\n' + HARBOR); fake.chmod(0o755)
    (stage / 'site.json').write_text(json.dumps(dict(harbor=str(fake), tasks_dir='tasks')))
    work = tmp_path / ('wrong-mode' if bad_mount else 'exchange dir'); work.mkdir()
    name = 'input file $literal;'
    (work / name).write_bytes(b'\x00\xffresult')
    cmd = 'import sys,pathlib; p=pathlib.Path; b=p(sys.argv[1]).read_bytes(); p("result").write_bytes(b); sys.stdout.buffer.write(b); sys.stderr.buffer.write(b[::-1]); sys.exit(7)'
    proc = subprocess.run([sys.executable, '-B', str(stage / 'enter.py'), sys.executable, '-c', cmd, name],
                          env=dict(PATH=os.environ['PATH'], HB_TASK='sample', HB_WORK=str(work)), capture_output=True, timeout=5)
    if bad_mount:
        assert proc.returncode == 125 and not (work / 'result').exists()
    else:
        assert proc.returncode == 7, proc.stderr
        assert proc.stdout == (work / 'result').read_bytes() == b'\x00\xffresult'
        assert proc.stderr == proc.stdout[::-1]
