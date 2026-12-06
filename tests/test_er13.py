"""E-R13 runner: sizes of the certificate inside AP2, x402 and ACP objects (deterministic), timings (machine-dependent,
only checked for shape), and the tool round trip with the MCP stdio part recorded as not available."""

import importlib.util
import json
import types

import pandas as pd
import pytest

from experiments.paper2 import common as P2C
from experiments.paper2 import er13_integration as E


@pytest.fixture
def p2dirs(tmp_path, monkeypatch):
    der, tab, fig = (tmp_path / d for d in ("derived", "tables", "figures"))
    monkeypatch.setattr(P2C, "DERIVED", str(der))
    monkeypatch.setattr(P2C, "TABLES", str(tab))
    monkeypatch.setattr(P2C, "FIGURES", str(fig))
    monkeypatch.setattr(P2C, "QUICK", True)
    monkeypatch.setattr(E, "QUICK", True)
    real = importlib.util.find_spec
    monkeypatch.setattr(E.importlib.util, "find_spec", lambda name, *a: None if name == "mcp" else real(name, *a))
    return types.SimpleNamespace(derived=der, tables=tab)


def test_run_writes_the_tables_and_records_mcp_as_not_available(p2dirs):
    out = E.run()
    assert out == {"rows": 18, "mcp": "not available"}
    for name in ("er13_sizes", "er13_latency", "er13_issue_verify", "er13_tools"):
        assert (p2dirs.tables / f"{name}.md").exists() and (p2dirs.tables / f"{name}.csv").exists()
    tools = pd.read_csv(p2dirs.tables / "er13_tools.csv")
    assert list(tools["tool"]) == ["plan_reversibility", "verify_certificate", "undo_status",
                                   "serve-mcp start + initialize"]
    assert set(tools["mcp_stdio_ms_median"]) == {"mcp: not available"}
    assert pd.to_numeric(tools["in_process_ms_median"][:3]).gt(0).all()
    assert "mcp: not available" in (p2dirs.tables / "er13_tools.md").read_text()
    data = json.loads((p2dirs.derived / "er13_integration.json").read_text())
    assert data["mcp"] == "not available" and data["timings_reproducible"] is False
    assert len(data["sizes"]) == 18 and len(data["protocol_timings"]) == 18 and len(data["issue_verify"]) == 3


def test_sizes_are_deterministic_and_embedding_costs_the_certificate(p2dirs):
    E.run()
    first = (p2dirs.tables / "er13_sizes.csv").read_text()
    E.run()
    assert (p2dirs.tables / "er13_sizes.csv").read_text() == first
    t = pd.read_csv(p2dirs.tables / "er13_sizes.csv")
    assert set(t["protocol"]) == {"ap2", "x402", "acp"} and set(t["hops"]) == {1, 2, 4}
    assert (t["object_with_extension_bytes"] - t["object_bytes"] == t["overhead_bytes"]).all()
    emb, ref = t[t["form"] == "embedded"], t[t["form"] == "hash+url"]
    assert (emb["overhead_bytes"] > emb["certificate_bytes"]).all()          # the certificate plus its envelope
    assert (ref["overhead_bytes"] < 300).all()                               # hash and URL only
    assert ref.groupby("protocol")["overhead_bytes"].nunique().eq(1).all()   # independent of the route size
    for proto, g in emb.groupby("protocol"):
        assert list(g.sort_values("hops")["overhead_bytes"].diff().dropna() > 0) == [True, True]


def test_timings_have_the_expected_shape(p2dirs):
    E.run()
    lat = pd.read_csv(p2dirs.tables / "er13_latency.csv")
    assert len(lat) == 18 and (lat["gate_ms_median"] > 0).all() and (lat["binding_ms_median"] > 0).all()
    iv = pd.read_csv(p2dirs.tables / "er13_issue_verify.csv")
    assert list(iv["hops"]) == [1, 2, 4] and (iv["verify_ms_median"] > 0).all()
    assert list(iv["certificate_bytes"].diff().dropna() > 0) == [True, True]


def test_stdio_round_trip_is_measured_when_mcp_is_installed():
    pytest.importorskip("mcp")
    rows, available = E._tool_rows(1)
    assert available
    assert all(isinstance(r["mcp_stdio_ms_median"], float) and r["mcp_stdio_ms_median"] > 0 for r in rows)
