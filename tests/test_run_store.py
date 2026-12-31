"""Shared storage of run results: verification, reuse and complete inventories."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from municipal_framework import run_store

FINGERPRINT = "a" * 64
OUTPUTS = {"annual.csv", "validation.json"}
STATES = {"complete"}


def _finished_run(out, state="complete"):
    result_dir = run_store.start(out)
    (result_dir / "annual.csv").write_text("year\n2025\n", encoding="utf-8")
    run_store.write_json(result_dir / "validation.json", {"status": state})
    _record(result_dir, state)
    return out / "results" / FINGERPRINT


def _record(new, state="complete"):
    return run_store.record(
        new, FINGERPRINT, state=state, execution={"offline": False}, analytical_files=OUTPUTS
    )


def _reused(out, states=STATES, required=OUTPUTS):
    return run_store.reuse_recorded(
        out, FINGERPRINT, states=states, execution={"offline": True}, analytical_files=required
    )


def _contents(out):
    return {path: path.read_bytes() for path in out.rglob("*") if path.is_file()}


def test_reuse_renews_only_the_record_of_the_execution(tmp_path):
    result_dir = _finished_run(tmp_path)
    before = _contents(tmp_path)
    assert _reused(tmp_path)["files"].keys() == OUTPUTS | {"execution.json"}
    run_store.verify_checkpoint(tmp_path)
    after = _contents(tmp_path)
    assert after.keys() == before.keys()
    assert {path for path in after if after[path] != before[path]} == {
        result_dir / "execution.json",
        tmp_path / "checkpoint.json",
    }
    assert json.loads(after[result_dir / "execution.json"]) == {"offline": True}


@pytest.mark.parametrize("record", ['{"offline": "another run"}', None])
def test_record_that_does_not_match_is_replaced_without_a_new_calculation(tmp_path, record):
    path = _finished_run(tmp_path) / "execution.json"
    path.unlink() if record is None else path.write_text(record, encoding="utf-8")
    with pytest.raises(ValueError, match="hash differs|inventory differs"):
        run_store.verify_checkpoint(tmp_path)
    assert _reused(tmp_path) is not None
    run_store.verify_checkpoint(tmp_path)


def test_file_changed_during_reuse_does_not_become_part_of_the_result(tmp_path, monkeypatch):
    annual = _finished_run(tmp_path) / "annual.csv"
    verify = run_store.verify_existing

    def change_after_verification(*args, **options):
        checkpoint = verify(*args, **options)
        annual.write_text("changed\n", encoding="utf-8")
        return checkpoint

    monkeypatch.setattr(run_store, "verify_existing", change_after_verification)
    _reused(tmp_path)
    with pytest.raises(ValueError, match="hash differs"):
        run_store.verify_checkpoint(tmp_path)


def test_results_may_be_on_another_disk(tmp_path, monkeypatch):
    """Every move stays inside ``results``, which can be a link to another disk."""
    replace = run_store.os.replace

    def replace_on_one_disk(source, target):
        inside = [tmp_path / "results" in path.parents for path in (source, target)]
        assert inside[0] == inside[1]
        replace(source, target)

    monkeypatch.setattr(
        run_store.os, "replace", lambda a, b: replace_on_one_disk(*map(type(tmp_path), (a, b)))
    )
    _finished_run(tmp_path)
    assert _reused(tmp_path) is not None


def test_interrupted_calculation_leaves_the_earlier_result(tmp_path):
    _finished_run(tmp_path)
    before = _contents(tmp_path)
    (run_store.start(tmp_path) / "annual.csv").write_text("half", encoding="utf-8")
    assert before.items() <= _contents(tmp_path).items()
    assert _reused(tmp_path) is not None


def test_two_identical_runs_at_once_both_finish(tmp_path):
    new = [run_store.start(tmp_path) for _ in range(2)]
    for result_dir in new:
        (result_dir / "annual.csv").write_text("year\n2025\n", encoding="utf-8")
        run_store.write_json(result_dir / "validation.json", {"status": "complete"})
    _record(new[0])
    first = (tmp_path / "results" / FINGERPRINT / "annual.csv").stat()
    _record(new[1])
    # The files of the first run were not touched.
    assert (tmp_path / "results" / FINGERPRINT / "annual.csv").stat().st_ino == first.st_ino
    run_store.verify_checkpoint(tmp_path)
    assert [path.name for path in (tmp_path / "results").iterdir()] == [FINGERPRINT]


@pytest.mark.parametrize("name", ["annual.csv", "validation.json"])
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


@pytest.mark.parametrize("present", [True, False])
def test_run_that_once_recorded_a_system_file_stays_usable(tmp_path, present):
    result_dir = _finished_run(tmp_path)
    path = tmp_path / "checkpoint.json"
    checkpoint = json.loads(path.read_text(encoding="utf-8"))
    files = {**checkpoint["files"], ".DS_Store": "0" * 64}
    checkpoint["files"] = files
    checkpoint["analytical_files"][".DS_Store"] = "0" * 64
    checkpoint["artifact_fingerprint"] = run_store.artifact_fingerprint(files)
    run_store.write_json(path, checkpoint)
    if present:
        (result_dir / ".DS_Store").write_bytes(b"changed by the file manager")
    run_store.verify_checkpoint(tmp_path)
    assert _reused(tmp_path) is not None
    run_store.verify_checkpoint(tmp_path)


def test_parallel_writes_leave_one_complete_file(tmp_path):
    path = tmp_path / "checkpoint.json"
    values = [{"run": number, "text": "x" * 20_000} for number in range(40)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda value: run_store.write_json(path, value), values))
    assert json.loads(path.read_text(encoding="utf-8")) in values
    assert [item.name for item in tmp_path.iterdir()] == ["checkpoint.json"]


def test_unlisted_file_prevents_reuse_and_is_gone_after_a_new_run(tmp_path, caplog):
    extra = _finished_run(tmp_path) / "old.csv"
    extra.write_text("left over\n", encoding="utf-8")
    assert _reused(tmp_path) is None
    assert "old.csv" in caplog.text
    _finished_run(tmp_path)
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
    assert _reused(tmp_path, {"validation_failed"}, OUTPUTS | {"new.csv"}) is None


def test_record_refuses_an_incomplete_or_larger_output(tmp_path):
    result_dir = run_store.start(tmp_path)
    (result_dir / "surprise.csv").write_text("x\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"missing=\['annual.csv'.*unexpected=\['surprise.csv'\]"):
        _record(result_dir)
    assert not (tmp_path / "checkpoint.json").exists()
