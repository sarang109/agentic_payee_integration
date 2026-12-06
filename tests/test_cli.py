"""meridian-r command line: output, exit codes (0 ok, 1 REJECT, 2 usage or input error), offline operation, and the
commands of docs/paper2/QUICKSTART.md run as written."""

import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from meridian.core.decision_log import DecisionLog
from meridian.core.keys import KeyPair
from meridian.core.status import StatusList
from meridian.rws import certificate as RC
from meridian.rws import tools as T
from meridian.rws.cli import main
from meridian.rws.manifest import RouteManifest
from meridian.rws.respond import ActionRecord, UndoOutcome, sign_outcome

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SPEC = open(os.path.join(ROOT, "docs", "spec", "route-manifest.md"), encoding="utf-8").read()
EXAMPLE = SPEC.split("```yaml\n", 1)[1].split("```", 1)[0]
GOOD = {"void": {"successes": 735, "n": 735}, "payout_hold": {"successes": 785, "n": 785, "latency_s": 1.1}}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("meridian-r opened a network socket")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def work(tmp_path):
    (tmp_path / "route.yaml").write_text(EXAMPLE)
    (tmp_path / "counts.json").write_text(json.dumps(GOOD))
    return tmp_path


def run(capsys, *argv):
    code = main([str(a) for a in argv])
    out, err = capsys.readouterr()
    return code, out, err


def certify(capsys, work, *extra, name="cert.json"):
    return run(capsys, "certify", work / "route.yaml", "--evidence", work / "counts.json", "--out", work / name,
               "--ephemeral-test-key", *extra)


def verify(capsys, work, cert="cert.json", *extra, route="route.yaml", issuer="cert.issuer.json"):
    return run(capsys, "verify", work / cert, "--route", work / route, "--issuer", work / issuer, *extra)


# ------------------------------------------------------------------------------------------------- plan

def test_plan_reject_evidence_limited_prints_what_is_missing_and_exits_1(work, capsys):
    (work / "few.json").write_text(json.dumps({"void": GOOD["void"], "payout_hold": {"successes": 50, "n": 50}}))
    code, out, _ = run(capsys, "plan", work / "route.yaml", "--amount", 250, "--target", 0.99, "--evidence",
                       work / "few.json")
    assert code == 1
    assert "REJECT (evidence-limited)" in out and "318 more clean outcomes of payout_hold" in out
    assert "PLAN" in out.splitlines()[4]            # the void hop is fine
    assert "zero further failures" in out and "assumed, not measured" in out


def test_plan_reject_control_limited(work, capsys):
    d = RouteManifest.loads(EXAMPLE).to_dict()
    d["hops"][1]["control"] = None
    (work / "nocontrol.yaml").write_text(json.dumps(d))
    code, out, _ = run(capsys, "plan", work / "nocontrol.yaml", "--evidence", work / "counts.json")
    assert code == 1 and "REJECT (control-limited)" in out and "no unilateral control" in out
    assert "Route value 0.0000" in out


def test_plan_ok_and_json(work, capsys):
    code, out, _ = run(capsys, "plan", work / "route.yaml", "--evidence", work / "counts.json")
    assert code == 0 and "PLAN: every deviable hop reaches 0.99" in out
    code, out, _ = run(capsys, "plan", work / "route.yaml", "--evidence", work / "counts.json", "--json")
    d = json.loads(out)
    assert code == 0 and d["mode"] == "PLAN" and d["hops"][1]["hold_s"] == 142.3
    code, out, _ = run(capsys, "plan", work / "route.yaml", "--json")
    assert code == 1 and json.loads(out)["reason"] == "evidence-limited"


@pytest.mark.skipif(not os.path.isdir(os.path.join(ROOT, "results", "paper2", "raw")), reason="archived data absent")
def test_plan_on_the_archived_measurements_is_evidence_limited_at_318(work, capsys):
    raw = os.path.join(ROOT, "results", "paper2", "raw")
    code, out, _ = run(capsys, "plan", work / "route.yaml", "--amount", 250, "--evidence", raw)
    assert code == 1 and "318 more clean outcomes of payout_hold" in out and "n = 50" in out


