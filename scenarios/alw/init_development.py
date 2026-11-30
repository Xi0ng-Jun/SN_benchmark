#!/usr/bin/env python3
"""Initialize a fresh ALW development state with its default practice-only materials.

No Docker, gateway, model calls, scoring, developer session or exam. Use the ordinary
hb-host develop command on the resulting state when the researcher is ready. A failed
initialization is not a usable state. The host never needs to select individual runs.
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

from harness_builder import scenario as sc
from harness_builder.harness_repo import tree_hash
from harness_builder.materials import Materials
from harness_builder.state import open_state
from practice_materials import build_materials

ALW = Path(__file__).resolve().parent


def check_task_view(scenario, facts):
    if list(scenario.practice) != facts['practice'] or list(scenario.exam) != facts['exam']:
        raise ValueError('prepared split differs from facts; prepare ALW again')
    visible = {'instruction.md', 'instruction.zh-CN.md', 'task.toml', 'environment'}
    for task in scenario.practice:
        folder = scenario.tasks[task].files
        if folder != scenario.root / 'tasks' / task or not folder.is_dir():
            raise ValueError(f'{task}: unexpected practice folder')
        if {p.name for p in folder.iterdir()} - visible:
            raise ValueError(f'{task}: unexpected visible files; prepare without --with-tests')
        for p in folder.rglob('*'):
            if p.is_symlink() and not p.resolve(strict=True).is_relative_to(folder):
                raise ValueError(f'{task}: visible file links outside the practice folder')
    if scenario.models['solver'] != scenario.models['developer']:
        raise ValueError('this ALW experiment requires the same developer and solver model')


def initialize(base: Path, state: Path):
    scenario = sc.load(ALW)
    check_task_view(scenario, json.loads((ALW / 'facts.json').read_text()))
    base = base.resolve(strict=True)
    state = state.absolute()
    if state.exists() or state.is_symlink():
        raise ValueError('use a fresh development state, not an existing trial or exam')
    state = state.resolve()
    if state.is_relative_to(ALW.parents[1]) or state.is_relative_to(base):
        raise ValueError('state must be outside the repository and the baseline archive')
    # Stage before reserving a state: a rejected/incomplete source must not leave a usable
    # but empty state behind. Staging beside the target avoids copying the pack via /tmp.
    with tempfile.TemporaryDirectory(prefix='.hb-alw-init-', dir=state.parent) as tmp:
        pack = build_materials(base, Path(tmp) / 'practice-baseline')
        manifest = json.loads((pack / 'manifest.json').read_text())
        expected = tree_hash(scenario.initial_harness)
        if {m['harness_hash'] for m in manifest.values()} != {expected}:
            raise ValueError('historical v0 differs from the prepared starting harness')
        state.mkdir(mode=0o700)
        s = open_state(state, scenario)
        added = Materials(state / 'materials', s.ledger).add(
            pack, note=f'ALW default: all predeclared practice v0 runs, from {base}')
    return {'state': str(state), 'practice_tasks': len(scenario.practice), 'material': added['material'],
            'hash': added['hash'], 'started_development': False}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base', type=Path, required=True, help='the per-task baseline state archive')
    p.add_argument('--state', type=Path, required=True, help='new formal state, parent must exist')
    args = p.parse_args(argv)
    try:
        info = initialize(args.base, args.state)
    except (OSError, ValueError, sc.ScenarioError) as e:
        print(f'init-development: {e}', file=sys.stderr)
        return 1
    print(json.dumps(info, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
