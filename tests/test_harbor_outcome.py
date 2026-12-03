import json
import os

import pytest

from harness_builder.harbor.files.outcome import publish


@pytest.fixture
def dirs(tmp_path):
    trial = tmp_path / 'private/trial'
    (trial / 'verifier').mkdir(parents=True)
    out = tmp_path / 'public'
    out.mkdir()
    (trial / 'result.json').write_text(json.dumps({'exception_info': None,
        'private': 'private trial data', 'verifier_result': {'rewards': {'reward': 0, 'extra': 123}}}))
    return trial, out


def test_publish_zero_excludes_private_data(dirs):
    trial, out = dirs
    (trial / 'verifier/private.log').write_text('private log data')
    publish(trial, out)
    assert list(out.iterdir()) == [out / 'score.json']
    assert json.loads((out / 'score.json').read_bytes()) == {'score': 0}


def test_configured_reward_and_explicit_public_file(dirs):
    trial, out = dirs
    (trial / 'verifier/report').write_bytes(b'\x00exact\xff')
    publish(trial, out, reward_key='extra', public_files=['report', 'missing'])
    assert (out / 'verifier/report').read_bytes() == b'\x00exact\xff'
    assert not (out / 'verifier/missing').exists()
    assert json.loads((out / 'score.json').read_bytes()) == {'score': 123}


@pytest.mark.parametrize('bad', ['symlink', 'hardlink', '../result.json', 'error', 'no_reward', 'nonfinite', 'bool'])
def test_no_fabricated_score_or_disclosure(dirs, bad):
    trial, out = dirs
    result = trial / 'result.json'
    report = trial / 'verifier/report'
    if bad == 'symlink':
        report.symlink_to(result)
    elif bad == 'hardlink':
        private = trial / 'private'; private.write_bytes(b'private')
        os.link(private, report)
    elif bad in ('error', 'no_reward', 'nonfinite', 'bool'):
        obj = json.loads(result.read_bytes())
        if bad == 'error':
            obj['exception_info'] = {'message': 'failed'}
        else:
            obj['verifier_result']['rewards']['reward'] = {'no_reward': None, 'nonfinite': float('nan'), 'bool': True}[bad]
        result.write_text(json.dumps(obj))
    with pytest.raises(ValueError):
        publish(trial, out, public_files=[bad if bad.startswith('..') else 'report'])
    assert not list(out.iterdir())