def test_plan_observer_latency_flag(work, capsys):
    d = RouteManifest.loads(EXAMPLE).to_dict()
    d["hops"][1]["observers"][0]["name"] = "my_poller"
    (work / "mine.yaml").write_text(json.dumps(d))
    code, _, err = run(capsys, "plan", work / "mine.yaml", "--evidence", work / "counts.json")
    assert code == 2 and "my_poller" in err and "--observer-latency" in err
    code, out, _ = run(capsys, "plan", work / "mine.yaml", "--evidence", work / "counts.json",
                       "--observer-latency", "my_poller=4.5")
    assert code == 0 and "PLAN" in out
    code, _, err = run(capsys, "plan", work / "mine.yaml", "--observer-latency", "my_poller")
    assert code == 2 and "NAME=SECONDS" in err


# ------------------------------------------------------------------------------------------------- certify, verify

def test_certify_then_verify_round_trip(work, capsys):
    code, out, _ = certify(capsys, work)
    assert code == 0 and "Certificate written to" in out and "ephemeral test key" in out and "not saved" in out
    cert = json.loads((work / "cert.json").read_text())
    assert set(cert) == {"body", "sig"} and cert["body"]["v"] == "meridian-r/2"
    issuer = json.loads((work / "cert.issuer.json").read_text())
    assert issuer["alg"] == "Ed25519" and issuer["kid"] == cert["body"]["signer"] and "d" not in issuer
    code, out, _ = verify(capsys, work)
    assert code == 1 and "reason: status-unchecked" in out
    code, out, _ = verify(capsys, work, "cert.json", "--allow-status-unchecked")
    assert code == 0 and out.startswith("OK: meridian-r/2 certificate") and "warning: status-unchecked" in out
    code, out, _ = verify(capsys, work, "cert.json", "--allow-status-unchecked", "--json")
    assert code == 0 and json.loads(out)["ok"] is True


