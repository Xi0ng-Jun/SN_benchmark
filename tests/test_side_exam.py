"""scripts/side_exam.py: one harness folder on the exam tasks, in a state directory of its own."""
import importlib.util
import json
from pathlib import Path

import pytest

from harness_builder.harness_repo import tree_hash

EXAM_TASKS = ["e1", "e2", "e3"]
spec = importlib.util.spec_from_file_location(
    "side_exam", Path(__file__).parent.parent / "scripts" / "side_exam.py")
side_exam = importlib.util.module_from_spec(spec)
spec.loader.exec_module(side_exam)


def side_runs(state):
    return [e["data"] for e in state.ledger.entries("side_run")]


def test_each_exam_task_is_run_once_and_a_second_call_adds_nothing(
        open_stub_state, make_harness, make_gateway):
    state, gw = open_stub_state(), make_gateway()
    v = side_exam.import_harness(state, make_harness("correct", model_calls=1))
    assert v["version"] == "v1" and v["source_recorded_hash"] is None
    side_exam.sit(state, gw, v["version"], parallel=2)

    runs = side_runs(state)
    assert sorted(r["task"] for r in runs) == EXAM_TASKS
    assert all(r["outcome"] == "scored" and r["score"] == 1.0 and r["attempt"] == 1
               and r["area"] == "side" for r in runs)
    records = [e["data"] for e in state.ledger.entries("run_finished")]
    assert {r["version"] for r in records} == {"v1"} and len(records) == 3
    assert all(r["solver_settings"] == dict(state.scenario.solver_settings) for r in records)
    got = side_exam.summary(state)["versions"]
    assert len(got) == 1 and got[0]["mean"] == 1.0 and got[0]["counted"] == 3

    side_exam.sit(state, gw, v["version"], parallel=2)
    assert len(side_runs(state)) == 3
    assert not state.ledger.verify()


def test_the_same_folder_can_sit_without_the_model(open_stub_state, make_harness, make_gateway):
    state, gw = open_stub_state(), make_gateway()
    v = side_exam.import_harness(state, make_harness("correct", model_calls=1,
                                                     needs_model=True))
    side_exam.sit(state, gw, v["version"], parallel=2)
    side_exam.sit(state, gw, v["version"], parallel=2, model=False)
    rows = side_exam.summary(state)["versions"]
    assert [(r["version"], r["model_allowed"], r["mean"], r["counted"]) for r in rows] == [
        (v["version"], True, 1.0, 3), (v["version"], False, 0.0, 3)]
    records = [e["data"] for e in state.ledger.entries("run_finished")]
    assert [r["model_allowed"] for r in records] == [True] * 3 + [False] * 3
    side_exam.sit(state, gw, v["version"], parallel=2, model=False)  # nothing left to run
    assert len(side_runs(state)) == 6


def test_an_invalid_run_is_done_again_and_a_run_without_score_counts_as_failure(
        open_stub_state, make_harness, make_gateway, tmp_path):
    markers = tmp_path / "markers"
    markers.mkdir()
    state, gw = open_stub_state(), make_gateway()
    v = side_exam.import_harness(state, make_harness("correct", unreachable_once=str(markers)))
    side_exam.sit(state, gw, v["version"], parallel=1)
    by_task = side_exam.attempts_by_task(state, v["version"])
    assert {t: [a["outcome"] for a in by_task[t]] for t in EXAM_TASKS} == {
        t: ["invalid", "scored"] for t in EXAM_TASKS}

    w = side_exam.import_harness(state, make_harness("unreachable"))
    side_exam.sit(state, gw, w["version"], parallel=1)
    rows = side_exam.summary(state)["versions"][1]
    assert rows["version"] == w["version"] and rows["mean"] is None and rows["counted"] == 0
    assert [r["attempts"] for r in rows["rows"]] == [2, 2, 2]  # invalid_reruns is 1


def test_a_copy_that_differs_from_what_its_source_recorded_is_refused(
        open_stub_state, make_harness, tmp_path):
    state = open_stub_state()
    versions = tmp_path / "other" / "harness" / "versions"
    versions.mkdir(parents=True)
    folder = versions / "v5"
    make_harness("correct").rename(folder)
    (versions / "v5.json").write_text(json.dumps({"version": "v5", "hash": tree_hash(folder)}))
    v = side_exam.import_harness(state, folder)
    assert v["source_recorded_hash"] == v["hash"] == tree_hash(folder)
    assert side_exam.import_harness(state, folder) == v  # the same folder again adds nothing
    assert len(state.ledger.entries("side_imported")) == 1

    (versions / "v5.json").write_text(json.dumps({"version": "v5", "hash": "0" * 64}))
    with pytest.raises(SystemExit, match="records 000"):
        side_exam.import_harness(state, folder)


def test_show_prints_the_record_and_starts_nothing(open_stub_state, stub_dir, tmp_path, capsys):
    open_stub_state()
    assert side_exam.main([str(stub_dir), str(tmp_path / "state"), "--show"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["tasks"] == EXAM_TASKS and shown["versions"] == []


def test_the_command_runs_the_sitting_and_writes_the_results(
        stub_dir, tmp_path, stub_model, make_harness, monkeypatch, capsys):
    monkeypatch.setenv("STUB_UPSTREAM_KEY", stub_model.key)
    monkeypatch.setenv("STUB_UPSTREAM_URL", stub_model.url)
    state_dir = tmp_path / "side-state"
    args = [str(stub_dir), str(state_dir), str(make_harness("correct", model_calls=1))]
    assert side_exam.main(args + ["--parallel", "3"]) == 0
    results = json.loads((state_dir / "side" / "results.json").read_text())
    assert results["versions"][0]["mean"] == 1.0
    assert [r["outcome"] for r in results["versions"][0]["rows"]] == ["scored"] * 3
    requests = [json.loads(line) for line in (state_dir / "model-requests.jsonl").read_text().splitlines()]
    assert {r["owner"] for r in requests} == {f"side/runs/r000{n}" for n in (1, 2, 3)}

    capsys.readouterr()
    assert side_exam.main(args) == 0  # nothing left to run
    assert "r0004" not in capsys.readouterr().out
    assert len(list((state_dir / "side" / "runs").iterdir())) == 3
