"""Read-only diagnosis: mocked model exit and container; no Docker, sockets, or remote calls."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ALW = Path(__file__).resolve().parents[1] / 'scenarios/alw'
sys.path.insert(0, str(ALW))
import diagnose as diag  # noqa: E402


@pytest.fixture
def setup_diag(tmp_path, monkeypatch):
    materials = tmp_path / 'pack'
    task = materials / 'p1'
    task.mkdir(parents=True)
    (task / 'metrics.json').write_text('{"score":0.1}')
    (task / 'trajectory.json').write_text('{"steps":[{}]}')
    d = tmp_path / 'scenario'
    d.mkdir()
    (d / 'facts.json').write_text('{"practice":["p1"]}')
    (d / 'scenario.json').write_text('{}')
    monkeypatch.setattr(diag, 'ALW', d)
    command = ['sh', '-c', 'use-configured-developer-command']
    scenario = SimpleNamespace(models={'developer': 'same', 'solver': 'same', 'upstream_key_env': 'SK'},
                               developer={'command': command, 'image': 'dev-image'})
    monkeypatch.setenv('SSAP_MODEL', 'same')
    monkeypatch.setenv('SK', 'private-upstream-secret')
    def load(path):
        assert path == d
        return scenario
    monkeypatch.setattr(diag, 'load', load)
    st = SimpleNamespace(ops=[], validations=[], action=None, timeout=False, requests=2,
                         fails=False, source=materials, state=tmp_path / 'fresh', model=scenario.models)
    def validate(folder):
        st.validations.append(folder)
        if sorted(p.relative_to(folder).as_posix() for p in folder.rglob('*')) != [
            'p1','p1/metrics.json','p1/trajectory.json']:
            raise ValueError('untrusted-data')
    monkeypatch.setattr(diag, 'validate_diagnostic', validate)

    class Gateway:
        @classmethod
        def from_scenario(cls, sc, log_path):
            assert sc is scenario and log_path == st.state / 'model-requests.jsonl'
            return cls()

        def start_unix(self, path):
            st.ops.append('start_unix'); st.socket = path

        def issue(self, owner, pool, model, caps):
            assert model == 'same' and owner and pool
            st.caps = caps
            st.ops.append('issue')
            return 'short-lived-key'

        def close(self, key):
            assert key == 'short-lived-key'
            st.ops.append('close')
            return {'requests':st.requests,'total_tokens':311}

        def stop_unix(self):
            st.ops.append('stop_unix')

    monkeypatch.setattr(diag, 'Gateway', Gateway)
    def run(lay, cmd, env, model_url, logs, timeout, hidden_env):
        assert cmd is command and env == {'HB_MODEL':'same', 'HB_MODEL_KEY':'short-lived-key'}
        assert hidden_env == ('SK',) and timeout == 9 and model_url == ''
        assert lay.materials == st.state / 'materials' and lay.materials != st.source
        assert not (lay.bin / 'hb').exists() and not (lay.bin / 'hb_client.py').exists()
        assert all(not list(folder.iterdir()) for folder in [lay.tasks, lay.records, lay.versions,
                                                             lay.workspace, lay.requests, lay.responses])
        assert lay.brief.read_text() == diag.BRIEF and lay.socket_dir == st.socket.parent
        assert logs == st.state / 'logs'
        st.ops.append('run')
        if st.fails:
            raise RuntimeError('untrusted-error-contains-private-data')
        if st.action:
            st.action(lay.workspace / 'answer.md')
        else:
            (lay.workspace / 'answer.md').write_text('诊断报告。\n')
        return {'result': SimpleNamespace(exit_code=0, timed_out=st.timeout, seconds=3.0)}
    def make(sc, mode):
        assert sc is scenario and mode == 'container'
        return SimpleNamespace(run=run)
    monkeypatch.setattr(diag, 'make_sandbox', make)
    st.go = lambda: diag.diagnose(st.source, st.state, seconds=9, requests=5, tokens=800)
    return st


def test_single_use_isolated_measured_diagnostic(setup_diag):
    s = setup_diag
    r = s.go()
    assert r['success'] and (s.state / r['answer']).read_text() == '诊断报告。\n'
    assert r['model'] == 'same' and r['image'] == 'dev-image'
    assert s.state.stat().st_mode & 0o777 == 0o700
    assert s.ops == ['start_unix','issue','run','close','stop_unix']
    assert s.caps == {'requests':5,'total_tokens':800}
    assert r['usage'] == json.loads((s.state / 'usage.json').read_text())
    assert s.validations == [s.source, s.state / 'materials']
    assert not s.socket.parent.exists()
    with pytest.raises(FileExistsError):
        s.go()
    assert s.ops.count('run') == 1


@pytest.mark.parametrize('reason', ['timeout','exception','no_model','empty','missing','symlink',
                                    'hardlink','fifo','oversized','wrong_encoding','upstream_key','token'])
def test_no_answer_or_secret_published_after_failure(setup_diag, reason):
    s = setup_diag
    private = s.source.parent / 'private'
    private.write_text('private-data-never-in-report')
    if reason == 'timeout': s.timeout = True
    elif reason == 'exception': s.fails = True
    elif reason == 'no_model': s.requests = 0
    else:
        s.action = {
            'empty':lambda p:p.write_text('  '), 'missing':lambda p:None,
            'symlink':lambda p:p.symlink_to(private), 'hardlink':lambda p:os.link(private,p),
            'fifo':os.mkfifo, 'oversized':lambda p:p.write_bytes(b'x'*(diag.MAX_ANSWER+1)),
            'wrong_encoding':lambda p:p.write_bytes(b'\xff'),
            'upstream_key':lambda p:p.write_text('private-upstream-secret'),
            'token':lambda p:p.write_text('short-lived-key'),
        }[reason]
    assert not s.go()['success']
    assert not (s.state/'answer.md').exists() and (s.state/'error.txt').is_file()
    for file in ('error.txt','result.json','usage.json'):
        text = (s.state/file).read_text()
        assert not any(v in text for v in ('short-lived-key','private-upstream-secret',
                                           'private-data-never','untrusted-error'))
    assert s.ops[-2:] == ['close','stop_unix']


def test_wrong_identity_or_wrong_materials_never_launch(setup_diag):
    s = setup_diag
    s.model['developer'] = 'other'
    assert not s.go()['success'] and s.ops == []
    s.state = s.source.parent/'fresh2'
    s.model['developer'] = 'same'
    (s.source/'report-from-exam').write_text('do not mount me')
    assert not s.go()['success'] and s.ops == []


def test_snapshot_with_real_pack_contract(tmp_path):
    # No stub validator: descriptor and producer must agree on the exact practice allowlist.
    tasks = json.loads((ALW / 'facts.json').read_text())['practice']
    root, snapshot = tmp_path / 'material-pack', tmp_path / 'snapshot'
    for task in tasks:
        folder = root / task
        folder.mkdir(parents=True)
        (folder / 'trajectory.json').write_text('{"steps":[{"message":"hello"}]}')
        (folder / 'metrics.json').write_text('{"score":0}')
    diag._snapshot(root, snapshot)
    assert sorted(p.relative_to(root) for p in root.rglob('*')) == sorted(
        p.relative_to(snapshot) for p in snapshot.rglob('*'))
    (root / 'answer-key.txt').write_text('exclude')
    with pytest.raises(ValueError):
        diag._snapshot(root, tmp_path / 'bad-snapshot')
    assert not (tmp_path / 'bad-snapshot').exists()


def test_refuse_overlapping_output_or_nonpositive_limits(setup_diag):
    s = setup_diag
    with pytest.raises(diag.Refused):
        diag.diagnose(s.source,s.source/'state')
    with pytest.raises(diag.Refused):
        diag.diagnose(s.source,s.state,tokens=0)
    assert not s.state.exists() and not (s.source/'state').exists()
