"""Field-only historical comparison. No model, subprocess, environment or transcript access."""
import json
import re
import sys
from pathlib import Path
from export_baseline import envelope


def read(p):
    if p != p.resolve() or not p.is_file():
        return {}
    return json.loads(p.read_bytes())


def fields(obj, keys):
    return {k: obj[k] for k in keys.split() if k in obj and type(obj[k]) in (str, int, float, bool)}


def settings(obj):
    return fields(obj or {}, 'reasoning_effort max_output_tokens')


def audit(d, task):
    rec = read(d/'record.json'); meta = read(d/'out/meta.json'); u = read(d/'usage.json')
    if rec and rec.get('task') != task:
        raise ValueError('task mismatch: ' + task)
    fixed = read(d/'out/hb/fixed.json'); job = read(d/'out/hb/harbor_job.json')
    agents = job.get('agents') or [{}]; a = agents[0]; kw = a.get('kwargs', {})
    launches = []
    for p in sorted((d/'out/harbor').glob('*/*/agent/hb/claude_launches.jsonl')):
        if p == p.resolve() and p.is_file():
            for line in p.read_bytes().splitlines():
                if line.strip(): launches.append(settings(json.loads(line).get('settings')))
    groups = []
    for g in u.get('request_params', []):
        p = g.get('params') or {}
        groups.append(dict(n=g['requests'], params=fields(p,'model max_tokens'),
                           thinking=fields(p.get('thinking') or {},'type budget_tokens'),
                           output=fields(p.get('output_config') or {},'effort')))
    metrics = read(d/'score/verify/verifier/evaluation/metrics.json')
    return dict(run=d.name, found=dict(record=bool(rec),meta=bool(meta),usage=bool(u),fixed=bool(fixed),job=bool(job)),
                record=fields(rec,'run_seconds version harness_hash'), verdict=(rec.get('invalid') or {}).get('verdict'),
                declared=settings(rec.get('solver_settings')), meta=fields(meta,'model agent_seconds task_agent_seconds run_limit_seconds reserve_seconds agent_image'),
                meta_settings=settings(meta.get('settings')), fixed=settings(fixed.get('settings')), launches=launches,
                job_agent=fields(a,'model_name override_timeout_sec'), job_kwargs=fields(kw,'version reasoning_effort'),
                job_env=fields(a.get('env') or {},'CLAUDE_CODE_MAX_OUTPUT_TOKENS CLAUDE_CODE_EFFORT_LEVEL'),
                requests=u.get('requests'), response_models=u.get('response_models'), request_params_recorded='request_params' in u,
                wire_groups=groups, official=fields(metrics,'scoring_version score'))


def export(old, new):
    old=old.resolve(strict=True);new=new.resolve(strict=True)
    tasks=read(new/'scenario/scenario.json')['split']['practice']; rows=read(new/'baseline.json')['runs']
    if len(set(tasks))!=12 or len(tasks)!=12 or not all(re.fullmatch(r'sky130-[a-z0-9-]+',t) for t in tasks):
        raise ValueError('unexpected practice split')
    data={}
    for t in tasks:
        legacy=audit(old/t/'try/runs/r0001',t); current=[]
        for row in rows:
            if row['task']!=t: continue
            rid=row['run']; assert re.fullmatch(r'r[0-9]+',rid) and row['area']=='dev' and row['version']=='v0'
            current.append(audit(new/'state/dev/runs'/rid,t))
        data[t]=dict(claude=legacy,dsh=current)
    if not any(v['claude']['found']['record'] or v['claude']['found']['meta'] for v in data.values()):
        raise ValueError('no old practice records under OLD/<task>/try/runs/r0001; check OLD path')
    return envelope({'conditions.json':json.dumps(data,sort_keys=True,indent=1).encode()})


if __name__=='__main__':
    sys.stdout.write(export(*map(Path,sys.argv[1:])))
