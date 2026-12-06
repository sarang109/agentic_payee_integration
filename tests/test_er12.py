"""E-R12 runner: renders the Atlas table and the full dataset into temporary folders."""

import json
import os
import types

import pandas as pd
import pytest

from experiments.paper2 import common as P2C
from experiments.paper2 import er12_atlas
from meridian.rws import atlas as A


@pytest.fixture
def p2dirs(tmp_path, monkeypatch):
    der, tab, fig = (tmp_path / d for d in ("derived", "tables", "figures"))
    monkeypatch.setattr(P2C, "DERIVED", str(der))
    monkeypatch.setattr(P2C, "TABLES", str(tab))
    monkeypatch.setattr(P2C, "FIGURES", str(fig))
    return types.SimpleNamespace(derived=der, tables=tab, figures=fig, atlas=tmp_path / "atlas")


def test_run_writes_the_table_and_the_dataset(p2dirs):
    out = er12_atlas.run()
    atlas = A.Atlas.load()
    assert out["atlas_version"] == atlas.version and out["cells"] == atlas.counts()
    t = pd.read_csv(p2dirs.tables / "er12_atlas.csv")
    assert list(t.columns) == ["rail", *A.ACTION_NAMES] and list(t["rail"])[0] == "card"
    assert t.loc[t["rail"] == "card", "void"].item().endswith("735/735 [M]")
    assert "Reversibility Atlas" in (p2dirs.tables / "er12_atlas.md").read_text()

    data = json.loads((p2dirs.atlas / "atlas.json").read_text())
    assert data["atlas_version"] == atlas.version and data["cells_by_provenance"] == atlas.counts()
    assert len(data["config_sha256"]) == 64 and data["atlas"]["cells"]["card"]["void"]["success"]["n"] == 735
    rows = pd.read_csv(p2dirs.atlas / "atlas.csv")
    assert {"rail", "action", "provenance", "source"} <= set(rows.columns) and len(rows) >= len(atlas.iter_cells())
    assert (p2dirs.atlas / "atlas.md").read_text().startswith(f"# Reversibility Atlas {atlas.version}")
    summary = json.loads((p2dirs.derived / "er12_atlas.json").read_text())
    assert summary["cells_by_provenance"] == atlas.counts()


def test_run_skips_when_the_config_cannot_be_validated(p2dirs, monkeypatch, tmp_path):
    bad = tmp_path / "atlas.yaml"
    bad.write_text("atlas_version: x\n")
    monkeypatch.setattr(A, "_CONFIG", str(bad))
    with pytest.raises(P2C.Skip, match="cannot be validated"):
        er12_atlas.run()
    bad.write_text(": : not yaml [")
    with pytest.raises(P2C.Skip, match="cannot be validated"):
        er12_atlas.run()
    monkeypatch.setattr(A, "_CONFIG", str(tmp_path / "missing.yaml"))
    with pytest.raises(P2C.Skip, match="cannot be validated"):
        er12_atlas.run()
    assert not os.path.exists(p2dirs.tables)


def test_run_skips_without_the_derived_results(p2dirs, monkeypatch, tmp_path):
    monkeypatch.setattr(er12_atlas, "ROOT", str(tmp_path))
    with pytest.raises(P2C.Skip, match="missing derived input: results/paper2/derived/er1_actions.json"):
        er12_atlas.run()


def test_run_refuses_an_atlas_that_disagrees_with_the_results(p2dirs, monkeypatch):
    real = A.Atlas.load

    def drifted(path=None):
        atlas = real(path)
        atlas.cells["card"]["void"]["latency"]["p50_s"] = 0.5
        return atlas
    monkeypatch.setattr(A.Atlas, "load", staticmethod(drifted))
    with pytest.raises(ValueError, match="disagree with the results"):
        er12_atlas.run()


def test_write_dataset_goes_where_it_is_told(tmp_path):
    paths = er12_atlas.write_dataset(A.Atlas.load(), str(tmp_path / "out"))
    assert all(os.path.exists(p) and p.startswith(str(tmp_path / "out")) for p in paths.values())
    assert er12_atlas.atlas_dir().endswith(os.path.join("results", "paper2", "atlas"))
