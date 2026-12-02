#!/usr/bin/env bash
# One real, potentially billable practice check. Never resume an existing state.
set +x
set -euo pipefail
umask 077
usage() { printf '%s\n' 'Usage: server-check.sh [NEW_ABSOLUTE_RUN_DIR]' 'Requires SSAP_GATEWAY and SSAP_UPSTREAM_KEY in the environment. See SERVER.md.'; }
die() { printf 'STOP: %s\n' "$*" >&2; exit 1; }
if [[ $# = 1 && $1 = --help ]]; then usage; exit; fi
[[ $# -le 1 ]] || { usage >&2; exit 64; }
E=$(dirname "$(realpath -e "${BASH_SOURCE[0]}")"); ROOT=$(realpath "$E/../..")
SITE=${SITE_JSON:-$HOME/autoalw/harness-builder/scenarios/alw/site.json}
# Keep credentials out of process arguments, provisioning, discovery, build and probes.
gateway=${SSAP_GATEWAY:-}; upstream_key=${SSAP_UPSTREAM_KEY:-}; unset SSAP_GATEWAY SSAP_UPSTREAM_KEY
export -n gateway upstream_key
[[ -n $gateway && -n $upstream_key ]] || die 'set SSAP_GATEWAY and SSAP_UPSTREAM_KEY via the site secret mechanism'
unset PYTHONPATH PYTHONHOME
export PYTHONDONTWRITEBYTECODE=1 HARBOR_TELEMETRY=0

# Read only these three scalar fields from the trusted site file; never source it.
site_field() { python3 -IB -c 'import json,sys; v=json.load(open(sys.argv[1])).get(sys.argv[2], ""); assert isinstance(v,str) and "\n" not in v; print(v)' "$SITE" "$1"; }
if [[ -f $SITE ]]; then
  [[ -n ${ALW_REPO:-} ]] || ALW_REPO=$(site_field alw_repo)
  harbor_site=$(site_field harbor); alw_site=$(site_field alw)
  for p in "$harbor_site" "$alw_site"; do
    if [[ $p = /* ]]; then [[ -x $p ]] || die 'stale site executable; check SITE_JSON'; PATH="$(dirname "$p"):$PATH"; fi
  done
elif [[ -n ${SITE_JSON:-} ]]; then die 'SITE_JSON is not a file'; fi
[[ -d ${ALW_REPO:-} ]] || die 'set ALW_REPO or supply a valid site.json'
ALW_REPO=$(realpath -e "$ALW_REPO")
old_root=$(realpath -m "$HOME/autoalw/harness-builder")
base=${RUN_PARENT:-/localdata/$(id -un)}
if [[ $# = 1 ]]; then
  [[ $1 = /* && ! -e $1 && ! -L $1 ]] || die 'run directory must be an absolute path that does not exist'
  base=$(dirname "$1")
fi
[[ -d $base ]] || die 'run parent directory missing; set RUN_PARENT to an existing private scratch area'
base=$(realpath -e "$base")
ancestor=$base
while [[ $ancestor != / ]]; do
  [[ ! -e $ancestor/ledger/ledger.jsonl && ! -e $ancestor/scenario.json ]] || die 'run directory must be outside existing state and scenario trees'
  ancestor=$(dirname "$ancestor")
done
for protected in "$ROOT" "$ALW_REPO" "$old_root"; do
  [[ $base/ != "$protected/"* ]] || die 'run directory must be outside both repositories and the old experiment'
done
if [[ $# = 1 ]]; then R=$base/$(basename "$1"); mkdir -m 700 -- "$R"; else R=$(mktemp -d "$base/hb-dsh-check.XXXXXXXX"); fi
printf 'R=%s\n' "$R"
phase() { printf '%s\n' "$1" > "$R/phase"; printf '[server-check] %s\n' "$1" >&2; }
trap 'rc=$?; if ((rc)); then printf "STOP (exit %s): see %s/phase and private logs; no automatic retry.\n" "$rc" "$R" >&2; fi' EXIT
# Exact deployment used by the control ALW scenario. The family name is not this site's API route.
read -r DEPLOYMENT < "$E/solver-deployment.txt"
phase site-preflight
printf 'Solver deployment: %s\n' "$DEPLOYMENT"
for p in docker harbor alw; do command -v "$p" >/dev/null || die "$p unavailable"; done
if [[ -n ${HB_PYTHON:-} ]]; then candidates=("$HB_PYTHON"); else
  candidates=("$old_root/.venv/bin/python3" "$(dirname "$(command -v harbor)")/python3" python3.12 python3)
fi
PY=''
for p in "${candidates[@]}"; do
  if "$p" -IB -c 'import sys; sys.exit(sys.version_info < (3,12))' >/dev/null 2>&1; then PY=$(command -v "$p"); break; fi
done
[[ -n $PY ]] || die 'Python >=3.12 required; set HB_PYTHON'
mkdir "$R/bin"; ln -s "$PY" "$R/bin/python3"; export PATH="$R/bin:$PATH"
TASK=sky130-adb-ota-5t-gain40-pm60-noise50uv-pvt-layout
[[ -f $ALW_REPO/tasks/$TASK/environment/Dockerfile ]] || die 'practice task Dockerfile missing in ALW_REPO'
for p in evidence.py assemble.py route/probe.py route/plugin-probe.py product/stage-image.sh; do
  [[ -r $E/$p ]] || die "incomplete code package: missing $p"
done
[[ -x $E/v0/start ]] || die 'incomplete code package: v0/start not executable'
# Make provenance explicit in .git-less code packages; never walk into a parent Git checkout.
revision() { if [[ -e $1/.git ]] && command -v git >/dev/null; then git -C "$1" rev-parse HEAD; else printf 'unavailable (no Git metadata)\n'; fi; }
revision "$ROOT" > "$R/code.rev"; revision "$ALW_REPO" > "$R/alw.rev"
( cd "$ROOT"; sha256sum experiments/alw-dsh/server-check.sh experiments/alw-dsh/product/source-lock.json src/harness_builder/check.py ) > "$R/code.sha256"
python3 -V > "$R/python.version"
[[ $(harbor --version) = 0.24.0 ]] || die 'Harbor CLI must report exactly 0.24.0'
printf '0.24.0\n' > "$R/harbor.version"
alw --repository "$ALW_REPO" verify --help >/dev/null
# Harbor and the Docker client must use the same local daemon (Unix socket + bind mounts).
[[ $(uname -s) = Linux && -z ${DOCKER_CONTEXT:-} ]] || die 'use native Linux and the local Docker context (unset DOCKER_CONTEXT)'
endpoint=${DOCKER_HOST:-$(docker context inspect --format '{{(index .Endpoints "docker").Host}}')}
[[ $endpoint = unix:///* ]] || die 'remote Docker daemon unsupported'
export DOCKER_HOST="$endpoint"
docker compose version --short > "$R/compose.version"; docker info --format '{{.OSType}}' > "$R/docker.os"
[[ $(<"$R/docker.os") = linux ]] || die 'Linux daemon required'
NODE=node:24.20.0-bookworm-slim; BASE=ssap-alw-agent:2.1.302
for pair in "node $NODE" "base $BASE"; do
  docker image inspect --format '{{.Id}}' "${pair#* }" > "$R/${pair%% *}.id" || die "preload ${pair#* } first"
done
# A unique tag, independent of the supplied directory's basename.
IMG=hb-alw-dsh:check-$(python3 -IB -c 'import uuid; print(uuid.uuid4().hex)')
printf '%s\n' "$IMG" > "$R/solver-image.tag"
carrier=(docker run --pull=never --rm --user "$(id -u):$(id -g)" --env HOME=/tmp --entrypoint sh)
if [[ -n ${CLI:-} ]]; then
  CLI=$(realpath -e "$CLI"); [[ -f $CLI/package.json && -d $CLI/node_modules ]] || die 'invalid CLI package directory'
else
  phase provision-pinned-npm
  mkdir "$R/npm"
  # Only the new prefix is exposed. No operator HOME, registry configuration, site or secrets.
  "${carrier[@]}" -v "$R/npm:/npm" "$NODE" -ec '
    test "$(node -v)" = v24.20.0
    npm pack --registry=https://registry.npmjs.org --pack-destination=/tmp @deepseek-ai/dsh@0.2.2-rc.3 >/dev/null
    tgz=/tmp/deepseek-ai-dsh-0.2.2-rc.3.tgz
    node -e '\''const fs=require("node:fs"),{createHash}=require("node:crypto");if(createHash("sha512").update(fs.readFileSync(process.argv[1])).digest("base64")!=="S+4oUYVKWuc1SCMMp1mpUa2llxVy0o9gIgp7TDg/Ea7PuvXVkAfnykqSH1/oDXVB+y5VzEm0QIJulo1LIB3qRg==")process.exit(1)'\'' "$tgz"
    npm install --registry=https://registry.npmjs.org --global --prefix=/npm --no-fund --no-audit "$tgz"
  ' > "$R/npm.log" 2>&1
  CLI=$R/npm/lib/node_modules/@deepseek-ai/dsh
fi
phase stage-runtime
"${carrier[@]}" --network none -v "$CLI:/cli:ro" -v "$E/product:/stage:ro" -v "$R:/run-output" \
  "$NODE" -ec 'test "$(node -v)" = v24.20.0; sh /stage/stage-image.sh /cli /run-output/context' > "$R/stage.log" 2>&1
phase build-solver-image
docker build --pull=false --network=none -t "$IMG" "$R/context" > "$R/build.log" 2>&1
docker image inspect --format '{{.Id}}' "$IMG" > "$R/solver-image.id"
phase assemble-fresh-scenario
S=$R/scenario
python3 -B "$E/assemble.py" "$S" --product "$R/context/check-product" --solver-image "$IMG" \
  --alw-repo "$ALW_REPO" --solver-model "$DEPLOYMENT" > "$R/assemble.log" 2>&1
probe=(docker run --rm --pull=never --network none --entrypoint python3 -e PYTHONPATH=/hb-src
       -v "$ROOT/src:/hb-src:ro" -v "$E/route:/probe:ro" -v "$S/harness:/input:ro" "$IMG" -B)
phase offline-route
"${probe[@]}" /probe/probe.py --harness /input --hb-gateway --model "$DEPLOYMENT" > "$R/offline-route.json" 2> "$R/route.log"
phase offline-plugin
"${probe[@]}" /probe/plugin-probe.py --harness /input --model "$DEPLOYMENT" > "$R/offline-plugin.json" 2> "$R/plugin.log"
phase one-online-practice-check
# Only this invocation receives the site credentials. Never print command/environment values.
check_rc=0
SSAP_GATEWAY="$gateway" SSAP_UPSTREAM_KEY="$upstream_key" PYTHONPATH="$ROOT/src" \
  python3 -B -m harness_builder --scenario "$S" --state "$R/state" check --task "$TASK" --seconds 1800 \
  --sandbox container --fail-fast > "$R/check.json" 2> "$R/check.log" || check_rc=$?
unset gateway upstream_key
printf '%s\n' "$check_rc" > "$R/check.exit"
phase site-evidence
evidence_rc=0
python3 -B "$E/evidence.py" "$R" > "$R/evidence.json" 2> "$R/evidence.log" || evidence_rc=$?
((check_rc == 0)) || die 'one-task check failed; inspect evidence.json and private check.log'
((evidence_rc == 0)) || die 'insufficient acceptance evidence; inspect evidence.json and evidence.log'
phase complete
printf 'Single practice check passed: %s/evidence.json\n' "$R"
