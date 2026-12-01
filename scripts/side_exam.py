#!/usr/bin/env python3
"""Run one harness folder on the exam tasks in a state directory of its own.

    PYTHONPATH=src python3 -B scripts/side_exam.py SCENARIO STATE HARNESS_DIR [--parallel N]
                                                   [--no-model]
    PYTHONPATH=src python3 -B scripts/side_exam.py SCENARIO STATE --show

For looking at a version while its development is still going on: that development's
state directory can hold neither a delivery check nor an exam while a session runs, and
an exam there would end the development. STATE must be a directory kept for this purpose.
The development's state directory is only read (HARNESS_DIR is copied from it).

Each exam task is run once with the copied folder, by the same runner, limits, solver
settings, scoring and invalid-run condition as the final exam; an invalid run is done
again at most ``exam.invalid_reruns`` times; a run without a score counts as
``exam.failure_score``. Records go under ``side/`` of STATE and onto its ledger as
``side_run``. Tasks that already have a counting run are skipped, so the same command
continues an interrupted sitting. One run that breaks does not stop the others; SIGINT or
SIGTERM lets the runs under way finish and starts no new one.

This is not the final exam: nothing here freezes a delivery, and the researcher sees exam
results before development has ended. Nobody who has seen them may give materials to a
later development (rule 5).

``--no-model`` runs the same folder with every model call refused at the model exit: what
it scores then does not come through the model. These runs are kept apart from the ones
with the model (same version, own rows in the summary), so both can be held in one STATE.

``--show`` prints what is on record so far and starts nothing.
"""
from __future__ import annotations

import argparse
import json
import signal
import statistics
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from harness_builder import scenario as sc
from harness_builder.gateway import Gateway
from harness_builder.runs import Runner
from harness_builder.state import State, exclusive, open_state

AREA = POOL = "side"


def attempts_by_task(state: State, version: str, model: bool = True) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for e in state.ledger.entries("side_run"):
        if e["data"]["version"] == version and e["data"].get("model_allowed", True) == model:
            out.setdefault(e["data"]["task"], []).append(e["data"])
    return out


def summary(state: State) -> dict:
    """What is on record: per version (with the model, and without it if such runs exist),
    each exam task's last attempt and the mean."""
    exam, failure = state.scenario.exam_settings, state.scenario.exam_settings["failure_score"]
    versions = []
    for e in state.ledger.entries("side_imported"):
        if e["data"]["version"] not in [v["version"] for v in versions]:
            versions.append(e["data"])
    out = {"tasks": list(state.scenario.exam), "failure_score": failure,
           "invalid_reruns": exam["invalid_reruns"], "versions": []}
    without = {e["data"]["version"] for e in state.ledger.entries("side_run")
               if not e["data"].get("model_allowed", True)}
    for v, model in [(v, m) for v in versions for m in (True, False)
                     if m or v["version"] in without]:
        done, rows, counted = attempts_by_task(state, v["version"], model), [], []
        for task in state.scenario.exam:
            tries = done.get(task, [])
            last = tries[-1] if tries else {"outcome": None, "score": None, "run": None}
            if last["outcome"] == "scored":
                counted.append(last["score"])
            elif last["outcome"] == "no_score":
                counted.append(failure)
            rows.append({"task": task, "outcome": last["outcome"], "score": last["score"],
                         "run": last["run"], "attempts": len(tries)})
        out["versions"].append({**v, "model_allowed": model, "rows": rows,
                                "counted": len(counted),
                                "mean": statistics.fmean(counted) if counted else None})
    return out


def import_harness(state: State, folder: Path) -> dict:
    """Store a copy of ``folder`` as a version; refuse if it is not what its source recorded."""
    meta = state.repo.save(folder, note=f"side exam: copy of {folder}")
    recorded = folder.with_name(folder.name + ".json")  # a version of another state directory
    source_hash = None
    if recorded.is_file():
        source_hash = json.loads(recorded.read_text())["hash"]
        if source_hash != meta["hash"]:
            raise SystemExit(f"side_exam: {folder} has hash {meta['hash']}, but {recorded} "
                             f"records {source_hash}")
    data = {"version": meta["version"], "hash": meta["hash"], "source": str(folder),
            "source_recorded_hash": source_hash}
    known = [e["data"] for e in state.ledger.entries("side_imported")]
    if data not in known:
        state.ledger.append("side_imported", **data)
    return data


