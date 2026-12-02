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
# The slim Node carrier has no Python. Check links without following directory links.
node --input-type=module - "$CLI" <<'JS'
import { readdirSync, readlinkSync, realpathSync, statSync } from 'node:fs'
import { isAbsolute, join, relative } from 'node:path'
const root = realpathSync(process.argv[2]);
if (!statSync(join(root, 'node_modules'), {throwIfNoEntry:false})?.isDirectory())
  throw Error('use npm install --global --prefix NEW_PREFIX, not a hoisted local install');
function walk(dir) {
  for (const entry of readdirSync(dir, {withFileTypes:true})) {
    const p = join(dir, entry.name);
    if (['.git','.npmrc','.env','.credentials.yaml'].includes(entry.name))
      throw Error('unexpected private metadata in package installation: ' + p);
    if (entry.isSymbolicLink()) {
      const rel = relative(root, realpathSync(p));
      if (isAbsolute(readlinkSync(p)) || rel === '..' || rel.startsWith('../'))
        throw Error('nonportable dependency link: ' + p);
    } else if (entry.isDirectory()) walk(p);
    else if (!entry.isFile()) throw Error('unexpected special file: ' + p);
  }
}
walk(root);
JS
# The byte digest locks the entire actual installed dependency closure incl. native code.
# GNU tar streams the archive serially, without compression or an additional file-tree copy.
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C "$CLI" -cf "$CTX/runtime.tar" .
cp "$P/Dockerfile" "$P/layout.mjs" "$P/run.mjs" "$P/prepare.mjs" "$P/probe.py" "$P/source-lock.json" "$P/bin/dsh-from-snapshot" "$CTX/"
(cd "$CTX" && sha256sum runtime.tar > runtime.sha256)
printf 'Runtime archive lock in %s/runtime.sha256. Record this and built image ID with results.\n' "$CTX"
