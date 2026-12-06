"""Reversibility Atlas: validation, provenance rules, agreement with the results, rendering, diff."""

import copy
import csv
import hashlib
import io
import json
import os

import pytest

from meridian.rws import atlas as A
from meridian.rws.certify import cp_lower

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def raw_dict():
    return {
        "atlas_version": "t1",
        "generated_from": {"note": "test"},
        "rails": {"card": {"description": "d", "observers": [
            {"name": "o", "provenance": "assumed", "source": [{"kind": "assumed", "path": "config/rails.yaml"}]}]},
            "ach": {"description": "d"}},
        "actions": {"void": "v", "refund": "r"},
        "documents": {"doc": {"title": "t", "url": "https://example.org/a", "read": "2026-12-04"}},
        "data_files": {"raw": {"path": "results/paper2/raw/r.csv", "sha256": "ab" * 32}},
        "cells": {
            "card": {
                "void": {"unilateral": True, "window_s": 100, "latency": {"p50_s": 0.4, "p90_s": 0.7},
                         "success": {"successes": 9, "n": 10, "cp_lower_95": cp_lower(9, 10, 0.05), "rate": 0.9},
                         "failure_modes": ["late"], "fallback": "refund", "provenance": "measured",
                         "scenarios": [{"name": "s", "success": {"successes": 1, "n": 2},
                                        "source": [{"kind": "measured", "derived": "results/paper2/derived/d.json",
                                                    "key": "s", "raw_ref": "raw"}]}],
                         "source": [{"kind": "measured", "derived": "results/paper2/derived/d.json", "key": "void",
                                     "checks": {"n": "success.n", "p50": "latency.p50_s"}, "raw_ref": "raw"},
                                    {"kind": "documented", "ref": "doc", "fields": ["window_s"]}]},
                "refund": {"unilateral": "conditional", "window": "30 days", "window_s": 2592000,
                           "provenance": "documented", "source": [{"kind": "documented", "ref": "doc"}]},
                "transfer_reversal": {"unilateral": True, "latency": {"p50_s": 1.0}, "success": {"rate": 0.99},
                                      "provenance": "assumed",
                                      "source": [{"kind": "assumed", "path": "config/rails.yaml"}]},
                "chargeback": {"unilateral": None, "provenance": "unknown", "note": "needs the scheme rulebook"},
            },
            "ach": {"recall_request": {"unilateral": False, "provenance": "assumed"}},
        },
    }


def mini(mutate=None):
    d = raw_dict()
    if mutate:
        mutate(d)
    return A.Atlas.from_dict(d)


def problems(mutate, strict=False):
    with pytest.raises(ValueError, match="invalid Atlas") as e:
        A.validate(mini(mutate), strict=strict)
    return str(e.value)


# ---- the shipped file

def test_shipped_atlas_validates_in_non_strict_mode():
    atlas = A.Atlas.load()
    A.validate(atlas)
    assert atlas.version and atlas.generated_from["results_commit"]
    n = atlas.counts()
    assert sum(n.values()) == len(atlas.iter_cells()) and n["measured"] and n["documented"] and n["assumed"]
    assert set(atlas.rails) <= set(A.RAILS) and all(r in atlas.rails for r in ("card", "stablecoin", "x402"))


def test_shipped_atlas_strict_mode_lists_the_unknown_cells():
    atlas = A.Atlas.load()
    unknown = [f"{r}.{a}" for r, a, c in atlas.iter_cells() if c["provenance"] == "unknown"]
    assert unknown
    with pytest.raises(ValueError, match="strict mode") as e:
        A.validate(atlas, strict=True)
    assert all(f"cells.{u}" in str(e.value) for u in unknown)


def test_shipped_measured_cells_agree_with_the_results():
    atlas = A.Atlas.load()
    if any(not os.path.exists(os.path.join(ROOT, p)) for p in A.derived_files(atlas)):
        pytest.skip("derived results not present")
    assert A.check_measured(atlas, ROOT) == []
    void = atlas.cell("card", "void")
    assert void["success"]["n"] == 735 and void["success"]["successes"] == 735
    assert atlas.cell("card", "payout_hold")["success"]["n"] == 50
    assert {s["name"] for s in atlas.cell("card", "refund")["scenarios"]} == {"refund_async_ok", "refund_async_fail"}