def sit(state: State, gateway, version: str, parallel: int, model: bool = True) -> None:
    scenario, ledger = state.scenario, state.ledger
    reruns = scenario.exam_settings["invalid_reruns"]
    runner = Runner(state, AREA, scenario.exam, gateway=gateway, pool=POOL)
    done = attempts_by_task(state, version, model)
    halt = threading.Event()

    def one(task: str) -> None:
        attempts = done.get(task, [])
        try:
            while not halt.is_set() and (not attempts or (
                    attempts[-1]["outcome"] == "invalid" and len(attempts) <= reruns)):
                record = runner.run(task, version, model=model)
                outcome, score = "no_score", None
                if record["invalid"]["verdict"] == "invalid":
                    outcome = "invalid"
                elif record["score_result"]["exit_code"] == 0 and not record["score_result"]["timed_out"]:
                    score = scenario.score_value(runner.run_dir(record["run"]) / "score")
                    outcome = "no_score" if score is None else "scored"
                attempts.append(ledger.append(
                    "side_run", version=version, task=task, attempt=len(attempts) + 1,
                    area=runner.area, run=record["run"], outcome=outcome, score=score,
                    model_allowed=model)["data"])
                print(f"side_exam: {task} {record['run']} {outcome} {score}", flush=True)
        except Exception as e:  # this task stays without a counting run; the others go on
            ledger.append("side_error", version=version, task=task, error=repr(e),
                          model_allowed=model)
            print(f"side_exam: {task} broke: {e!r}", flush=True)
            traceback.print_exc()

    pool = ThreadPoolExecutor(max_workers=parallel)
    try:
        for future in [pool.submit(one, task) for task in scenario.exam]:
            future.result()
    finally:
        halt.set()
        pool.shutdown(wait=True, cancel_futures=True)


def _on_term(signum, frame):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise KeyboardInterrupt


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario")
    ap.add_argument("state")
    ap.add_argument("harness", nargs="?")
    ap.add_argument("--parallel", type=int, default=None,
                    help="runs at a time (default: limits.parallel_runs)")
    ap.add_argument("--no-model", action="store_true",
                    help="refuse every model call of these runs")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args(argv)
    if a.show == (a.harness is not None):
        ap.error("give HARNESS_DIR or --show, not both")
    state = open_state(a.state, sc.load(a.scenario))
    if a.show:
        print(json.dumps(summary(state), indent=1))
        return 0
    folder = Path(a.harness).resolve()
    if not folder.is_dir():
        ap.error(f"{folder}: not a directory")
    parallel = a.parallel or state.scenario.limits["parallel_runs"]
    if parallel < 1:
        ap.error("--parallel must be at least 1")
    with exclusive(state.root, "side exam"):
        imported = import_harness(state, folder)
        print(f"side_exam: {folder} is {imported['version']} ({imported['hash'][:12]}); "
              f"{len(state.scenario.exam)} exam tasks, {parallel} at a time"
              + (", every model call refused" if a.no_model else ""), flush=True)
        signal.signal(signal.SIGTERM, _on_term)
        try:
            with Gateway.from_scenario(state.scenario,
                                       log_path=state.root / "model-requests.jsonl") as gw:
                sit(state, gw, imported["version"], parallel, model=not a.no_model)
        except KeyboardInterrupt:
            print("side_exam: stopped; the same command continues it", file=sys.stderr)
            return 1
        finally:
            out = state.root / AREA
            out.mkdir(exist_ok=True)
            (out / "results.json").write_text(json.dumps(summary(state), indent=1))
    print(json.dumps(summary(state), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
