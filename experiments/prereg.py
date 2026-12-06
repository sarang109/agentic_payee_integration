"""Pre-registration locks.

    python -m experiments.prereg status      # show both locks
    python -m experiments.prereg lock-v2     # write preregistration/LOCK_V2
    python -m experiments.prereg lock-p2     # write preregistration/LOCK_P2 (Paper 2)
    python -m experiments.prereg lock-p2-amendment 1   # write preregistration/LOCK_P2_A1

The v1 file (H1-H5) is locked in ``preregistration/LOCK``. The v2 file (H6) has
its own lock and records the SHA-256 of the v1 file. ``lock-v2`` refuses to
overwrite an existing lock: a changed file means a new registration, not an
edit.
"""

from __future__ import annotations

import glob
import hashlib
import os
import sys
from typing import Dict, List, Tuple

import yaml

from .common import ROOT

PREREG = os.path.join(ROOT, "preregistration")
V1 = os.path.join(PREREG, "hypotheses.yaml")
V1_LOCK = os.path.join(PREREG, "LOCK")
V2 = os.path.join(PREREG, "hypotheses_v2.yaml")
V2_LOCK = os.path.join(PREREG, "LOCK_V2")
P2 = os.path.join(PREREG, "paper2.yaml")
P2_LOCK = os.path.join(PREREG, "LOCK_P2")