def test_shipped_sources_are_complete_and_documented_cells_have_no_counts():
    atlas = A.Atlas.load()
    for r, a, c in atlas.iter_cells():
        srcs = c.get("source", [])
        if c["provenance"] in ("measured", "documented"):
            assert any(s["kind"] == c["provenance"] for s in srcs), (r, a)
        for s in srcs:
            if s["kind"] == "measured" and s.get("raw"):
                assert len(s["raw_sha256"]) == 64
            if s["kind"] == "documented":
                assert s["url"].startswith("https://") and s["read"] == "2026-12-04"
        if c["provenance"] != "measured":
            assert "n" not in c.get("success", {}) and "scenarios" not in c


def test_shipped_state_machines_are_attached_only_to_stripe_rails():
    atlas = A.Atlas.load()
    for name, m in atlas.state_machines.items():
        assert name in atlas.actions and set(m["rails"]) <= {"card", "psp_token"}


# ---- validation

def test_valid_mini_atlas():
    A.validate(mini())
    assert mini().counts() == {"measured": 1, "documented": 1, "assumed": 2, "unknown": 1}


def test_missing_source_is_caught():
    assert "a measured cell needs at least one measured source" in problems(
        lambda d: d["cells"]["card"]["void"].update(source=[]))
    assert "a documented cell needs at least one documented source" in problems(
        lambda d: d["cells"]["card"]["refund"].pop("source"))
    assert "a documented cell needs at least one documented source" in problems(
        lambda d: d["cells"]["card"]["refund"].update(source=[{"kind": "assumed", "path": "x"}]))


def test_assumed_and_unknown_cells_need_no_source_but_unknown_needs_a_note():
    A.validate(mini(lambda d: d["cells"]["card"]["transfer_reversal"].pop("source")))
    assert "unknown cell needs a note" in problems(lambda d: d["cells"]["card"]["chargeback"].pop("note"))


def test_bad_provenance_tag_is_caught():
    assert "provenance must be one of measured, documented, assumed, unknown, got 'guessed'" in problems(
        lambda d: d["cells"]["card"]["refund"].update(provenance="guessed"))
    assert "provenance must be one of" in problems(lambda d: d["cells"]["card"]["refund"].pop("provenance"))


def test_source_fields_are_checked():
    assert "needs `url`" in problems(lambda d: d["documents"]["doc"].update(url="http://example.org"))
    assert "needs `read`" in problems(lambda d: d["documents"]["doc"].update(read="last week"))
    assert "needs `derived`" in problems(
        lambda d: d["cells"]["card"]["void"]["source"][0].update(derived="/tmp/x.json"))
    assert "needs `raw_sha256`" in problems(lambda d: d["data_files"]["raw"].update(sha256="abc"))
    assert "needs `path`" in problems(lambda d: d["cells"]["card"]["transfer_reversal"]["source"][0].pop("path"))
    assert "kind must be one of" in problems(lambda d: d["cells"]["card"]["refund"]["source"][0].update(kind="hearsay"))
    with pytest.raises(ValueError, match="unknown document 'nope'"):
        mini(lambda d: d["cells"]["card"]["refund"]["source"][0].update(ref="nope"))
    with pytest.raises(ValueError, match="unknown data file 'nope'"):
        mini(lambda d: d["cells"]["card"]["void"]["source"][0].update(raw_ref="nope"))


def test_strict_mode_rejects_unknown_cells():
    A.validate(mini())
    assert "provenance is unknown (strict mode)" in problems(lambda d: None, strict=True)
    A.validate(mini(lambda d: d["cells"]["card"].pop("chargeback")), strict=True)


