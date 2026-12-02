DSH headless solver, using the task instruction on stdin in `/alb-workspace`.
`start` runs the launcher; `product/` holds the versioned product inputs.
The launcher's optional `plugins/cordis.patch.json` input accepts a JSON Cordis patch list of `insert` rows with unique `hb-local-*` IDs, snapshot-relative `./name.mjs` entries under `plugins/`, and optional object `config`. If absent, the standard composition is used.
The gateway model and reasoning effort are fixed by the scenario. Artifacts in
`submission/` are collected at the end of the run, including after a time limit.
