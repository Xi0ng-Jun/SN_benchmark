import asyncio
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from harness_builder.harbor.files import isolation


@pytest.mark.parametrize('fault', [None, 'network', 'privileged', 'writable', 'source', 'extra', 'missing', 'ambiguous'])
def test_audit_before_prompt(tmp_path, monkeypatch, fault):
    logs = tmp_path / 'harbor/hb-run-unit/trial/agent'
    logs.mkdir(parents=True)
    fixed = tmp_path / 'hb'
    fixed.mkdir()
    mounts = [{'Source': str(tmp_path / str(i)), 'Destination': dst, 'RW': False, 'Type': 'bind'}
              for i, dst in enumerate(sorted(isolation.INPUTS))]
    service = {'volumes': [f'{m["Source"]}:{m["Destination"]}:ro' for m in mounts]}
    (fixed / 'compose.yaml').write_text(json.dumps({'services': {'main': service}}))
    if fault == 'writable':
        mounts[0]['RW'] = True
    elif fault == 'source':
        mounts[0]['Source'] = '/unrelated'
    elif fault == 'extra':
        mounts.append(dict(mounts[0], Destination='/unexpected'))
    elif fault == 'missing':
        mounts.pop()
    mounts.append({'Source': str(logs), 'Destination': '/logs/agent', 'RW': True, 'Type': 'bind'})
    info = {'Mounts': mounts, 'HostConfig': {'NetworkMode': 'bridge' if fault == 'network' else 'none',
                                              'Privileged': fault == 'privileged'}}

    def docker(argv, **kwargs):
        if argv == ['docker', 'ps', '-q', '--filter', 'label=hb.run=hb-run-unit']:
            return 'a b' if fault == 'ambiguous' else 'a'
        assert argv == ['docker', 'inspect', 'a']
        return json.dumps([info]).encode()

    monkeypatch.setattr(isolation.subprocess, 'check_output', docker)
    monkeypatch.setitem(sys.modules, 'harbor.agents.base', SimpleNamespace(BaseAgent=object))
    spec = importlib.util.spec_from_file_location('harness_builder.harbor.files.hb_agents',
                                                  Path(isolation.__file__).with_name('hb_agents.py'))
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    solver = adapter.SolverAgent()
    solver.logs_dir = logs
    calls = []

    class Env:
        async def exec(self, command):
            calls.append(command)
            return SimpleNamespace(return_code=0)

        async def upload_file(self, src, dst):
            calls.append((src.read_bytes(), dst))

    prompt = 'task $x; (literal)\n\u7535\u8def'
    env, ctx = Env(), SimpleNamespace()
    if fault:
        with pytest.raises(RuntimeError):
            asyncio.run(solver.setup(env))
        with pytest.raises(RuntimeError, match='not passed'):
            asyncio.run(solver.run(prompt, env, ctx))
        assert calls == []
    else:
        asyncio.run(solver.setup(env))
        with pytest.raises(RuntimeError, match='not passed'):
            asyncio.run(solver.run(prompt, Env(), ctx))
        asyncio.run(solver.run(prompt, env, ctx))
        assert len(calls) == 3
        data, dst = calls[1]
        assert data == prompt.encode() and dst.startswith('/tmp/hb-instruction-')
        assert calls[2] == f'exec python3 -B /opt/hb/bin/entry.py < {dst}'
        assert all(json.loads((fixed / 'isolation.json').read_text()).values())