def test_counts_are_only_allowed_in_measured_cells():
    msg = problems(lambda d: d["cells"]["card"]["refund"].update(success={"successes": 1, "n": 1}))
    assert "counts (n, successes) are only allowed in a measured cell" in msg
    assert "only a measured cell has scenarios" in problems(
        lambda d: d["cells"]["card"]["refund"].update(scenarios=[{"name": "x"}]))
    assert "unknown cell carries no numbers" in problems(
        lambda d: d["cells"]["card"]["chargeback"].update(latency={"p50_s": 1.0}))


def test_numbers_are_checked():
    assert "not the Clopper-Pearson bound" in problems(
        lambda d: d["cells"]["card"]["void"]["success"].update(cp_lower_95=0.99))
    assert "is not successes / n" in problems(lambda d: d["cells"]["card"]["void"]["success"].update(rate=0.5))
    assert "0 <= successes <= n" in problems(lambda d: d["cells"]["card"]["void"]["success"].update(successes=11))
    assert "ordered p50_s <= p90_s" in problems(lambda d: d["cells"]["card"]["void"]["latency"].update(p50_s=2.0))
    assert "must be a number" in problems(lambda d: d["cells"]["card"]["void"]["latency"].update(p50_s="fast"))
    assert "window_s" in problems(lambda d: d["cells"]["card"]["void"].update(window_s=-5))
    assert "rate: must be in [0, 1]" in problems(
        lambda d: d["cells"]["card"]["transfer_reversal"]["success"].update(rate=1.5))


def test_structure_is_checked():
    assert "unilateral must be true, false or 'conditional'" in problems(
        lambda d: d["cells"]["card"]["refund"].update(unilateral="yes"))
    assert "unilateral: required unless provenance is unknown" in problems(
        lambda d: d["cells"]["card"]["refund"].update(unilateral=None))
    assert "unknown field(s) colour" in problems(lambda d: d["cells"]["card"]["refund"].update(colour="red"))
    assert "cells.card.teleport: unknown action" in problems(
        lambda d: d["cells"]["card"].update(teleport=copy.deepcopy(d["cells"]["card"]["refund"])))
    assert "cells.pigeon: unknown rail" in problems(lambda d: d["cells"].update(pigeon={}))
    assert "fallback" in problems(lambda d: d["cells"]["card"]["void"].update(fallback="void"))
    assert "failure_modes" in problems(lambda d: d["cells"]["card"]["void"].update(failure_modes="late"))
    assert "needs a unique name" in problems(lambda d: d["cells"]["card"]["void"]["scenarios"][0].pop("name"))
    assert "a scenario needs a measured source" in problems(
        lambda d: d["cells"]["card"]["void"]["scenarios"][0].update(source=[]))
    assert "atlas_version" in problems(lambda d: d.update(atlas_version=""))
    with pytest.raises(ValueError, match="missing top-level field cells"):
        A.Atlas.from_dict({k: v for k, v in raw_dict().items() if k != "cells"})


def test_observer_entries_follow_the_same_rules():
    bad = {"name": "r", "provenance": "assumed", "n": 5}
    assert "counts are only allowed in a measured entry" in problems(
        lambda d: d["rails"]["card"]["observers"].append(bad))
    assert "a measured cell needs at least one measured source" in problems(
        lambda d: d["rails"]["card"]["observers"].append({"name": "r", "provenance": "measured"}))


# ---- agreement with the results

def write_results(tmp_path, void=None, raw_bytes=b"raw"):
    (tmp_path / "results/paper2/derived").mkdir(parents=True)
    (tmp_path / "results/paper2/raw").mkdir()
    (tmp_path / "results/paper2/raw/r.csv").write_bytes(raw_bytes)
    json.dump({"void": void or {"n": 10, "p50": 0.4}, "s": {"finality_horizon_s": None}},
              open(tmp_path / "results/paper2/derived/d.json", "w"))
    return str(tmp_path)


def sha_matching(d):
    d["data_files"]["raw"]["sha256"] = hashlib.sha256(b"raw").hexdigest()


