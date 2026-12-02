"""Exercise the model-free operator orchestration with fake subprocess boundaries only."""
import hashlib
import json
from pathlib import Path
import runpy
import sys


def test_control(tmp_path, monkeypatch):
    exp = Path(__file__).resolve().parents[1] / 'experiments/alw-dsh'
    monkeypatch.syspath_prepend(str(exp))
    mod = runpy.run_path(str(exp / 'receipt_check.py'))
    prior = tmp_path / 'hb-dsh-check.prior'
    (prior / 'scenario').mkdir(parents=True)
    (prior / 'scenario/site.json').write_text(json.dumps(dict(harbor='/bin/harbor',alw='/bin/alw',reserve_seconds=900)))
    (prior / 'evidence.json').write_text('{"requests":64,"completed_tool_pairs":71}')
    monkeypatch.setenv('RUN_PARENT',str(tmp_path)); monkeypatch.setenv('SSAP_UPSTREAM_KEY','not-for-child')
    monkeypatch.setattr(sys, 'argv', ['receipt_check.py'])
    seen = []
    def fake(argv, *, env, **kwargs):
        assert 'SSAP_UPSTREAM_KEY' not in env
        seen.append(Path(argv[-1]).name); out = Path(env['HB_OUT'])
        if seen == ['run.py']:
            h = Path(env['HB_HARNESS']); data = (h / 'fixture.gds').read_bytes()
            assert data.startswith(b'\x00\x06\x00\x02') and data.endswith(b'\x00\x04\x04\x00')
            assert '/alb-workspace/submission/layout.gds' in (h / 'start').read_text()
            (out / 'submission').mkdir(); (out / 'submission/layout.gds').write_bytes(data)
            (out / 'hb').mkdir(); (out / 'hb/isolation.json').write_text('{"network_none":true}')
            (out / 'meta.json').write_text(json.dumps(dict(agent_started=True,timed_out=False,agent={'returncode':0},submission_source='mock')))
        else:
            assert seen == ['run.py','score.py'] and 'HB_MODEL_KEY' not in env
            data = (Path(env['HB_PRODUCT']) / 'submission/layout.gds').read_bytes()
            audit = Path(env['HB_PRIVATE_SCORE']) / 'verify/verifier/evaluation'
            sub = audit / 'snapshot/submission'; sub.mkdir(parents=True); (sub / 'layout.gds').write_bytes(data)
            (audit / 'metrics.json').write_text(json.dumps(dict(submission_present=True,snapshot_hashes={'submission':{'layout.gds':hashlib.sha256(data).hexdigest()}})))
    monkeypatch.setattr(mod['subprocess'], 'run', fake)
    mod['main']()
    receipt, = tmp_path.glob('hb-dsh-receipt.*/receipt.json')
    assert json.loads(receipt.read_bytes())['status'] == 'PASS' and seen == ['run.py','score.py']
