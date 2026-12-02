#!/usr/bin/env python3
"""Summarize ONE check from a fresh server run. Never export prompts, tool outputs or keys."""
import json
import math
from pathlib import Path
import sys

MODEL = Path(__file__).with_name('solver-deployment.txt').read_text().strip()
FAMILY = 'deepseek-v4-1-flash'
STEPS = ('enter', 'score_empty', 'run_initial', 'score_again', 'sandbox')
ISOLATION = ('network_none', 'not_privileged', 'required_mounts_readonly', 'only_expected_mounts')


def obj(p):
    try:
        if p.resolve() == p and p.is_file() and p.stat().st_size < 8_000_000:
            value = json.loads(p.read_bytes())
            if isinstance(value, dict):
                return value
    except (OSError, ValueError):
        pass
    return {}


def trace(path):
    pending, completed, last = set(), 0, None
    if path.resolve() == path and path.is_file():
        with path.open('rb') as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except ValueError:
                    last = None
                    continue
                if not isinstance(event, dict):
                    continue
                last = event
                cid = event.get('callId')
                if not isinstance(cid, str) or not cid:
                    continue
                if event.get('type') == 'tool_call':
                    pending.add(cid)
                elif event.get('type') == 'tool_result' and cid in pending:
                    completed += int(event.get('status') == 'completed')
                    pending.remove(cid)
    return completed, bool(last and last.get('type') == 'final' and (last.get('reason') or {}).get('kind') == 'completed')


def summarize(root):
    # The entry point creates a new state; never guess between multiple runs.
    run = root / 'state/check/c0001/runs/r0001'
    out = run / 'out'
    report = obj(root / 'check.json')
    steps = {s['step']: s for s in report.get('steps', [])}
    usage = obj(run / 'usage.json'); meta = obj(out / 'meta.json')
    iso = obj(out / 'hb/isolation.json')
    metrics = obj(run / 'score/verify/verifier/evaluation/metrics.json')
    streams = list(out.glob('harbor/*/*/agent/hb/dsh.ndjson'))
    pairs, final = trace(streams[0]) if len(streams) == 1 else (0, False)
    groups = usage.get('request_params') or []
    def fixed(g):
        p = g.get('params') or {}
        return (p.get('model') == MODEL and (p.get('thinking') or {}).get('type') == 'enabled'
                and (p.get('output_config') or {}).get('effort') == 'max')
    response_models = usage.get('response_models') or []
    requests = usage.get('requests', 0)
    gds = out / 'submission/layout.gds'
    nbytes = gds.stat().st_size if gds.resolve() == gds and gds.is_file() else 0
    score = metrics.get('score')
    numeric = type(score) in (float, int) and math.isfinite(score)
    passed_steps = {k: steps.get(k, {}).get('ok') is True for k in STEPS}
    checks = {'five_steps': report.get('ok') is True and all(passed_steps.values()),
              'solver_isolation': all(iso.get(k) is True for k in ISOLATION),
              'fixed_requests': bool(groups and requests and sum(g['requests'] for g in groups) == requests and all(map(fixed, groups))),
              # Exact response ID also observed in 950 historical ALW solver responses.
              'response_model_matches': response_models in ([MODEL], [FAMILY], ['deepseek-v4-1-flash-261017']),
              'clean_gateway': usage.get('upstream_errors') == 0 and not usage.get('refused') and usage.get('in_flight_at_close') == 0,
              'completed_tool_pair': pairs > 0, 'completed_solver': meta.get('agent_started') is True and meta.get('dsh_completed') is True and final,
              'collected_nonempty_gds': meta.get('submission_present') is True and nbytes > 0,
              'official_score': numeric and metrics.get('evaluation_error') is not True and metrics.get('status') not in ('tool_error', 'interrupted'),
              'repeat_score_matches': steps.get('score_again', {}).get('same_score') is True}
    return {'status': 'PASS' if all(checks.values()) else 'NOT_VERIFIED', 'checks': checks,
            'steps': passed_steps, 'expected_request_model': MODEL,
            'response_models': response_models, 'requests': requests, 'upstream_errors': usage.get('upstream_errors'),
            'completed_tool_pairs': pairs, 'timed_out': meta.get('timed_out'), 'gds_bytes': nbytes,
            'official_score': score if numeric else None}


if __name__ == '__main__':
    result = summarize(Path(sys.argv[1]).resolve()); print(json.dumps(result, indent=2)); sys.exit(result['status'] != 'PASS')
