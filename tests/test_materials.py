"""Materials stay as added and are accepted only before development starts."""
import os

import pytest

from harness_builder.ledger import Ledger
from harness_builder.materials import Materials, MaterialsError


@pytest.fixture
def ledger(tmp_path):
    return Ledger(tmp_path / "ledger")


@pytest.fixture
def materials(tmp_path, ledger):
    return Materials(tmp_path / "materials", ledger)


def test_additions_are_separate_and_recorded(materials, tmp_path):
    src = tmp_path / "notes"
    (src / "sub").mkdir(parents=True)
    (src / "a.md").write_text("first")
    (src / "sub" / "b.txt").write_text("second")
    one = materials.add(src, note="from the researcher")
    f = tmp_path / "paper.txt"
    f.write_text("a paper")
    two = materials.add(f)
    tip = tmp_path / "tip from another model"
    tip.write_text("check the units")
    three = materials.add(tip)
    assert [one["material"], two["material"], three["material"]] == [
        "0001-notes", "0002-paper.txt", "0003-tip-from-another-model"]
    assert (materials.root / "0001-notes" / "sub" / "b.txt").read_text() == "second"
    assert (materials.root / "0002-paper.txt" / "paper.txt").read_text() == "a paper"
    assert not os.access(materials.root / "0001-notes" / "a.md", os.W_OK)
    assert [e["material"] for e in materials.entries()] == [
        "0001-notes", "0002-paper.txt", "0003-tip-from-another-model"]
    assert materials.verify() == []
    (src / "a.md").write_text("changed at the source")
    assert materials.verify() == []  # the material is a copy


def test_changes_to_materials_are_found(materials, tmp_path):
    src = tmp_path / "notes"
    src.mkdir()
    (src / "a.md").write_text("first")
    materials.add(src)
    x = tmp_path / "x.md"
    x.write_text("x")
    materials.add(x, name="x")
    p = materials.root / "0001-notes" / "a.md"
    os.chmod(p.parent, 0o755)
    os.chmod(p, 0o644)
    p.write_text("edited")
    os.chmod(materials.root / "0002-x", 0o755)
    (materials.root / "0002-x" / "x.md").unlink()
    (materials.root / "0003-sneaked-in").mkdir()
    problems = materials.verify()
    assert any("0001-notes" in p and "changed" in p for p in problems)
    assert any("0002-x" in p for p in problems)
    assert any("0003-sneaked-in" in p and "not on record" in p for p in problems)


def test_missing_source_is_refused(materials, tmp_path):
    with pytest.raises(MaterialsError):
        materials.add(tmp_path / "nope")


def test_nothing_is_added_once_development_has_started(materials, ledger, tmp_path):
    f = tmp_path / "paper.txt"
    f.write_text("a paper")
    materials.add(f)
    assert not materials.locked()
    ledger.append("dev_session_started", session="s0001")
    assert materials.locked()
    with pytest.raises(MaterialsError, match="no longer accepted"):
        materials.add(f, note="one more")
    ledger.append("dev_session_finished", session="s0001", seconds=1)
    with pytest.raises(MaterialsError, match="no longer accepted"):  # also between sessions
        materials.add(f)
    assert [e["material"] for e in materials.entries()] == ["0001-paper.txt"]
    assert materials.verify() == []