def test_check_measured_agrees_and_detects_every_kind_of_drift(tmp_path):
    root = write_results(tmp_path)
    assert A.check_measured(mini(sha_matching), root) == []
    assert any("n = 10 but" in p or "n': 10" in p or "= 10" in p
               for p in A.check_measured(mini(lambda d: (sha_matching(d), d["cells"]["card"]["void"]["success"].update(
                   n=11, successes=11, rate=1.0, cp_lower_95=cp_lower(11, 11, 0.05)))), root))
    assert A.check_measured(mini(lambda d: (sha_matching(d), d["cells"]["card"]["void"]["latency"].update(p50_s=0.5))),
                            root)
    assert any("SHA-256" in p for p in A.check_measured(mini(), root))                    # raw file changed
    assert any("missing" in p for p in A.check_measured(mini(sha_matching), str(tmp_path / "nowhere")))
    drifted = write_results(tmp_path / "other", void={"n": 10, "p50": 0.41})
    assert A.check_measured(mini(sha_matching), drifted)


def test_check_measured_reports_missing_keys(tmp_path):
    root = write_results(tmp_path)
    def nope(d):
        sha_matching(d)
        d["cells"]["card"]["void"]["source"][0].update(key="nope")
    assert any("key 'nope' not found" in p for p in A.check_measured(mini(nope), root))
    msg = A.check_measured(mini(lambda d: (sha_matching(d), d["cells"]["card"]["void"]["source"][0]["checks"].update(
        {"zzz": "success.n"}))), root)
    assert any("not found" in p for p in msg)


def test_check_measured_reads_csv_tables_and_contains(tmp_path):
    root = write_results(tmp_path)
    (tmp_path / "results/paper2/tables").mkdir()
    (tmp_path / "results/paper2/tables/t.csv").write_text("action,n,edge\nvoid,10,refused: 30\n")

    def tweak(d):
        sha_matching(d)
        d["cells"]["card"]["void"]["source"].append(
            {"kind": "measured", "derived": "results/paper2/tables/t.csv", "key": "void", "checks": {"n": "success.n"},
             "contains": {"edge": "refused: 30"}})
    assert A.check_measured(mini(tweak), root) == []

    def wrong(d):
        tweak(d)
        d["cells"]["card"]["void"]["source"][-1]["contains"]["edge"] = "refused: 31"
    assert any("does not contain" in p for p in A.check_measured(mini(wrong), root))


def test_overlay_takes_finality_from_the_derived_file_when_present(tmp_path):
    root = write_results(tmp_path)
    atlas = mini()
    assert A.overlay_finality(atlas, root) == []                                  # absent or null: untouched
    assert "finality_horizon" not in atlas.cell("card", "void")
    json.dump({"void": {"n": 10, "p50": 0.4, "finality_horizon_s": {"p50": 1.0, "p90": 2.0, "max": 3.0}},
               "s": {"finality_horizon_s": {"p50": 4.0, "p90": 5.0, "max": 6.0}}},
              open(tmp_path / "results/paper2/derived/d.json", "w"))
    assert A.overlay_finality(atlas, root) == ["cells.card.void", "cells.card.void.scenarios.s"]
    assert atlas.cell("card", "void")["finality_horizon"] == {"p50_s": 1.0, "p90_s": 2.0, "max_s": 3.0}
    assert atlas.cell("card", "void")["scenarios"][0]["finality_horizon"]["max_s"] == 6.0
    A.validate(atlas)
    assert A.overlay_finality(atlas, str(tmp_path / "nowhere")) == []


def test_derived_files_lists_every_cited_result():
    assert A.derived_files(mini()) == ["results/paper2/derived/d.json"]
    shipped = A.derived_files(A.Atlas.load())
    assert "results/paper2/derived/er1_actions.json" in shipped and "results/paper2/derived/er2_route.json" in shipped


# ---- rendering and versions

def test_yaml_dump_round_trip():
    atlas = A.Atlas.load()
    again = A.Atlas.loads(atlas.dumps())
    assert again.to_dict() == atlas.to_dict() and A.diff(atlas, again) == []
    A.validate(again)


