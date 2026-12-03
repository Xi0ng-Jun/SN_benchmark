import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from harness_builder.harbor.files import job


# Execute the actual host-side agent against a local stand-in for a Harbor environment.
HARBOR = '''
import asyncio, json, os, shlex, shutil, sys
from pathlib import Path
from types import SimpleNamespace
sys.modules['harbor.agents.base'] = SimpleNamespace(BaseAgent=object)
from score_agent import SubmissionAgent
cfg = json.loads(Path(sys.argv[3]).read_bytes())
assert cfg['verifier'] == {'disable': False}
assert cfg['agents'][0]['import_path'] == 'score_agent:SubmissionAgent'
assert not any(k.startswith('HB_') for k in os.environ)
print('PRIVATE_HARBOR_LOG')
trial = Path(cfg['jobs_dir']) / cfg['job_name'] / 'trial'
agent = SubmissionAgent(); agent.logs_dir = trial / 'agent'; agent.logs_dir.mkdir(parents=True)
work = trial / 'container'; work.mkdir()
class Env:
    async def exec(self, cmd):
        verb, flag, stop, dst = shlex.split(cmd)
        assert (verb, flag, stop) == ('mkdir', '-p', '--')
        (work / dst.lstrip('/')).mkdir(parents=True, exist_ok=True)
        return SimpleNamespace(return_code=0)
    async def upload_file(self, src, dst):
        shutil.copyfile(src, work / dst.lstrip('/'))
import isolation
case = Path(cfg['tasks'][0]['path']).name
def docker(argv, **kwargs):
    if argv[:2] == ['docker','ps']:
        return 'test'
    assert argv == ['docker','inspect','test']
    return json.dumps([{'Mounts': [], 'HostConfig': {'NetworkMode':'bridge' if case == 'unsafe' else 'none','Privileged':False}}])
isolation.subprocess.check_output = docker
env = Env(); asyncio.run(agent.setup(env)); asyncio.run(agent.run('not a solver', env, SimpleNamespace()))
a = work / 'task/answer/nested/value'
value = 1 if a.exists() and a.read_text() == 'correct' else 0
error = {'message':'PRIVATE_TRIAL_ERROR'} if Path(cfg['tasks'][0]['path']).name == 'broken' else None
(trial/'result.json').write_text(json.dumps({'exception_info': error, 'verifier_result': {'rewards': {'reward': value}}}))
'''


@pytest.mark.parametrize('case', ['answer', 'empty', 'broken', 'unsafe'])
def test_score_command(tmp_path, case):
    stage = tmp_path / 'stage'
    shutil.copytree(job.HERE, stage, ignore=shutil.ignore_patterns('__pycache__'))
    task = stage / 'tasks' / case; task.mkdir(parents=True)
    (task / 'task.toml').write_text('artifacts=["/task/answer"]\n')
    fake = tmp_path / 'harbor'; fake.write_text(f'#!{sys.executable}\n' + HARBOR); fake.chmod(0o755)
    (stage / 'site.json').write_text(json.dumps(dict(harbor=str(fake), tasks_dir='tasks')))
    product, public, private = [tmp_path / name for name in ('product', 'public', 'private')]
    for folder in (product, public, private):
        folder.mkdir()
    if case == 'answer':
        content = product / 'artifacts/answer/nested/value'; content.parent.mkdir(parents=True)
        content.write_text('correct')
    proc = subprocess.run([sys.executable, '-B', str(stage / 'score.py')], env=dict(PATH=os.environ['PATH'],
        HB_PRODUCT=str(product), HB_TASK=case, HB_OUT=str(public), HB_PRIVATE_SCORE=str(private)),
        cwd=stage, capture_output=True, timeout=5)
    assert b'PRIVATE' not in proc.stdout + proc.stderr
    assert b'PRIVATE_HARBOR_LOG' in (private / 'harbor.log').read_bytes()
    if case in ('broken', 'unsafe'):
        assert proc.returncode != 0 and not list(public.iterdir())
    else:
        assert proc.returncode == 0, proc.stderr
        assert list(public.iterdir()) == [public / 'score.json']
        assert json.loads((public / 'score.json').read_bytes()) == {'score': int(case == 'answer')}
