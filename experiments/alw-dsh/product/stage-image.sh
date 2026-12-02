#!/bin/sh
# Prepare a private, minimal Docker context using a clean, dedicated npm installation
# in global-style layout (the dependency closure is under the CLI package directory).
set -eu
[ "$#" = 2 ] || { echo 'usage: stage-image.sh CLI_DIRECTORY NEW_CONTEXT' >&2; exit 64; }
P=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
CLI=$(realpath "$1")
mkdir -- "$2"
CTX=$(realpath "$2")
case "$CTX/" in "$CLI/"*) echo 'build context cannot be under the runtime' >&2; exit 1;; esac
# Check source pins and layout before archiving. Does not change the supplied install.
node "$P/prepare.mjs" --npm "$CLI" "$CTX/check-product"
python3 - "$CLI" <<'PY'
from pathlib import Path
import os,sys
root=Path(sys.argv[1]); nm=root/'node_modules'
if not nm.is_dir(): raise SystemExit('use npm install --global --prefix NEW_PREFIX, not a hoisted local install')
for d,dirs,files in os.walk(root):
    for name in dirs+files:
        p=Path(d)/name
        if p.is_symlink() and (Path(os.readlink(p)).is_absolute() or not p.resolve(strict=True).is_relative_to(root)):
            raise SystemExit(f'nonportable dependency link: {p}')
        if name in {'.git','.npmrc','.env','.credentials.yaml'}:
            raise SystemExit(f'unexpected private metadata in package installation: {p}')
PY
# The byte digest locks the entire actual installed dependency closure incl. native code.
# GNU tar streams the archive serially, without compression or an additional file-tree copy.
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C "$CLI" -cf "$CTX/runtime.tar" .
cp "$P/Dockerfile" "$P/layout.mjs" "$P/run.mjs" "$P/prepare.mjs" "$P/probe.py" "$P/source-lock.json" "$P/bin/dsh-from-snapshot" "$CTX/"
(cd "$CTX" && sha256sum runtime.tar > runtime.sha256)
printf 'Runtime archive lock in %s/runtime.sha256. Record this and built image ID with results.\n' "$CTX"
