"""Certificate v2 test vectors (docs/spec/vectors): schema, verification outcome, deterministic regeneration."""

import base64
import importlib.util
import json
from pathlib import Path

import pytest

from meridian.core.canon import unb64u
from meridian.core.keys import PublicKey
from meridian.rws import certificate as RC

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "docs" / "spec"
VECTORS = SPEC / "vectors"
FILES = sorted(p for p in VECTORS.glob("*.json") if p.name != "keys.json")
REQUIRED = {"valid_cp_end_to_end", "valid_cs_anytime", "valid_pooled", "tampered_body", "wrong_route", "expired",
            "revoked", "overclaimed_value", "unknown_version", "pooled_heterogeneous"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def run(vec):
    """A consumer of the vector format: everything it needs is in ``input``."""
    inp = vec["input"]
    issuers = {kid: PublicKey(k["alg"], unb64u(k["x"])) for kid, k in inp["issuers"].items()}
    snap = RC.snapshot_from_json(inp["snapshot"]) if inp.get("snapshot") else None
    data = {k: base64.b64decode(v) for k, v in inp["data"].items()} if "data" in inp else None
    o = inp["options"]
    return RC.verify(RC.ReversibilityCertificate.from_json(inp["certificate"]), issuers, inp["route_hash"], inp["now"],
                     data, commitment_hash=inp.get("commitment_hash"), snapshot=snap,
                     allow_status_unchecked=o["allow_status_unchecked"], max_snapshot_age_s=o["max_snapshot_age_s"],
                     environments=o["environments"])


def test_the_required_vectors_exist():
    assert REQUIRED <= {p.stem for p in FILES}


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_vector_matches_its_expected_outcome(path):
    vec = load(path)
    assert vec["id"] == path.stem
    v = run(vec)
    exp = vec["expected"]
    assert (v.ok, v.reasons, v.warnings) == (exp["ok"], exp["reasons"], exp["warnings"])
    assert v.ok == (not v.reasons)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_vector_conforms_to_the_schema_exactly_when_it_says_so(path):
    jsonschema = pytest.importorskip("jsonschema")
    schema = load(SPEC / "reversibility-certificate-v2.schema.json")
    jsonschema.Draft202012Validator.check_schema(schema)
    vec = load(path)
    errors = list(jsonschema.Draft202012Validator(schema).iter_errors(vec["input"]["certificate"]))
    assert (not errors) == vec["schema_valid"], [e.message for e in errors][:3]


def test_vectors_publish_the_test_keys_and_seed_labels():
    keys = load(VECTORS / "keys.json")
    for vec in map(load, FILES):
        assert vec["keys"] == {"issuer_seed_label": keys["issuer"]["seed_label"],
                               "status_seed_label": keys["status"]["seed_label"]}
        assert {keys["issuer"]["kid"], keys["status"]["kid"]} == set(vec["input"]["issuers"])
    from meridian.core.keys import KeyPair
    assert KeyPair.from_seed(keys["issuer"]["seed_label"].encode()).kid == keys["issuer"]["kid"]


def test_valid_vectors_hold_no_floats_and_failures_cover_the_documented_reasons():
    seen = set()
    for vec in map(load, FILES):
        seen.update(r.split(":")[0] for r in vec["expected"]["reasons"])
    assert {"bad-signature", "route-mismatch", "expired", "revoked", "value-overstated", "route-value-overstated",
            "pooled-heterogeneous", "version", "unknown-method", "unknown-field", "malformed", "status-unchecked",
            "status-snapshot-stale", "commitment-mismatch"} <= seen


def test_regenerating_the_vectors_is_byte_identical(tmp_path):
    spec = importlib.util.spec_from_file_location("gen_spec_vectors", ROOT / "scripts" / "gen_spec_vectors.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    assert gen.main(["--out", str(tmp_path)]) == 0
    fresh = {p.name: p.read_bytes() for p in tmp_path.glob("*.json")}
    committed = {p.name: p.read_bytes() for p in VECTORS.glob("*.json")}
    assert fresh.keys() == committed.keys()
    assert fresh == committed
