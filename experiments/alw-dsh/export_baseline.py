#!/usr/bin/env python3
"""Read-only, field-allowlisted export of the ALW v0 practice baseline, in a text envelope."""
import base64
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys
import tarfile


def export(root):
    root = root.resolve(strict=True)
    files = {}

    def safe(rel):
        p = root / rel
        if p.resolve() != p or not p.is_relative_to(root):
            raise ValueError('unsafe path: ' + str(rel))
        return p

    def read(rel, optional=False):
        p = safe(rel)
        if optional and not p.exists():
            return {}
        return json.loads(p.read_bytes())

    def store(name, data):
        files[name] = (json.dumps(data, indent=1, sort_keys=True, allow_nan=False) + '\n').encode()

    def keep(obj, keys):
        return {k: obj[k] for k in keys.split() if k in obj}

    if safe('baseline.exit').read_text().strip() != '0':
        raise ValueError('baseline.exit is not 0')
    base = read('baseline.json'); cfg = read('scenario/scenario.json'); lock = read('state/split.lock.json')
    tasks = cfg['split']['practice']; ver = read('state/harness/versions/v0.json'); seen = set()
    if len(tasks) != len(set(tasks)) or len(tasks) != 12 or set(tasks) != set(lock['split']['practice']) or base['without_valid_run']:
        raise ValueError('practice split or completed baseline does not match')
    provenance = {k:safe(k).read_text().strip() for k in ('code.rev','alw.rev','solver-image.id')}
    store('provenance.json', dict(provenance, practice=tasks, split_hash=lock['hash'], v0_hash=ver['hash'],
          solver=cfg['models']['solver'], solver_settings=cfg['solver_settings'], limits=cfg['limits'], baseline_exit=0))
    missing = []; slots = {}; attempts = []
    for row in base['runs']:
        rid = row['run']; task = row['task']
        if (not re.fullmatch(r'r[0-9]+',rid) or rid in seen or task not in tasks or row['repeat'] != 1
                or row['version'] != 'v0' or row['area'] != 'dev'):
            raise ValueError('unexpected baseline index entry')
        seen.add(rid); d = Path('state/dev/runs') / rid
        r = read(d/'record.json'); u = read(d/'usage.json'); m = read(d/'out/meta.json', True)
        s = read(d/'score/verify/verifier/evaluation/metrics.json', True)
        if (r['task'],r['run'],r['pool'],r['version'],r['harness_hash'],r['invalid']['verdict']) != (task,rid,'baseline','v0',ver['hash'],row['invalid']):
            raise ValueError('run does not match baseline index: ' + rid)
        g = safe(d/'out/submission/layout.gds'); n = g.stat().st_size if g.is_file() else 0
        h = hashlib.sha256()
        if n:
            with g.open('rb') as f:
                for block in iter(lambda:f.read(1<<20),b''): h.update(block)
        score = s.get('score'); agent = m.get('agent') or {}
        if type(score) not in (float,int) or not math.isfinite(score):
            score = None; missing.append(rid + ':official_score')
        if not m or m.get('timed_out') is None: missing.append(rid + ':agent_timeout')
        item = dict(keep(row,'run task area version attempt repeat invalid'), score=score, gds_bytes=n,
                    gds_sha256=h.hexdigest() if n else None, solver_timed_out=m.get('timed_out'),
                    run=rid, run_result=keep(r['run_result'],'started seconds exit_code timed_out'),
                    score_result=keep(r['score_result'],'started seconds exit_code timed_out'),
                    solver=keep(m,'model agent_seconds harbor_seconds agent_started dsh_completed harbor_exit_code submission_present'),
                    agent=keep(agent,'seconds final_reason_kind returncode'),
                    official=keep(s,'status score_valid submission_present artifact_contract_complete evaluation_error scoring_version original_spec_passed'),
                    verifier_gds_sha256=((s.get('snapshot_hashes') or {}).get('submission') or {}).get('layout.gds'),
                    stages={k:v.get('status') for k,v in s.get('stages',{}).items() if isinstance(v,dict)},
                    usage=keep(u,'requests input_tokens output_tokens total_tokens cache_read_tokens cache_write_tokens response_models upstream_errors in_flight_at_close seconds wait_seconds'))
        store(f'attempts/{rid}.json',item); slots.setdefault(task,[]).append((row['attempt'],rid)); attempts.append(item)
    if set(slots) != set(tasks): raise ValueError('not all 12 practice tasks present')
    final = {t:max(a)[1] for t,a in slots.items()}
    store('index.json',dict(final_attempt_by_task=final, attempts=len(attempts), missing_fields=missing))
    return files


def envelope(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w:xz') as tar:
        for name,data in sorted(files.items()):
            header=tarfile.TarInfo(name); header.size=len(data); header.mode=0o600
            tar.addfile(header,io.BytesIO(data))
    data=buf.getvalue(); return hashlib.sha256(data).hexdigest()+'\n'+base64.encodebytes(data).decode('ascii')


if __name__ == '__main__':
    if len(sys.argv)!=2: sys.exit('usage: export_baseline.py FORMAL_RUN_DIR')
    sys.stdout.write(envelope(export(Path(sys.argv[1]))))
