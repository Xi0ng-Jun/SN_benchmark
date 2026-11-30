"""ALW default material import uses the normal ledger, without launching either agent."""
import json
import shutil
import sys
from pathlib import Path

import pytest

from harness_builder import scenario as sc
from harness_builder.materials import Materials
from harness_builder.state import open_state

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scenarios' / 'alw'))
import init_development as init


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    alw = tmp_path / 'repo' / 'scenarios' / 'alw'
    shutil.copytree(Path(__file__).parent / 'stub_scenario', alw)
    cfg = json.loads((alw / 'scenario.json').read_text())
    cfg['models']['developer'] = cfg['models']['solver']
    for t in cfg['tasks']:
        if isinstance(t, dict) and t['id'] in cfg['split']['practice']:
            td = alw / 'tasks' / t['id']
            td.mkdir(parents=True, exist_ok=True)
            # Use an ALW task view, not the stub scenario's unrelated public files.
            for f in td.iterdir():
                assert f.is_file()
                f.unlink()
            (td / 'instruction.md').write_text('task')
            t['files'] = f"tasks/{t['id']}"
    (alw / 'scenario.json').write_text(json.dumps(cfg))
    (alw / 'facts.json').write_text(json.dumps(cfg['split']))
    monkeypatch.setattr(init, 'ALW', alw)
    base = tmp_path / 'archive'
    base.mkdir()
    def build(b, dest):
        assert b == base
        dest.mkdir()
        (dest / 'evidence').write_text('original evidence')
        (dest / 'manifest.json').write_text(json.dumps({t: {'harness_hash': init.tree_hash(
            alw / cfg['initial_harness'])} for t in cfg['split']['practice']}))
        return dest
    monkeypatch.setattr(init, 'build_materials', build)
    return alw, base, tmp_path / 'formal'


def test_import_is_recorded_before_development(prepared):
    alw, base, state = prepared
    result = init.initialize(base, state)
    s = open_state(state, sc.load(alw))
    mats = Materials(state / 'materials', s.ledger)
    assert not mats.verify() and len(mats.entries()) == 1
    assert mats.entries()[0]['hash'] == result['hash']
    assert (mats.root / result['material'] / 'evidence').read_text() == 'original evidence'
    assert 'v0' == s.repo.versions()[0]['version']
    assert s.ledger.last('dev_session_started') is None
    with pytest.raises(ValueError, match='fresh'):
        init.initialize(base, state)


def test_rejects_hidden_inputs_before_creating_state(prepared):
    alw, base, state = prepared
    t = sc.load(alw).practice[0]
    (alw / 'tasks' / t / 'tests').mkdir()
    with pytest.raises(ValueError, match='with-tests'):
        init.initialize(base, state)
    assert not state.exists()
