"""Every workflow reuses only an untouched run and restores a damaged one."""

import json

import pytest

from municipal_framework import (
    composition,
    demography,
    finance,
    run_store,
    spatial,
    spatial_planning,
)
from tests import (
    test_autonomous_finance,
    test_autonomous_housing,
    test_autonomous_rud,
    test_composition,
    test_fiscal_scenarios,
    test_housing_demand,
    test_spatial,
    test_spatial_capacity,
    test_spatial_planning,
)

# Fixtures of the workflows, requested below by name.
finance_sources = test_autonomous_finance.sources
rud_fixture = test_autonomous_rud.rud_fixture
fiscal_runs = test_fiscal_scenarios.fiscal_runs


def _demography(tmp_path, monkeypatch):
    content = {
        "mos_territories": "koduzemi,obec,platiod,platido,okres,soorp\n"
        "111111,Test,2000,9999,Okres,ORP\n",
        "mos_2025": "rok,kodukaz,koduzemi,hodnota\n2025,110900,111111,123\n",
        "mos_indicators": "kodukaz,nazev,mj,platiod,platido,okruh,zdroj,verifikace_csu,metodika\n"
        "110900,Stav,osoba,2000,9999,,,ano,\n",
    }
    for name, text in content.items():
        (tmp_path / name).write_text(text, encoding="utf-8")

    def acquire(inputs, *_args, **_kwargs):
        paths = {key: tmp_path / key for key in inputs if key in content}
        manifest = {key: {"sha256": run_store.file_sha256(path)} for key, path in paths.items()}
        return paths, manifest, {key: "Unavailable" for key in inputs if key not in content}

    monkeypatch.setattr(demography, "acquire", acquire)
    out = tmp_path / "out"
    options = {"district": None, "first": 2025, "last": 2025, "horizon": None}
    return out, lambda: demography.run("Test", out=out, cache=tmp_path / "cache", **options)


def _finance(tmp_path, monkeypatch, sources):
    acquire = test_autonomous_finance.fake_acquire_from(sources)
    monkeypatch.setattr(finance, "acquire", acquire)
    options = test_autonomous_finance.run_kwargs(tmp_path)
    return options["out"], lambda: finance.run("Testov", **options)


def _housing(tmp_path, monkeypatch):
    env = test_autonomous_housing._synthetic_env(tmp_path, monkeypatch)
    return tmp_path / "out", lambda: test_autonomous_housing._run_housing(env)


def _housing_demand(tmp_path, _monkeypatch):
    env = test_housing_demand._setup(tmp_path)
    return tmp_path / "out", lambda: test_housing_demand._run(env)


def _spatial(tmp_path, monkeypatch):
    fixture = test_spatial._run_synthetic(tmp_path, monkeypatch)[3]
    out = tmp_path / "out"
    return out, lambda: spatial.run(
        test_spatial.CODE, out=out, cache=fixture["cache"], offline=True
    )


def _spatial_planning(tmp_path, monkeypatch):
    calls = []
    original = spatial_planning.run
    with monkeypatch.context() as patch:
        patch.setattr(
            spatial_planning, "run", lambda *args, **kwargs: calls.append((args, kwargs))
        )
        test_spatial_planning._run_planning(tmp_path, monkeypatch)
    (args, kwargs), = calls
    return kwargs["out"], lambda: original(*args, **kwargs)


def _spatial_capacity(tmp_path, monkeypatch):
    fixture = test_spatial_capacity
    plan = [fixture._plan_row("D1", geometry=fixture._box(0, 0, 200, 100))]
    fixture._run_planning(tmp_path, monkeypatch, plan, [fixture._regulation("P1", "D1")])
    return tmp_path / "capacity", lambda: fixture._capacity_run(tmp_path)


def _composition(tmp_path, _monkeypatch):
    test_composition.make_finance(tmp_path / "workspace")
    out = tmp_path / "out"
    return out, lambda: composition.run(
        test_composition.NAME,
        district=test_composition.DISTRICT,
        domains=["finance"],
        runs_root=tmp_path / "workspace" / "runs",
        out=out,
        offline=True,
    )


def _damage(result_dir, kind):
    if kind == "extra":
        (result_dir / "left-over.csv").write_text("x\n", encoding="utf-8")
    elif kind == "missing":
        (result_dir / "evidence.json").unlink()
    else:
        (result_dir / "evidence.json").write_text("{}\n", encoding="utf-8")


def _assert_only_untouched_run_is_reused(out, run):
    first, reused = run()
    assert not reused
    assert run()[1]
    result_dir = out / first["result_directory"]
    names = {path.name for path in result_dir.iterdir()}
    evidence = (result_dir / "evidence.json").read_bytes()
    for kind in ("changed", "missing", "extra"):
        _damage(result_dir, kind)
        restored, reused = run()
        assert not reused, kind
        assert restored["fingerprint"] == first["fingerprint"]
        assert {path.name for path in result_dir.iterdir()} == names, kind
        assert (result_dir / "evidence.json").read_bytes() == evidence, kind
    checkpoint = json.loads((out / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["files"] == run_store.inventory(result_dir)


@pytest.mark.parametrize(
    "prepare",
    [
        _demography,
        _housing,
        _housing_demand,
        _spatial,
        _spatial_planning,
        _spatial_capacity,
        _composition,
    ],
)
def test_workflow_reuses_only_an_untouched_run(tmp_path, monkeypatch, prepare):
    _assert_only_untouched_run_is_reused(*prepare(tmp_path, monkeypatch))


def test_finance_reuses_only_an_untouched_run(tmp_path, monkeypatch, finance_sources):
    _assert_only_untouched_run_is_reused(*_finance(tmp_path, monkeypatch, finance_sources))


def test_rud_reuses_only_an_untouched_run(rud_fixture):
    _assert_only_untouched_run_is_reused(
        rud_fixture["tmp_path"] / "out",
        lambda: test_autonomous_rud._run_fixture(rud_fixture, "out"),
    )


def test_fiscal_scenarios_reuse_only_an_untouched_run(fiscal_runs):
    _assert_only_untouched_run_is_reused(
        fiscal_runs["tmp_path"] / "out", lambda: test_fiscal_scenarios._run_fiscal(fiscal_runs)
    )
