# DSH editable source snapshot (headless, 0.2.2-rc.3)

The saved harness contains real upstream TypeScript, **not** compiled JS, a mock agent, a PNPM store or a symlink to an installation. `source-lock.json` lists SHA-256 for every baseline source file. The upstream release is [deepseek-ai/deepseek-harness, dsh-v0.2.2-rc.3](https://github.com/deepseek-ai/deepseek-harness/tree/38a6a5c965aa99ab525161efb7cc5cf1fe62fced), commit `38a6a5c965aa99ab525161efb7cc5cf1fe62fced` (Git tree `77ab54bbce37988207baa603b1d39aa9db9aeaaa`). The CLI and all 7 selected DSH dependency packages must identify as exactly `0.2.2-rc.3`.

### Prepare the editable product

Run in Bash on Linux; `HARNESS` is the existing new harness folder, `product` must **not** exist. Use Node 24.20.0. Run from the benchmark repository root.

```sh
P=$PWD/experiments/alw-dsh/product
: "${HARNESS:?set absolute path to your harness}"
T=$(mktemp -d)
git clone --depth 1 --no-checkout --branch dsh-v0.2.2-rc.3 \
  https://github.com/deepseek-ai/deepseek-harness.git "$T/release"
node "$P/prepare.mjs" --git "$T/release" "$HARNESS/product"
```

`--git` accepts an existing checkout at the pinned HEAD; it exports the committed blobs, not dirty working files. Alternatively, `node "$P/prepare.mjs" --npm "$CLI" "$HARNESS/product"` uses the **same file pins** from an npm release installed as described below. Only do this once to seed the editable baseline. The solver loads the current saved version, not these pristine files on every run. Developer edits or added relative `.ts` imports in the mapped source trees take effect the next time the launcher runs, without `pnpm`, `tsc`, write access to the snapshot, or a rebuild.

### Package the immutable runtime on a preparation machine

Use a **trusted, clean** Linux glibc environment matching the target architecture and Node version. The host adapter requires Python 3.9+, GNU tar and Node; the final image requires compatible glibc/libstdc++, Python 3, and site ALW tools. Either point `CLI` at a clean verified matching existing dedicated/global-style installation (read-only), or create a **new prefix**, never modify the user's prefix/profile. This provisioning step needs network and enough disk for the native closure. Do not parallelize full workspace installs/builds on a small WSL instance.

```sh
P=$PWD/experiments/alw-dsh/product
BUILD=$(mktemp -d)
# Optional if an exact verified installation is available; otherwise provision:
BASE=https://registry.npmjs.org
curl -fsSL "$BASE/@deepseek-ai/dsh/-/dsh-0.2.2-rc.3.tgz" -o "$BUILD/cli.tgz"
SRI='S+4oUYVKWuc1SCMMp1mpUa2llxVy0o9gIgp7TDg/Ea7PuvXVkAfnykqSH1/oDXVB+y5VzEm0QIJulo1LIB3qRg=='
test "$(openssl dgst -sha512 -binary "$BUILD/cli.tgz" | openssl base64 -A)" = "$SRI" || exit 1
npm install --global --prefix "$BUILD/prefix" --registry "$BASE" --no-audit --no-fund "$BUILD/cli.tgz"
CLI=$BUILD/prefix/lib/node_modules/@deepseek-ai/dsh

python3 "$P/probe.py" --node "$(command -v node)" --npm "$CLI"
sh "$P/stage-image.sh" "$CLI" "$BUILD/context"
```

The tarball SRI pins the CLI, **not** every transitive dependency: a new `npm install` can resolve newer third-party/vendor packages within upstream's ranges. For replay distribute the exact `runtime.tar` + recorded `runtime.sha256` or the final image, not just the npm command. The staging script archives the package directory only; never supply a home, profile or repository directory. Required host and image space: a local runtime measured ~1.2 GB uncompressed; allow several GB for tar, image and build layers. Keep all those artifacts outside the versioned harness.

```sh
# Preload both base images on the build server. Use pinned image digests in production.
docker image inspect node:24.20.0-bookworm-slim ssap-alw-agent:2.1.302 >/dev/null
IMG=hb-alw-dsh:0.2.2-rc.3
docker build --network=none --pull=false \
  --build-arg BASE_IMAGE=ssap-alw-agent:2.1.302 \
  --build-arg NODE_IMAGE=node:24.20.0-bookworm-slim -t "$IMG" "$BUILD/context"
docker run --rm --network=none --entrypoint python3 "$IMG" /opt/hb-dsh/probe.py --image-entry
docker image inspect --format '{{.Id}}' "$IMG"
# Optional version/entry smoke against the actual readonly saved harness mounted by Docker:
docker run --rm --network=none --mount "type=bind,src=$HARNESS,dst=/h,readonly" \
  -e HB_HARNESS=/h --entrypoint /opt/hb-dsh/bin/dsh-from-snapshot "$IMG" --version
```

This extends the **actual ALW execution image**; if the site's Harbor task images are separate from the developer/agent base, build each task execution image with this layer (or equivalent COPY from the built image) and test `/opt/hb-dsh/bin/dsh-from-snapshot` *inside the actual task environment*. Just tagging the developer image does not install anything in Harbor containers. Developer needs no dependencies to edit the sources. Direct developer-side DSH execution requires the same layer; otherwise use the ordinary `run` operation. Do not mount the user's NPM install, home, keys or editable tooling into a real trial.

### Entry contract and supported edits

`HB_HARNESS=/absolute/snapshot /opt/hb-dsh/bin/dsh-from-snapshot --profile headless ...` forwards every CLI argument unchanged, keeps the solver workspace CWD, and reads `$HB_HARNESS/product` on each invocation. The **caller** supplies the fresh DSH home, route, permission/approval settings, metering and egress isolation. No such policy is provided by this loader. Source runs as ordinary trusted product code *within* the trial sandbox. Never run an untrusted edited snapshot unrestricted on the host.

`layout.mjs` maps shipped CLI, agent loop (including the actual `ReactLoopAgent` turn/step/request logic), headless runner/startup, Bash tool, basic compaction, agent instructions, system-prompt assembly and tool presentation. Paths preserve their real upstream layout; `source-lock.json` names the 36 baseline files. Node's synchronous module hooks redirect those package JS entries to the corresponding TS modules and transform source bytes on demand. Virtual module URLs are anchored in the immutable installed package for dependency and DSH profile resolution; stack source URLs point to the edited snapshot. The shim exposes upstream Cordis's runtime-erased `FiberState` const enum from its own shipped declaration; it does not implement an agent. Nothing overwrites the installed packages. Missing imported `.ts` modules fail; there is no fallback to their packaged source/lib.

**Not a full monorepo build**: other package implementations, bundled resources, native add-ons, third-party dependencies and frontend artifacts stay at the frozen package versions in the runtime layer. No new npm dependencies, TSX, type-checking, asset bundling, cross-package const-enum inlining or upstream plugin/build tooling is promised. A newly added file must actually be imported. `import.meta.url` and ordinary filesystem reads refer to the immutable package location; use TS modules/relative imports for new snapshot code, not a new runtime package resource. Extending the supported package mapping/ABI requires researcher review, new pins, regression probes and a new image.

### What was tested locally

All 36 pinned SHA-256 values were independently matched against the upstream GitHub archive at the pinned commit. Linux x64, Node `v24.20.0`, read-only use of the matching npm installation and disposable credentials-free homes: `probe.py --node /usr/bin/node --npm "$DSH_INSTALL_DIR"` passed. Serial subprocesses used at most 256 MiB **V8 old-space** (not a total RSS limit). Baseline returned `0.2.2-rc.3` and the real headless help. In a copied snapshot, a marker and `exit(73)` inside `ReactLoopAgent.turn()` ran during an actual headless task before its first model call. A broken required loop module gave exit 1 and its diagnostic, not the known-good compiled agent. These controls are **not** ALW/LLM results. No model, full workspace build, Docker image validation, or solver score is implied. The local WSL Docker integration/daemon was unavailable; the Dockerfile repeats the controls in the target image at build time.