def test_render_csv_round_trip_matches_every_cell():
    atlas = A.Atlas.load()
    rows = list(csv.DictReader(io.StringIO(A.render_csv(atlas))))
    assert tuple(rows[0]) == A.CSV_FIELDS
    main = {(r["rail"], r["action"]): r for r in rows if not r["scenario"]}
    assert set(main) == {(r, a) for r, a, _ in atlas.iter_cells()}
    for rail, action, c in atlas.iter_cells():
        row = main[(rail, action)]
        assert row["provenance"] == c["provenance"]
        assert row["unilateral"] == ("unknown" if c["unilateral"] is None else
                                     {True: "yes", False: "no", "conditional": "conditional"}[c["unilateral"]])
        if "success" in c and "n" in c["success"]:
            got = (int(float(row["successes"])), int(float(row["n"])))
            assert got == (c["success"]["successes"], c["success"]["n"])
        if c.get("latency", {}).get("p50_s") is not None:
            assert float(row["latency_p50_s"]) == pytest.approx(c["latency"]["p50_s"])
        if c["provenance"] in ("measured", "documented"):
            assert row["source"]
    scen = [r for r in rows if r["scenario"]]
    assert {(r["action"], r["scenario"]) for r in scen} >= {("refund", "refund_async_ok"), ("payout_hold", "no_hold")}


def test_render_markdown_and_matrix():
    atlas = A.Atlas.load()
    m = A.matrix(atlas)
    assert [r["rail"] for r in m] == [r for r in A.RAILS if r in atlas.cells]
    card = next(r for r in m if r["rail"] == "card")
    assert card["void"].startswith("yes") and card["void"].endswith("[M]") and "735/735" in card["void"]
    assert card["escrow_release"] == "-" and card["chargeback"].endswith("[D]")
    text = A.render_markdown(atlas)
    assert text.startswith(f"# Reversibility Atlas {atlas.version}") and "| card |" in text
    assert "measured" in text and "unknown" in text


def test_short_formats():
    assert A.short(None) == "-"
    assert A.short({"unilateral": "conditional", "provenance": "documented", "window_s": 7 * 86400}) == \
        "cond., window 7 d [D]"
    assert A.short({"unilateral": None, "provenance": "unknown"}) == "? [?]"
    assert [A.human_seconds(x) for x in (0.4, 600, 7200, 604800)] == ["0.4 s", "10 min", "2 h", "7 d"]


def test_diff_detects_a_changed_cell():
    old = mini()
    new = mini(lambda d: d["cells"]["card"]["void"]["latency"].update(p50_s=0.9))
    assert A.diff(old, new) == [A.Change("cells.card.void.latency.p50_s", 0.4, 0.9)]
    assert A.diff(old, mini()) == []


def test_diff_detects_added_removed_cells_and_versions():
    old = mini()
    new = mini(lambda d: (d["cells"]["card"].pop("chargeback"), d.update(atlas_version="t2"),
                          d["cells"]["ach"]["recall_request"].update(provenance="unknown", note="n")))
    paths = {c.path: (c.old, c.new) for c in A.diff(old, new)}
    assert paths["atlas_version"] == ("t1", "t2")
    assert paths["cells.card.chargeback.provenance"] == ("unknown", None)
    assert paths["cells.ach.recall_request.provenance"] == ("assumed", "unknown")
    added = A.diff(new, old)
    assert any(c.path == "cells.card.chargeback.note" and c.old is None for c in added)


def test_diff_between_the_shipped_atlas_and_an_edit():
    old = A.Atlas.load()
    new = A.Atlas.load()
    new.cells["card"]["void"]["success"].update(n=736)
    assert [c.path for c in A.diff(old, new)] == ["cells.card.void.success.n"]
    new.version = "2027.01.0"
    assert A.diff(old, new)[0].path == "atlas_version"


def test_loaded_cells_do_not_share_nested_objects():
    atlas = A.Atlas.load()
    card, psp = atlas.cell("card", "void"), atlas.cell("psp_token", "void")
    assert card["success"] == psp["success"] and card["success"] is not psp["success"]
    assert card["source"] is not psp["source"] and card["note"] != psp["note"] if "note" in card else True
