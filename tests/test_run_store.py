"""Shared storage of run results: verification, reuse and complete inventories."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from municipal_framework import run_store

FINGERPRINT = "a" * 64
OUTPUTS = {"annual.csv", "validation.json"}
STATES = {"complete"}


def _finished_run(out, state="complete"):
    result_dir = run_store.start(out, FINGERPRINT)
    (result_dir / "annual.csv").write_text("year\n2025\n", encoding="utf-8")
    run_store.write_json(result_dir / "validation.json", {"status": state})
    run_store.record(
        out, FINGERPRINT, state=state, execution={"offline": False}, analytical_files=OUTPUTS
    )
    return result_dir


def _reused(out, **changes):
    options = {"states": STATES, "execution": {"offline": True}, "analytical_files": OUTPUTS}
    return run_store.reuse_recorded(out, FINGERPRINT, **{**options, **changes})


def test_untouched_run_is_reused_with_the_record_of_the_new_execution(tmp_path):
    result_dir = _finished_run(tmp_path)
    before = json.loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
    after = _reused(tmp_path)
    assert after["analytical_files"] == before["analytical_files"]
    assert after["artifact_fingerprint"] != before["artifact_fingerprint"]
    assert json.loads((result_dir / "execution.json").read_text(encoding="utf-8")) == {
        "offline": True
    }
    # The refreshed record is consistent, so the run can be reused again.
    assert run_store.verify_existing(tmp_path, FINGERPRINT) == after
    assert not list(tmp_path.rglob("*.partial"))


@pytest.mark.parametrize("name", ["annual.csv", "validation.json", "execution.json"])
@pytest.mark.parametrize("damage", ["changed", "missing"])
def test_changed_or_missing_file_prevents_reuse(tmp_path, name, damage):
    path = _finished_run(tmp_path) / name
    if damage == "changed":
        path.write_text("{}\n", encoding="utf-8")
    else:
        path.unlink()
    assert _reused(tmp_path) is None


def test_file_added_by_the_system_does_not_matter(tmp_path):
    (_finished_run(tmp_path) / ".DS_Store").write_bytes(b"finder")
    assert _reused(tmp_path) is not None
    assert ".DS_Store" not in run_store.verify_checkpoint(tmp_path)[2]


def test_parallel_writes_leave_one_complete_file(tmp_path):
    path = tmp_path / "checkpoint.json"
    values = [{"run": number, "text": "x" * 20_000} for number in range(40)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda value: run_store.write_json(path, value), values))
    assert json.loads(path.read_text(encoding="utf-8")) in values
    assert [item.name for item in tmp_path.iterdir()] == ["checkpoint.json"]


def test_unlisted_file_prevents_reuse_and_is_gone_after_a_new_start(tmp_path, caplog):
    extra = _finished_run(tmp_path) / "old.csv"
    extra.write_text("left over\n", encoding="utf-8")
    assert _reused(tmp_path) is None
    assert "old.csv" in caplog.text
    run_store.start(tmp_path, FINGERPRINT)
    assert not extra.exists()


@pytest.mark.parametrize(
    "change",
    [
        {"state": "validation_failed"},
        {"validation_status": "complete_with_limitations"},
        {"fingerprint": "b" * 64},
        {"result_directory": "../elsewhere"},
        {"files": {}},
        {"files": None},
        {"analytical_files": {"annual.csv": "0" * 64}},
        {"analytical_files": None},
    ],
)
def test_contradicting_checkpoint_is_not_reused(tmp_path, change):
    _finished_run(tmp_path)
    path = tmp_path / "checkpoint.json"
    checkpoint = json.loads(path.read_text(encoding="utf-8"))
    run_store.write_json(path, {**checkpoint, **change})
    assert _reused(tmp_path) is None


@pytest.mark.parametrize("content", ["", "{", "[]", "null"])
def test_unreadable_checkpoint_means_a_new_calculation(tmp_path, content):
    _finished_run(tmp_path)
    (tmp_path / "checkpoint.json").write_text(content, encoding="utf-8")
    assert _reused(tmp_path) is None


def test_failed_run_and_run_without_a_required_file_are_not_reused(tmp_path):
    _finished_run(tmp_path, state="validation_failed")
    assert _reused(tmp_path) is None
    assert _reused(tmp_path, states={"validation_failed"}) is not None
    assert _reused(
        tmp_path, states={"validation_failed"}, analytical_files=OUTPUTS | {"new.csv"}
    ) is None


def test_record_refuses_an_incomplete_or_larger_output(tmp_path):
    result_dir = run_store.start(tmp_path, FINGERPRINT)
    (result_dir / "surprise.csv").write_text("x\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"missing=\['annual.csv'.*unexpected=\['surprise.csv'\]"):
        run_store.record(
            tmp_path, FINGERPRINT, state="complete", execution={}, analytical_files=OUTPUTS
        )
    assert not (tmp_path / "checkpoint.json").exists()