def sha256_file(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _read_lock(path: str) -> str | None:
    if not os.path.exists(path):
        return None
    with open(path) as fh:
        return fh.read().strip()


def v1_ok() -> Tuple[bool, str]:
    h = sha256_file(V1)
    return h == _read_lock(V1_LOCK), h


def v2_status() -> Dict[str, object]:
    """State of the second registration. ``ok`` is true only if the v1 lock
    holds, the v2 file records the v1 hash, and the v2 file matches its lock."""
    out: Dict[str, object] = {"v1_ok": False, "v2_present": os.path.exists(V2), "v2_locked": False,
                              "v2_sha256": None, "ok": False, "reason": ""}
    out["v1_ok"] = v1_ok()[0]
    if not out["v2_present"]:
        out["reason"] = "preregistration/hypotheses_v2.yaml is missing"
        return out
    out["v2_sha256"] = sha256_file(V2)
    lock = _read_lock(V2_LOCK)
    if lock is None:
        out["reason"] = "preregistration/LOCK_V2 does not exist: lock hypotheses_v2.yaml before running E11"
        return out
    out["v2_locked"] = True
    with open(V2) as fh:
        recorded = (yaml.safe_load(fh) or {}).get("v1_sha256")
    if not out["v1_ok"]:
        out["reason"] = "preregistration/hypotheses.yaml does not match preregistration/LOCK"
    elif recorded != sha256_file(V1):
        out["reason"] = "v1_sha256 in hypotheses_v2.yaml does not match preregistration/hypotheses.yaml"
    elif out["v2_sha256"] != lock:
        out["reason"] = "hypotheses_v2.yaml changed after it was locked"
    else:
        out["ok"] = True
    return out


def load_v2() -> dict:
    with open(V2) as fh:
        return yaml.safe_load(fh)


def lock_v2() -> int:
    if os.path.exists(V2_LOCK):
        print("preregistration/LOCK_V2 already exists; a changed registration needs a new file, not an edit.")
        return 1
    if not v1_ok()[0]:
        print("preregistration/hypotheses.yaml does not match preregistration/LOCK; refusing to lock v2.")
        return 1
    with open(V2) as fh:
        if (yaml.safe_load(fh) or {}).get("v1_sha256") != sha256_file(V1):
            print("v1_sha256 in hypotheses_v2.yaml does not match preregistration/hypotheses.yaml.")
            return 1
    h = sha256_file(V2)
    with open(V2_LOCK, "w") as fh:
        fh.write(h + "\n")
    print(f"locked hypotheses_v2.yaml: {h}")
    return 0


def p2_status() -> Dict[str, object]:
    """State of the Paper 2 registration: present, locked, and unchanged."""
    out: Dict[str, object] = {"present": os.path.exists(P2), "locked": False, "sha256": None, "ok": False,
                              "reason": ""}
    if not out["present"]:
        out["reason"] = "preregistration/paper2.yaml is missing"
        return out
    out["sha256"] = sha256_file(P2)
    lock = _read_lock(P2_LOCK)
    if lock is None:
        out["reason"] = "preregistration/LOCK_P2 does not exist: lock paper2.yaml before collecting data"
    elif lock != out["sha256"]:
        out["locked"] = True
        out["reason"] = "paper2.yaml changed after it was locked"
    else:
        out["locked"] = out["ok"] = True
        bad = [a for a in p2_amendments() if not a["ok"]]
        if bad:
            out["ok"], out["reason"] = False, bad[0]["reason"]
    out["amendments"] = [{k: a[k] for k in ("k", "sha256", "locked", "ok")} for a in p2_amendments()]
    return out


def p2_amendments() -> List[Dict[str, object]]:
    """Amendments to the Paper 2 registration (paper2_amendment<k>.yaml), each
    with its own lock LOCK_P2_A<k> and the SHA-256 of paper2.yaml it amends."""
    out = []
    for path in sorted(glob.glob(os.path.join(PREREG, "paper2_amendment*.yaml"))):
        k = os.path.basename(path)[len("paper2_amendment"):-len(".yaml")]
        lock_path = os.path.join(PREREG, f"LOCK_P2_A{k}")
        h, lock = sha256_file(path), _read_lock(lock_path)
        try:
            with open(path) as fh:
                base = (yaml.safe_load(fh) or {}).get("amends_sha256")
            malformed = False
        except yaml.YAMLError:
            base, malformed = None, True
        a = {"k": k, "path": path, "lock_path": lock_path, "sha256": h, "locked": lock is not None,
             "ok": not malformed and lock == h and os.path.exists(P2) and base == sha256_file(P2), "reason": ""}
        if malformed:
            a["reason"] = f"{os.path.basename(path)} is not valid YAML"
        elif lock is None:
            a["reason"] = f"{os.path.basename(path)} is not locked"
        elif lock != h:
            a["reason"] = f"{os.path.basename(path)} changed after it was locked"
        elif base != sha256_file(P2):
            a["reason"] = f"{os.path.basename(path)} does not record the SHA-256 of paper2.yaml"
        out.append(a)
    return out


def unsettled(x) -> bool:
    """True while any value in a registration is still the placeholder `confirm`."""
    if isinstance(x, dict):
        return any(unsettled(v) for v in x.values())
    if isinstance(x, list):
        return any(unsettled(v) for v in x)
    return x == "confirm"


def lock_p2_amendment(k: str) -> int:
    path = os.path.join(PREREG, f"paper2_amendment{k}.yaml")
    lock_path = os.path.join(PREREG, f"LOCK_P2_A{k}")
    if not os.path.exists(path):
        print(f"{path} does not exist")
        return 1
    if os.path.exists(lock_path):
        print(f"{os.path.basename(lock_path)} already exists; a further change needs a new amendment.")
        return 1
    with open(path) as fh:
        amendment = yaml.safe_load(fh) or {}
    if amendment.get("amends_sha256") != sha256_file(P2):
        print("amends_sha256 does not match preregistration/paper2.yaml; refusing to lock.")
        return 1
    if unsettled(amendment) or amendment.get("date") is None:
        print("the amendment still has values marked `confirm` or no date; settle them first.")
        return 1
    h = sha256_file(path)
    with open(lock_path, "w") as fh:
        fh.write(h + "\n")
    print(f"locked {os.path.basename(path)}: {h}")
    return 0


def lock_p2() -> int:
    if os.path.exists(P2_LOCK):
        print("preregistration/LOCK_P2 already exists; a changed registration needs a new file, not an edit.")
        return 1
    with open(P2) as fh:
        reg = yaml.safe_load(fh) or {}

    if unsettled(reg) or reg.get("registered") is None:
        print("paper2.yaml still has values marked `confirm` or no registration date; settle them first.")
        return 1
    h = sha256_file(P2)
    with open(P2_LOCK, "w") as fh:
        fh.write(h + "\n")
    print(f"locked paper2.yaml: {h}")
    return 0


def main(argv) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd == "lock-v2":
        return lock_v2()
    if cmd == "lock-p2":
        return lock_p2()
    if cmd == "lock-p2-amendment":
        return lock_p2_amendment(argv[2] if len(argv) > 2 else "1")
    if cmd == "status":
        print("v1:", "locked, unchanged" if v1_ok()[0] else "MISMATCH")
        s = v2_status()
        print("v2:", "locked, unchanged" if s["ok"] else f"not usable: {s['reason']}")
        p = p2_status()
        print("p2:", "locked, unchanged" if p["ok"] else f"not usable: {p['reason']}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
