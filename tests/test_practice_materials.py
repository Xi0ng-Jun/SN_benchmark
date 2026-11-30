"""ALW material boundary, using only synthetic runs and the checked-in task split."""
import json
import os
import sys
from pathlib import Path

import pytest

ALW = Path(__file__).resolve().parents[1] / 'scenarios/alw'
sys.path.insert(0, str(ALW))
import practice_materials as pack  # noqa: E402

TASKS = json.loads((ALW / 'facts.json').read_text())['practice']
V0 = '3' * 64


def put(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(obj if isinstance(obj, bytes) else json.dumps(obj).encode())


@pytest.fixture
def baseline(tmp_path):
    base = tmp_path / 'base'
    for i, t in enumerate(TASKS):
        r = base / t / 'try/runs/r0001'
        a = r / 'out/harbor/hb-1234-1234567890/task__AbCD/agent'
        put(r / 'record.json', dict(task=t, run='r0001', area='try', version='v0', harness_hash=V0))
        put(r / 'out/meta.json', dict(task=t, submission_present=bool(i)))
        put(r / 'usage.json', dict(requests=1))
        put(r / 'out/hb/fixed.json', dict(agent_seconds=10800))
        put(a / 'hb/run.json', dict(returncode=0))
        put(a / 'hb/workspace/source.py', b'# generated code')
        put(a / 'hb/workspace/tests/hidden.sh', b'NEVER EXPOSE')
        put(a / 'hb/workspace/task/testbench/public.spi', b'public task file')
        put(a / 'hb/workspace/.claude/settings.json', b'NEVER EXPOSE')
        (a / 'hb/workspace/pdk').symlink_to('/opt/absent')
        put(a / 'claude-code.txt', b'raw stream')
        put(a / 'trajectory.json', {'steps': [{'step_id': 1}]})
        put(r / pack.METRICS, dict(score=0 if not i else 0.1))
        put(r / 'score/verify/summary.json', {'status': 'evaluated'})
        put(r / 'score/verify/verifier/evaluation/work/task/testbench/sim.spi', b'NEVER EXPOSE')
        put(r / 'out/hb/harbor_job.json', b'NEVER EXPOSE')
        if i:
            put(r / 'out/submission/layout.gds', b'\x00some GDS')
    put(base / 'exam-do-not-read' / 'try/runs' / 'r0001' / 'record.json', b'NEVER EXPOSE')
    return base


def test_development_policy(baseline, tmp_path):
    dest = pack.build_materials(baseline, tmp_path / 'dev')
    assert set(p.name for p in dest.iterdir()) == {'README.md', 'manifest.json', *TASKS}
    assert (dest / 'README.md').read_bytes() == (ALW / 'materials/README.md').read_bytes()
    manifest = json.loads((dest / 'manifest.json').read_text())
    for i, t in enumerate(TASKS):
        q = dest / t
        assert manifest[t]['run'] == f'{t}/try/runs/r0001'
        assert manifest[t]['harness_hash'] == V0 and manifest[t]['version'] == 'v0'
        assert manifest[t]['score'] == (0.1 if i else 0)
        assert 'workspace/pdk' in manifest[t]['omitted_workspace_entries']
        assert (q / 'workspace/source.py').is_file() and (q / 'workspace/task/testbench/public.spi').is_file()
        assert (q / 'submission/layout.gds').exists() == bool(i)
        assert (q / 'verify/summary.json').is_file()
        assert all((q / f).is_file() for f in ('record.json', 'usage.json', 'meta.json',
                   'run.json', 'fixed.json', 'claude-code.txt', 'trajectory.json', 'metrics.json'))
    assert not any(p.is_symlink() or (p.is_file() and b'NEVER EXPOSE' in p.read_bytes())
                   for p in dest.rglob('*'))


def test_diagnostic_is_existing_exact_24_file_format(baseline, tmp_path):
    dest = pack.build_materials(baseline, tmp_path / 'diag', diagnostic=True)
    assert {p.relative_to(dest).as_posix() for p in dest.rglob('*') if p.is_file()} == {
        f'{t}/{f}' for t in TASKS for f in ('trajectory.json', 'metrics.json')}
    assert pack.validate_diagnostic(dest) is None
    put(dest / 'README.md', b'x')
    with pytest.raises(ValueError):
        pack.validate_diagnostic(dest)


@pytest.mark.parametrize('failure', ['missing', 'symlink', 'duplicate_trial', 'duplicate_run', 'wrong_task',
                                      'different_v0', 'secret', 'bad_json', 'nonfinite', 'outside_score', 'fifo'])
def test_build_fails_atomically(baseline, tmp_path, monkeypatch, failure):
    # Fail on the last task, after the preceding tasks have already been staged.
    t = TASKS[-1]; r = baseline / t / 'try/runs/r0001'
    a = r / 'out/harbor/hb-1234-1234567890/task__AbCD/agent'
    if failure == 'missing': (r / 'usage.json').unlink()
    if failure == 'symlink':
        (r / 'out/harbor').rename(tmp_path / 'external')
        (r / 'out/harbor').symlink_to(tmp_path / 'external')
    if failure == 'duplicate_trial': (a.parents[1] / 'second/agent').mkdir(parents=True)
    if failure == 'duplicate_run': (r.parent / 'r0002').mkdir()
    if failure in ('wrong_task', 'different_v0'):
        p = r / 'record.json'; d = json.loads(p.read_text())
        d.update({'task': 'test-task'} if failure == 'wrong_task' else {'harness_hash': '4'*64})
        put(p, d)
    if failure == 'secret':
        monkeypatch.setenv('SSAP_UPSTREAM_KEY', 'secret-do-not-echo')
        put(a / 'hb/workspace/plot.gds', b'\x01secret-do-not-echo')
    if failure == 'bad_json': put(a / 'trajectory.json', b'not json')
    if failure == 'nonfinite': put(r / pack.METRICS, b'{"score":NaN}')
    if failure == 'outside_score': put(r / pack.METRICS, {'score': 9})
    if failure == 'fifo': os.mkfifo(a / 'hb/workspace/fifo')
    dest = tmp_path / 'bundle'
    with pytest.raises((ValueError, OSError)) as err:
        pack.build_materials(baseline, dest)
    assert 'secret-do-not-echo' not in str(err.value)
    assert not dest.exists() and not list(tmp_path.glob('.alw-pack-*'))


def test_refuses_duplicate_or_nested_destination(baseline, tmp_path):
    for dst in (tmp_path, baseline / 'new'):
        with pytest.raises(ValueError):
            pack.build_materials(baseline, dst)


@pytest.mark.parametrize('bad', ['extra_file', 'link', 'hardlink', 'symlink_root', 'empty_steps', 'key'])
def test_diag_checks_pack_given_by_researcher(tmp_path, bad):
    d = tmp_path / 'received'
    for t in TASKS:
        put(d / t / 'metrics.json', {'score': 0})
        put(d / t / 'trajectory.json', {'steps': [{'step_id': 1}]})
    q = d / TASKS[0]; tr = q / 'trajectory.json'
    if bad == 'extra_file': put(q / 'hidden', b'x')
    if bad == 'link':
        tr.rename(tmp_path / 'actual'); tr.symlink_to(tmp_path / 'actual')
    if bad == 'hardlink': os.link(tr, tmp_path / 'another')
    if bad == 'symlink_root':
        link = tmp_path / 'received-link'; link.symlink_to(d); d = link
    if bad == 'empty_steps': put(tr, {'steps': []})
    if bad == 'key': put(tr, {'steps': ['hb-' + 'x' * 43]})
    with pytest.raises((ValueError, OSError)):
        pack.validate_diagnostic(d)
