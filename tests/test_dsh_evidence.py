"""Server verdicts are conservative even if the framework reports ok or zero score."""
import json
from pathlib import Path
import runpy

E = Path(__file__).resolve().parents[1] / 'experiments/alw-dsh'


def test_one_task_evidence(tmp_path):
    e = runpy.run_path(str(E / 'evidence.py'))
    root = tmp_path.resolve(); run = root / 'state/check/c0001/runs/r0001'; out = run / 'out'
    def put(p, text):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if isinstance(text, str) else json.dumps(text))
    get = lambda: e['summarize'](root)
    assert get()['status'] == 'NOT_VERIFIED'
    model = e['MODEL']
    put(root / 'check.json', dict(ok=True, steps=[dict(ok=True, step=k, same_score=True) for k in e['STEPS']]))
    params = dict(model=model, thinking={'type': 'enabled'}, output_config={'effort': 'max'})
    usage = dict(requests=2, response_models=[model], request_params=[dict(params=params,requests=2)], upstream_errors=0, refused={}, in_flight_at_close=0)
    put(run / 'usage.json', usage)
    put(run / 'score/verify/verifier/evaluation/metrics.json', dict(score=0))
    put(out / 'meta.json', dict(agent_started=True, dsh_completed=True, submission_present=True))
    put(out / 'hb/isolation.json', dict.fromkeys(e['ISOLATION'], True))
    trace = out / 'harbor/job/trial/agent/hb/dsh.ndjson'
    events = [dict(type='tool_call', callId='a', input='SECRET'),dict(type='tool_result',callId='a',status='completed', result='SECRET'),dict(type='final',reason={'kind':'completed'})]
    put(trace, '\n'.join(map(json.dumps, events)))
    put(out / 'submission/layout.gds', 'nonempty fixture')
    assert get()['status'] == 'PASS' and 'SECRET' not in json.dumps(get())
    short = e['FAMILY']
    put(run / 'usage.json', usage | dict(response_models=[short]))
    assert get()['status'] == 'PASS' and get()['response_models'] == [short]
    put(run / 'usage.json', usage | dict(request_params=[dict(params=params | {'model': short}, requests=2)]))
    assert not get()['checks']['fixed_requests']
    put(run / 'usage.json', usage | dict(response_models=['deepseek-v4-1-flash-261017']))
    assert get()['checks']['response_model_matches']
    for names in ([], [model, short], ['deepseek-v4-1-flash-999999'], ['other']):
        put(run / 'usage.json', usage | dict(response_models=names))
        assert not get()['checks']['response_model_matches']
    put(out / 'submission/layout.gds', '')
    events[1]['callId'] = 'b'; put(trace, '\n'.join(map(json.dumps, events)))
    r = get(); assert r['status'] == 'NOT_VERIFIED'
    assert not any(r['checks'][k] for k in ('response_model_matches', 'completed_tool_pair','collected_nonempty_gds'))


def test_solver_inspection(tmp_path):
    assess = runpy.run_path(str(E / 'transport/isolation.py'))['assess']
    trial = tmp_path / 'trial'; expect = {'/opt/harness':tmp_path / 'snapshot'}
    mounts = [dict(Destination='/opt/harness',Source=str(expect['/opt/harness']),Type='bind',RW=False),
              dict(Destination='/logs/agent',Source=str(trial/'agent'),Type='bind',RW=True)]
    info = dict(HostConfig=dict(NetworkMode='none',Privileged=False),Mounts=mounts)
    assert all(assess(info,expect,trial).values())
    mounts[0]['RW'] = True; mounts[1]['Source'] = '/var/run/docker.sock'; info['HostConfig']['NetworkMode'] = 'bridge'
    assert sum(assess(info,expect,trial).values()) == 1
