"""MCP tools: the tool logic always (it lives in tools.py), the stdio wiring only when the optional mcp package is
installed (a round trip against ``meridian-r serve-mcp``: initialize, list tools, call each tool)."""

import asyncio
import importlib
import json
import os
import sys

import pytest

from meridian.core.decision_log import DecisionLog
from meridian.core.keys import KeyPair
from meridian.rws import mcp_server as M
from meridian.rws import tools as T
from meridian.rws.manifest import RouteManifest
from meridian.rws.respond import ActionRecord, UndoOutcome, sign_outcome

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
EXAMPLE = open(os.path.join(ROOT, "docs", "spec", "route-manifest.md"), encoding="utf-8").read() \
    .split("```yaml\n", 1)[1].split("```", 1)[0]
GOOD = {"void": {"successes": 735, "n": 735}, "payout_hold": {"successes": 785, "n": 785, "latency_s": 1.1}}


@pytest.fixture
def env(tmp_path):
    """A signing key, a certificate for the example route, and an undo store with one signed outcome."""
    key = T.signing_key(ephemeral_test_key=True)
    cert = T.certify(RouteManifest.loads(EXAMPLE), GOOD, key)
    pk = T.load_issuer(cert["issuer"])
    rec = ActionRecord("transfer_reversal", "k", 1000, False, ((1000, "reversed"),), False, "reversed", "succeeded")
    o = UndoOutcome("pay-9", 0, 500, "psp_transfer_webhook", "webhook", 0, (rec,), False, "undone", True)
    store = tmp_path / "undo.jsonl"
    DecisionLog(str(store)).append(sign_outcome(o, key.key))
    (tmp_path / "issuer.json").write_text(json.dumps(cert["issuer"]))
    (tmp_path / "route.yaml").write_text(EXAMPLE)
    return {"cert": cert["certificate"], "issuers": {pk.kid: pk}, "store": str(store), "dir": tmp_path}


def test_the_module_imports_without_mcp_and_names_the_three_tools(monkeypatch):
    monkeypatch.setitem(sys.modules, "mcp", None)
    importlib.reload(M)
    assert M.TOOL_NAMES == ("plan_reversibility", "verify_certificate", "undo_status")
    with pytest.raises(ImportError, match="optional mcp package"):
        M.serve()
    with pytest.raises(ImportError, match="optional mcp package"):
        M.build()


def test_plan_reversibility_returns_a_plan_and_a_reject():
    box = M.Toolbox()
    plan = box.plan_reversibility(EXAMPLE, GOOD)
    json.dumps(plan)
    assert plan["mode"] == "PLAN" and plan["route_value"] >= 0.99
    assert box.plan_reversibility(RouteManifest.loads(EXAMPLE).to_dict(), GOOD, 0.99, 250)["mode"] == "PLAN"
    reject = box.plan_reversibility(EXAMPLE)
    assert reject["mode"] == "REJECT" and reject["reason"] == "evidence-limited"
    assert reject["hops"][0]["more_outcomes"] > 299


def test_plan_reversibility_reads_no_path_and_reports_bad_input():
    box = M.Toolbox()
    with pytest.raises(ValueError, match="not a path"):
        box.plan_reversibility(EXAMPLE, "results/paper2/raw")
    with pytest.raises(ValueError, match="route manifest"):
        box.plan_reversibility("/etc/passwd")
    with pytest.raises(ValueError, match="not an action"):
        box.plan_reversibility(EXAMPLE, {"voide": {"successes": 1, "n": 1}})


def test_verify_certificate_with_the_servers_trusted_issuers(env):
    box = M.Toolbox(env["issuers"])
    v = box.verify_certificate(env["cert"], EXAMPLE, allow_status_unchecked=True)
    assert v["ok"] and v["reasons"] == [] and v["route_value"] == env["cert"]["body"]["route_value"]
    assert box.verify_certificate(env["cert"], EXAMPLE)["reasons"] == ["status-unchecked"]
    other = RouteManifest.loads(EXAMPLE).to_dict()
    other["amount"] += 1
    assert box.verify_certificate(env["cert"], other, allow_status_unchecked=True)["reasons"] == ["route-mismatch"]
    edited = json.loads(json.dumps(env["cert"]))
    edited["body"]["route_value"] = "0.999999"
    assert box.verify_certificate(edited, EXAMPLE, allow_status_unchecked=True)["reasons"] == ["bad-signature"]
    assert box.verify_certificate(json.dumps(env["cert"]), EXAMPLE, allow_status_unchecked=True)["ok"]


def test_verify_certificate_without_trusted_issuers_is_an_error(env):
    with pytest.raises(ValueError, match="trusted issuer"):
        M.Toolbox().verify_certificate(env["cert"], EXAMPLE)
    stranger = KeyPair.from_seed(b"stranger")
    box = M.Toolbox({stranger.kid: stranger.public})
    assert box.verify_certificate(env["cert"], EXAMPLE, allow_status_unchecked=True)["reasons"] == ["unknown-signer"]


def test_undo_status_reads_the_servers_store_only(env):
    box = M.Toolbox(env["issuers"], env["store"])
    s = box.undo_status("pay-9")
    assert s["status"] == "undone" and s["store_chain_ok"] is True and s["hops"]["0"]["status"] == "undone"
    assert box.undo_status("pay-unknown")["status"] == "no-verified-record"
    with pytest.raises(ValueError, match="without an undo store"):
        M.Toolbox(env["issuers"]).undo_status("pay-9")
    with pytest.raises(ValueError, match="cannot read the undo store"):
        M.Toolbox(env["issuers"], str(env["dir"] / "nope.jsonl")).undo_status("pay-9")


def test_undo_status_ignores_outcomes_signed_by_an_untrusted_key(env):
    stranger = KeyPair.from_seed(b"stranger")
    box = M.Toolbox({stranger.kid: stranger.public}, env["store"])
    s = box.undo_status("pay-9")
    assert s["status"] == "no-verified-record" and s["unverified_records"] == 1


# ------------------------------------------------------------------------------------------------- stdio wiring

def test_stdio_round_trip_against_serve_mcp(env):
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    d = env["dir"]
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "meridian.rws.cli", "serve-mcp", "--issuer", str(d / "issuer.json"), "--store", env["store"]],
        env={**os.environ, "PYTHONPATH": ROOT, "PYTHONDONTWRITEBYTECODE": "1"}, cwd=str(d))

    def payload(res):
        assert not getattr(res, "isError", getattr(res, "is_error", False)), res
        return json.loads(res.content[0].text)

    async def session():
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = sorted(t.name for t in (await s.list_tools()).tools)
                plan = payload(await s.call_tool("plan_reversibility", {"route": EXAMPLE, "evidence": GOOD}))
                ver = payload(await s.call_tool("verify_certificate", {
                    "certificate": env["cert"], "route": EXAMPLE, "allow_status_unchecked": True}))
                undo = payload(await s.call_tool("undo_status", {"payment_id": "pay-9"}))
                bad = await s.call_tool("plan_reversibility", {"route": "hops: [unclosed"})
                return tools, plan, ver, undo, bad

    tools, plan, ver, undo, bad = asyncio.run(asyncio.wait_for(session(), 60))
    assert tools == ["plan_reversibility", "undo_status", "verify_certificate"]
    assert plan["mode"] == "PLAN" and ver["ok"] and undo["status"] == "undone"
    assert getattr(bad, "isError", getattr(bad, "is_error", False)) and "not valid YAML" in bad.content[0].text
