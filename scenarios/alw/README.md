# ALW scenario

AnalogLayoutWorld as a scenario for `harness_builder` (interface: `docs/scenario-interface.md`).

| File | What it is |
|---|---|
| `facts.json` | the researcher's facts: practice and exam tasks, groups, limits, solver settings, exam settings, programs and image on this site |
| `prepare.py` | writes `site.json`, `scenario.json` and `tasks/` from `facts.json` and the benchmark checkout (none of the three is in git) |
| `run.py` | run command: one Harbor trial, the harness's `start` in place of Claude Code |
| `score.py` | score command: `alw verify` on `<product>/submission` |
| `enter.py` | enter command: a command in the task's container, no agent, no network |
| `invalid.py` | invalid-run condition; a run made without the model (`HB_NO_MODEL`) is not judged by the conditions about the model service |
| `container/` | mounted into the task container by `run.py`: the entry that runs `start`, and the launcher that applies the fixed solver settings |
| `harness/` | the starting harness: Claude Code as it is |
| `materials/` | what the researcher tells the developer agent about the operations |

Needs on the machine: the benchmark checkout, Docker, `harbor`, `alw`, the agent image
named in `facts.json`.

In `facts.json`, `developer.effort` and the optional positive integer `developer.max_output_tokens`
configure the developer's Claude Code invocation (`--effort` and `CLAUDE_CODE_MAX_OUTPUT_TOKENS`).
The latter requests a per-response limit, not a total session budget or a guarantee that the upstream
service accepts that many tokens. Neither option changes `solver_settings`.

## What the developer sees

For a new state directory, the practice baseline no longer needs the import described
below: `hb-host baseline` runs v0 on the practice tasks straight into the developer's
records (see `docs/scenario-interface.md`, section 8). `practice_materials.py` and
`init_development.py` are kept because the state of the first round was built with them.

Initialize a **new** external state after finalizing the split and settings and running `prepare.py` without `--with-tests`:

```sh
PYTHONPATH=src python3 -B scenarios/alw/init_development.py --base "$BASE" --state "$STATE"
```

`BASE` is the host's collection of 12 finished, trusted, quiescent per-task v0 states (one `try/runs/r0001` each). The initializer registers one hashed, read-only material in the normal ledger. It does **not** start either agent. Use the normal host `develop` command with that state later; do not import the material again. Never mount the original state collection.

- `/tasks`: public instructions and environment for the practice tasks. No hidden verifier inputs, test tasks or validation tasks.
- `/materials`: the operations guide plus the practice baseline evidence selected by `practice_materials.py`: original trajectories, Claude logs, run metadata and usage, solver workspace and submission, official metrics and available summary/DRC/LVS/area outcome JSON. A manifest identifies each source run, harness hash and skipped workspace entries. Links, caches and credential-like files are not a prerequisite for reproducing a run and are not exported. Unexpected inputs or detected credentials can refuse the import; inspect the host archive, do not weaken the allowlist. This is not a sanitizer for arbitrary uploads.
- `/records`: new development operations, not historical states. Framework-driven scoring keeps the complete verifier work directory/log unmounted under `STATE/private-scoring`, publishing only unchanged official outcome files. Direct standalone scoring without `HB_PRIVATE_SCORE` retains legacy full output and must not be mounted.
- Neither a researcher's diagnosis, the prior answer checklist, test-derived findings nor the independent model's answer is included by default.

## Optional independent diagnosis (before development)

```sh
PYTHONPATH=src python3 -B scenarios/alw/diagnose.py --materials "$PACK" --state "$NEW_DIAG"
```

`PACK` is the already prepared directory with exactly one trajectory and one metrics JSON for each practice task. To reconstruct it from a trusted baseline if lost, run `python3 -B scenarios/alw/practice_materials.py "$BASE" "$PACK" --diagnostic` with a new destination. This **narrower** pack deliberately has no guide, workspace, rubric or answers. The prepared developer model must equal the solver model. It receives only this read-only evidence and a neutral question, in the normal network-isolated container with a metered Unix model gateway and no run/score/enter operations. Defaults: 1,800 s, 80 requests, 3,000,000 total tokens (gateway caps apply between requests). No hardware run or exam is started. The host stores `result.json`, `usage.json`, and, upon success, `answer.md`. On failure check `error.txt`; never resume the same paid state automatically. Do not export private scratch or logs.

Known limit: fixed solver settings are applied by `container/claude`, which `start` is told
to use. A `start` that launched the product another way would not get them.