def test_verify_with_a_status_snapshot_and_revocation(work, capsys):
    url = "https://status.example/lists/1"
    # a certificate signed by a known key, so the test can also sign the status snapshot
    sk = ed25519.Ed25519PrivateKey.generate()
    keyfile = work / "key.pem"
    keyfile.write_bytes(sk.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
    code, _, _ = run(capsys, "certify", work / "route.yaml", "--evidence", work / "counts.json", "--out",
                     work / "cert.json", "--key", keyfile, "--status-list", url, "--status-index", 0)
    assert code == 0
    signer = T.signing_key(str(keyfile)).key
    sl = StatusList(url, signer)
    sl.allocate()
    now = json.loads((work / "cert.json").read_text())["body"]["iat"] + 10
    (work / "snap.json").write_text(json.dumps(RC.snapshot_to_json(sl.snapshot(now - 5))))
    code, out, _ = verify(capsys, work, "cert.json", "--snapshot", work / "snap.json", "--now", now)
    assert code == 0 and "status-unchecked" not in out
    sl.revoke(0, now - 2)
    (work / "snap.json").write_text(json.dumps(RC.snapshot_to_json(sl.snapshot(now - 1))))
    code, out, _ = verify(capsys, work, "cert.json", "--snapshot", work / "snap.json", "--now", now)
    assert code == 1 and "reason: revoked" in out


def test_verify_rejects_a_tampered_certificate(work, capsys):
    certify(capsys, work)
    cert = json.loads((work / "cert.json").read_text())
    cert["body"]["route_value"] = "0.999999"
    (work / "tampered.json").write_text(json.dumps(cert))
    code, out, _ = verify(capsys, work, "tampered.json", "--allow-status-unchecked")
    assert code == 1 and out.startswith("REJECT") and "reason: bad-signature" in out


def test_verify_rejects_a_wrong_route(work, capsys):
    certify(capsys, work)
    other = RouteManifest.loads(EXAMPLE).to_dict()
    other["amount"] += 1
    (work / "other.yaml").write_text(json.dumps(other))
    code, out, _ = verify(capsys, work, "cert.json", "--allow-status-unchecked", route="other.yaml")
    assert code == 1 and "reason: route-mismatch" in out


def test_verify_rejects_an_expired_certificate_and_a_not_yet_valid_one(work, capsys):
    certify(capsys, work, "--ttl-s", 60)
    iat = json.loads((work / "cert.json").read_text())["body"]["iat"]
    assert verify(capsys, work, "cert.json", "--allow-status-unchecked", "--now", iat + 30)[0] == 0
    code, out, _ = verify(capsys, work, "cert.json", "--allow-status-unchecked", "--now", iat + 61)
    assert code == 1 and "reason: expired" in out
    code, out, _ = verify(capsys, work, "cert.json", "--allow-status-unchecked", "--now", iat - 5)
    assert code == 1 and "reason: expired" in out


def test_verify_with_the_wrong_issuer_key_is_a_reject(work, capsys):
    certify(capsys, work)
    certify(capsys, work, name="other.json")                       # a different ephemeral key
    code, out, _ = verify(capsys, work, "cert.json", "--allow-status-unchecked", issuer="other.issuer.json")
    assert code == 1 and "reason: unknown-signer" in out


def test_verify_environment_filter_and_dataset_hash_check(work, capsys):
    ev = work / "ev"
    ev.mkdir()
    rows = "trial,latency_s,final_state\n" + "".join(f"{i},0.5,canceled\n" for i in range(735))
    (ev / "stripe_void.csv").write_text(rows)
    (ev / "stripe_route.csv").write_text("trial,arm,reversal,reversal_latency_s\n"
                                         + "".join(f"{i},manual_hold,ok,1.0\n" for i in range(800)))
    code, _, _ = run(capsys, "certify", work / "route.yaml", "--evidence", ev, "--out", work / "cert.json",
                     "--ephemeral-test-key")
    assert code == 0
    code, out, _ = verify(capsys, work, "cert.json", "--allow-status-unchecked", "--evidence", ev)
    assert code == 0
    code, out, _ = verify(capsys, work, "cert.json", "--allow-status-unchecked", "--environment", "production")
    assert code == 1 and "environment-not-accepted" in out
    (ev / "stripe_void.csv").write_text(rows + "9999,0.5,canceled\n")
    code, out, _ = verify(capsys, work, "cert.json", "--allow-status-unchecked", "--evidence", ev)
    assert code == 1 and "dataset-hash:stripe_void.csv" in out


def test_certify_reject_writes_nothing_and_exits_1(work, capsys):
    (work / "few.json").write_text(json.dumps({"void": GOOD["void"], "payout_hold": {"successes": 50, "n": 50}}))
    code, out, _ = run(capsys, "certify", work / "route.yaml", "--evidence", work / "few.json", "--out",
                       work / "c.json", "--ephemeral-test-key")
    assert code == 1 and "No certificate issued" in out and "evidence-limited" in out
    assert not (work / "c.json").exists() and not (work / "c.issuer.json").exists()


def test_certify_needs_a_key_and_never_makes_one_silently(work, capsys):
    code, _, err = run(capsys, "certify", work / "route.yaml", "--evidence", work / "counts.json", "--out",
                       work / "c.json")
    assert code == 2 and "signing key is required" in err and not (work / "c.json").exists()
    code, _, err = run(capsys, "certify", work / "route.yaml", "--evidence", work / "counts.json", "--out",
                       work / "c.json", "--ephemeral-test-key", "--environment", "production")
    assert code == 2 and "cannot sign a production certificate" in err and not (work / "c.json").exists()


def test_certify_with_a_key_file_never_prints_the_key(work, capsys):
    sk = ed25519.Ed25519PrivateKey.generate()
    pem = sk.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    (work / "key.pem").write_bytes(pem)
    secret = pem.decode().splitlines()[1]
    code, out, err = run(capsys, "certify", work / "route.yaml", "--evidence", work / "counts.json", "--out",
                         work / "c.json", "--key", work / "key.pem", "--environment", "production", "--json")
    assert code == 0 and secret not in out + err and "ephemeral" not in out.lower()
    d = json.loads(out)
    assert d["certificate_file"] == str(work / "c.json") and d["key_source"].startswith("key file")
    assert (work / "c.json").exists() and (work / "c.issuer.json").exists()
    assert secret not in (work / "c.json").read_text() + (work / "c.issuer.json").read_text()
    code, out, err = run(capsys, "certify", work / "route.yaml", "--evidence", work / "counts.json", "--out",
                         work / "d.json", "--key", work / "route.yaml")
    assert code == 2 and "not an unencrypted PEM private key" in err


# ------------------------------------------------------------------------------------------------- logs, budget, atlas

def refunds(path, ok, failed_late):
    path.write_text("outcome,final_state\n" + "succeeded,succeeded\n" * ok + "succeeded,failed\n" * failed_late)
    return path


def test_certify_from_logs_counts_only_final_states(work, capsys):
    p = refunds(work / "refunds.csv", 300, 5)
    code, out, _ = run(capsys, "certify-from-logs", "--action", "refund", "--log", p)
    assert code == 0 and "300 successes at final state in 305 outcomes" in out
    assert "first report said success but the final state did not: 5" in out and "nothing was sent" in out
    code, out, _ = run(capsys, "certify-from-logs", "--action", "refund", "--log", p, "--json")
    d = json.loads(out)
    assert d["successes"] == 300 and d["n"] == 305 and d["reported_success_not_final"] == 5
    first_report_only = refunds(work / "r2.csv", 305, 0)           # what counting first reports would claim
    d2 = json.loads(run(capsys, "certify-from-logs", "--action", "refund", "--log", first_report_only, "--json")[1])
    assert d["lower_bound"] < d2["lower_bound"] - 0.02


def test_a_refund_that_succeeds_then_fails_must_not_count_as_a_success(work, capsys):
    p = refunds(work / "r.csv", 0, 40)
    code, out, _ = run(capsys, "certify-from-logs", "--action", "refund", "--log", p, "--json")
    d = json.loads(out)
    assert code == 0 and d["successes"] == 0 and d["lower_bound"] == 0.0 and d["failures"] == 40


def test_certify_from_logs_target_anytime_and_errors(work, capsys):
    p = refunds(work / "r.csv", 300, 0)
    code, out, _ = run(capsys, "certify-from-logs", "--action", "refund", "--log", p, "--anytime", "--target", 0.99)
    assert code == 1 and "cs_anytime" in out and "not reached" in out and "172 more clean outcomes" in out
    code, out, _ = run(capsys, "certify-from-logs", "--action", "refund", "--log", p, "--target", 0.99)
    assert code == 0 and "reached" in out and "not reached" not in out          # 0.05 ** (1 / 300) = 0.99006
    code, out, _ = run(capsys, "certify-from-logs", "--action", "refund", "--log", p, "--target", 0.9)
    assert code == 0 and "reached" in out
    (work / "bad.csv").write_text("a,b\n1,2\n")
    code, _, err = run(capsys, "certify-from-logs", "--action", "refund", "--log", work / "bad.csv")
    assert code == 2 and "no column 'outcome'" in err
    code, _, err = run(capsys, "certify-from-logs", "--action", "refund", "--log", work / "missing.csv")
    assert code == 2 and "cannot read" in err
    code, _, err = run(capsys, "certify-from-logs", "--action", "teleport", "--log", p)
    assert code == 2 and "unknown action" in err


def test_budget_numbers(capsys):
    for k, n in ((1, 299), (2, 735), (3, 1223)):
        code, out, _ = run(capsys, "budget", "--target", 0.99, "--delta", 0.05, "--factors", k)
        assert code == 0 and re.search(rf"\b{n}\b", out)
        d = json.loads(run(capsys, "budget", "--target", 0.99, "--delta", 0.05, "--factors", k, "--json")[1])
        assert d["n_per_factor"] == n and d["end_to_end"] == 299 and d["n_total"] == k * n
    code, out, _ = run(capsys, "budget", "--target", 0.99, "--delta", 0.05)
    assert code == 0 and "1 factor" in out


def test_atlas_show(capsys):
    code, out, _ = run(capsys, "atlas", "show", "--rail", "card")
    assert code == 0 and "rail card" in out and "735/735 [M]" in out and "source: https://" in out
    d = json.loads(run(capsys, "atlas", "show", "--rail", "card", "--json")[1])
    assert d["rails"]["card"]["void"]["unilateral"] == "yes"
    code, out, _ = run(capsys, "atlas", "show")
    assert code == 0 and out.startswith("# Reversibility Atlas")
    code, _, err = run(capsys, "atlas", "show", "--rail", "telegraph")
    assert code == 2 and "unknown rail" in err


# ------------------------------------------------------------------------------------------------- undo status

def test_undo_status_command(work, capsys):
    key = KeyPair.from_seed(b"cli-undo")
    rec = ActionRecord("transfer_reversal", "k", 1000, False, ((1000, "reversed"),), False, "reversed", "succeeded")
    o = UndoOutcome("pay-9", 0, 500, "psp_transfer_webhook", "webhook", 0, (rec,), False, "undone", True)
    DecisionLog(str(work / "undo.jsonl")).append(sign_outcome(o, key))
    (work / "signer.json").write_text(json.dumps(T.issuer_record(key.public)))
    code, out, _ = run(capsys, "undo-status", "--payment-id", "pay-9", "--store", work / "undo.jsonl", "--issuer",
                       work / "signer.json")
    assert code == 0 and "Payment pay-9: undone" in out and "transfer_reversal succeeded" in out
    other = KeyPair.from_seed(b"cli-other")
    (work / "other.json").write_text(json.dumps(T.issuer_record(other.public)))
    code, out, _ = run(capsys, "undo-status", "--payment-id", "pay-9", "--store", work / "undo.jsonl", "--issuer",
                       work / "other.json")
    assert code == 1 and "no-verified-record" in out and "did not verify" in out


# ------------------------------------------------------------------------------------------------- usage errors

def test_usage_and_input_errors_exit_2(work, capsys):
    assert run(capsys)[0] == 2
    assert run(capsys, "frobnicate")[0] == 2
    assert run(capsys, "plan")[0] == 2
    assert run(capsys, "plan", work / "route.yaml", "--bogus")[0] == 2
    assert run(capsys, "budget", "--target", 0.99)[0] == 2
    assert run(capsys, "verify", work / "cert.json", "--route", work / "route.yaml")[0] == 2       # no --issuer
    code, _, err = run(capsys, "plan", work / "missing.yaml")
    assert code == 2 and "meridian-r: error:" in err
    (work / "bad.yaml").write_text("hops: [unclosed")
    code, _, err = run(capsys, "plan", work / "bad.yaml")
    assert code == 2 and "not valid YAML" in err
    (work / "notamanifest.yaml").write_text("payment_id: x\n")
    code, _, err = run(capsys, "plan", work / "notamanifest.yaml")
    assert code == 2 and "missing field(s)" in err
    code, _, err = run(capsys, "plan", work / "route.yaml", "--evidence", work / "nowhere")
    assert code == 2 and "neither a directory nor a file" in err
    code, _, err = run(capsys, "plan", work / "route.yaml", "--target", 1.5, "--evidence", work / "counts.json")
    assert code == 2 and "target" in err
    code, _, err = run(capsys, "budget", "--target", 2, "--delta", 0.05)
    assert code == 2 and "target" in err
    (work / "garbage.json").write_text("not json")
    code, _, err = run(capsys, "verify", work / "garbage.json", "--route", work / "route.yaml", "--issuer",
                       work / "garbage.json")
    assert code == 2
    assert run(capsys, "--help")[0] == 0 and run(capsys, "plan", "--help")[0] == 0


def test_serve_mcp_without_the_package_is_a_clear_error(work, capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "mcp", None)               # makes `import mcp...` fail as if not installed
    code, _, err = run(capsys, "serve-mcp")
    assert code == 2 and "optional mcp package" in err


# ------------------------------------------------------------------------------------------------- the quick start

def quickstart_blocks():
    text = open(os.path.join(ROOT, "docs", "paper2", "QUICKSTART.md"), encoding="utf-8").read()
    return re.findall(r"```bash\n(.*?)```", text, re.S)


def test_quickstart_manifest_is_the_spec_example():
    block = next(b for b in quickstart_blocks() if b.startswith("cat > route.yaml"))
    yaml_text = block.split("<<'EOF'\n", 1)[1].rsplit("EOF", 1)[0]
    assert RouteManifest.loads(yaml_text) == RouteManifest.loads(EXAMPLE)


@pytest.mark.skipif(shutil.which("openssl") is None or shutil.which("bash") is None or shutil.which("awk") is None,
                    reason="the quick start uses openssl, bash and awk")
@pytest.mark.skipif(not os.path.isdir(os.path.join(ROOT, "results", "paper2", "raw")), reason="archived data absent")
def test_quickstart_commands_run_as_written(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    os.symlink(os.path.join(ROOT, "results"), tmp_path / "results")
    shim = tmp_path / "bin"
    shim.mkdir()
    exe = shim / "meridian-r"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m meridian.rws.cli "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    env = {**os.environ, "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}", "PYTHONPATH": ROOT,
           "PYTHONDONTWRITEBYTECODE": "1"}
    blocks = quickstart_blocks()
    assert len(blocks) >= 10
    outputs = []
    for b in blocks:
        r = subprocess.run(["bash", "-e", "-c", b], cwd=work, env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, f"{b}\n--- stdout\n{r.stdout}\n--- stderr\n{r.stderr}"
        outputs.append(r.stdout)
    out = "\n".join(outputs)
    assert "rail card" in out and "735/735 [M]" in out                                   # atlas
    assert "REJECT (evidence-limited)" in out and "318 more clean outcomes" in out          # plan on archived data
    assert "PLAN: every deviable hop reaches 0.99" in out                                   # plan on counts
    assert "Certificate written to cert.json" in out and "ephemeral test key" in out
    assert out.count("reason: status-unchecked") == 1 and out.count("OK: meridian-r/2 certificate") == 1
    assert "reason: bad-signature" in out and "reason: route-mismatch" in out
    assert "exit status 1" in out and out.count("exit status") == 5
    assert "300 successes at final state in 305 outcomes" in out and "not reached" in out
    assert "735" in out and "1223" not in out and (work / "cert.issuer.json").exists()
    assert (work / "key.pem").exists() and ("BEGIN " + "PRIVATE KEY") not in out


def test_packaging_declares_the_console_script_and_the_optional_extras():
    import importlib
    import tomllib
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as fh:
        proj = tomllib.load(fh)["project"]
    module, _, attr = proj["scripts"]["meridian-r"].partition(":")
    assert getattr(importlib.import_module(module), attr) is main
    assert proj["optional-dependencies"]["mcp"][0].startswith("mcp>=")
    assert any(d.startswith("jsonschema") for d in proj["optional-dependencies"]["dev"])
    assert not any(d.startswith(("mcp", "jsonschema")) for d in proj["dependencies"])     # both stay optional
    assert not any(d.startswith("mcp") for d in proj["optional-dependencies"]["dev"])


def test_certify_from_logs_options_for_maturity_strata_and_personal_data(work, capsys):
    rows = ["time,merchant,outcome,final_state"]
    rows += [f"{1000 + i},{'a' if i % 2 else 'b'},succeeded,{'succeeded' if (i % 2 or i % 8) else 'failed'}"
             for i in range(400)]
    rows += [f"{90_000 + i},a,succeeded," for i in range(60)]                        # too young to have a final state
    log = work / "ops.csv"
    log.write_text("\n".join(rows) + "\n")
    code, out, _ = run(capsys, "certify-from-logs", "--action", "refund", "--log", str(log), "--time-column", "time",
                       "--as-of", "90100", "--by", "merchant")
    assert code == 0 and "400 of 460 outcomes are at least" in out and "60 younger ones left out" in out
    assert "by merchant (2 strata" in out and "WARNING: success rates differ between strata" in out
    d = json.loads(run(capsys, "certify-from-logs", "--action", "refund", "--log", str(log), "--time-column", "time",
                       "--as-of", "90100", "--by", "merchant", "--json")[1])
    assert d["maturity"]["immature_excluded"] == 60 and d["strata"]["weakest"] == "b"

    pan = "4111111111111111"
    leaky = work / "leaky.csv"
    leaky.write_text(f"outcome,final_state,card\nsucceeded,succeeded,{pan}\n")
    code, out, err = run(capsys, "certify-from-logs", "--action", "refund", "--log", str(leaky))
    assert code == 2 and "card_number_like" in (out + err) and pan not in out + err
    code, out, _ = run(capsys, "certify-from-logs", "--action", "refund", "--log", str(leaky), "--allow-column", "card")
    assert code == 0 and "1 successes at final state in 1 outcomes" in out
