#!/usr/bin/env bash
# First formal session only. Never resume, re-run a baseline, or open the exam.
set -euo pipefail
unset PYTHONOPTIMIZE
umask 077
root=$(git rev-parse --show-toplevel); cd "$root"
R=/localdata/$(id -un); B=$R/hb-alw-dsh-formal-01; D=$B/dev-launch
: "${SSAP_GATEWAY:?restore baseline environment}" "${SSAP_UPSTREAM_KEY:?restore baseline environment}"
export SSAP_GATEWAY SSAP_UPSTREAM_KEY
[[ $(cat "$B/code.rev") = f22d8218610c6659b0f723e381efd2558c39afaa && $(cat "$B/baseline.exit") = 0 ]] || { echo 'Wrong formal state or unfinished baseline' >&2; exit 1; }
C=$(PYTHONPATH=experiments/alw-dsh python3 -B -c 'import sys;from pathlib import Path;from receipt_check import select;print(select(Path(sys.argv[1]),None))' "$R")
export PATH="$C/bin:$PATH"; PY=$C/bin/python3
"$PY" -B - "$B" <<'PY'
import json,sys
from pathlib import Path
b=Path(sys.argv[1]); read=lambda p:json.loads((b/p).read_bytes()); cfg=read('scenario/scenario.json');lock=read('state/split.lock.json');base=read('baseline.json')
assert lock['hash']=='33a3762d6d73688bb10415c58d7ab78eca258b286fd242e759933b1fe37cdec4' and all(sorted(cfg['split'][k])==lock['split'][k] for k in ('practice','exam')), 'split changed'
assert read('state/harness/versions/v0.json')['hash']=='dabd6037dc1fcbe106124f95e0f4ef0f066f9fd0bae94a398f5566ba887bab8b', 'wrong v0'
assert not base['without_valid_run'] and {r['task'] for r in base['runs'] if r['invalid']=='valid' and r['version']=='v0'}==set(cfg['split']['practice']), 'baseline incomplete'
with (b/'state/ledger/ledger.jsonl').open() as f:
    for l in f: assert json.loads(l)['kind'] not in ('dev_session_started','exam_started'), 'existing session; will not resume'
PY
docker info >/dev/null
mkdir "$D" # one-shot guard; retained even on failure
rev=$(git rev-parse HEAD); echo "$rev" >"$D/host.rev"
git archive "$rev" src | tar -x -C "$D"
export PYTHONPATH="$D/src" PYTHONDONTWRITEBYTECODE=1; unset PYTHONOPTIMIZE
cd "$D"
cmd=("$PY" -B -m harness_builder --scenario "$B/scenario" --state "$B/state")
"${cmd[@]}" limits dev_seconds=172800 'dev_budget={"requests":12000}' >limits.json
"$PY" -B -c 'import json,sys; l=json.load(open(sys.argv[1]))["limits"]; assert l["dev_seconds"]==172800 and l["dev_budget"]=={"requests":12000}' "$B/scenario/scenario.json"
nohup "$PY" -B "$root/experiments/alw-dsh/watch-development.py" "$B" "${cmd[@]}" </dev/null >launch.log 2>&1 &
echo "$!" >pid; printf 'Development submitted: supervisor PID=%s, directory=%s\n' "$!" "$D"
