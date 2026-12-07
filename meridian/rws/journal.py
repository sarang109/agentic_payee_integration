"""Durable journal of the undo loop (Paper 2, MERIDIAN-R): what was about to be done, and what happened.

An undo loop that keeps its state only in memory forgets, on a crash, that it already asked the processor to reverse a
transfer. The idempotency key (``respond.idempotency_key``) makes asking again harmless at the processor, but the new
process still needs to know that it asked, when (so the finality horizon runs from the original request and is not
restarted), and what the outcome was if there was one. The journal is that record: append-only JSON lines, each
written and flushed to disk before the loop goes on.

    intent    written before the action is requested (payment, hop, action, key, request time)
    error     the adapter raised (kind of error); the state of the action at the processor is then unknown
    result    the action reached a final state (or was left unresolved): its record
    outcome   the signed outcome of the hop (``respond.sign_outcome``)

Each line carries the digest of the line before it, so a record cannot be removed or changed from the middle without
the chain breaking (``verify_chain``). A final line cut short by a crash (no newline, or not JSON) is a torn write: it
is ignored on reading and removed when the journal is opened: the record it would have been was never
acknowledged, and the next append starts a clean line.
This is the journal of one process on one disk; it is not a replicated log and does not protect against deleting the
whole file.
"""

from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict, Iterator, List, Mapping, Optional

from ..core.canon import canonical, digest

JOURNAL_VERSION = "meridian-r/journal/1"
KINDS = ("intent", "error", "result", "outcome")
GENESIS = "0" * 64


class JournalError(ValueError):
    """A journal whose chain is broken or whose record is malformed."""


def _line(rec: Mapping[str, Any]) -> bytes:
    return canonical(rec) + b"\n"


class Journal:
    """Append-only, fsynced JSON-lines journal. ``fsync=False`` is for tests that need speed, not for operation."""

    def __init__(self, path: str, *, fsync: bool = True) -> None:
        self.path, self._fsync = path, fsync
        self._lock = threading.Lock()
        self._records, self._tail, valid = self._load()
        if os.path.exists(path) and os.path.getsize(path) > valid:
            with open(path, "r+b") as fh:           # drop the torn final write: it was never acknowledged
                fh.truncate(valid)
        self._fh = open(path, "ab")

    # -- reading ------------------------------------------------------------------------------------------
    def _load(self):
        recs: List[Dict[str, Any]] = []
        prev, valid = GENESIS, 0
        if not os.path.exists(self.path):
            return recs, prev, valid
        with open(self.path, "rb") as fh:
            lines = fh.read().split(b"\n")
        for i, raw in enumerate(lines):
            if not raw:
                valid += 1 if i < len(lines) - 1 else 0
                continue
            last = all(not x for x in lines[i + 1:])
            if last and i == len(lines) - 1:
                break                              # no terminating newline: torn even if it parses (unacknowledged)
            try:
                rec = json.loads(raw)
                if not isinstance(rec, dict) or rec.get("prev") != prev or rec.get("kind") not in KINDS:
                    raise ValueError("bad record")
                if rec.get("v") != JOURNAL_VERSION:
                    raise ValueError("bad version")
            except ValueError as e:
                if last:
                    break                          # a torn final write: never acknowledged, so not a record
                raise JournalError(f"journal {self.path!r} line {i + 1}: {e}") from e
            recs.append(rec)
            prev = digest(rec)
            valid += len(raw) + 1
        return recs, prev, valid

    def records(self, kind: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            return [r for r in self._records if kind is None or r["kind"] == kind]

    def for_hop(self, payment_id: str, hop: int) -> List[Dict[str, Any]]:
        return [r for r in self.records() if r["payment"] == payment_id and r["hop"] == hop]

    def __iter__(self) -> Iterator[Dict[str, Any]]:
        return iter(self.records())

    # -- writing ------------------------------------------------------------------------------------------
    def append(self, kind: str, payment_id: str, hop: int, **data: Any) -> Dict[str, Any]:
        """Write one record and return it. The record is on disk (flushed and, unless disabled, fsynced) before
        this returns."""
        if kind not in KINDS:
            raise ValueError(f"journal kind must be one of {', '.join(KINDS)}")
        with self._lock:
            rec = {"v": JOURNAL_VERSION, "kind": kind, "payment": payment_id, "hop": hop, "seq": len(self._records),
                   "prev": self._tail, **data}
            self._fh.write(_line(rec))
            self._fh.flush()
            if self._fsync:
                os.fsync(self._fh.fileno())
            self._records.append(rec)
            self._tail = digest(rec)
            return rec

    def close(self) -> None:
        with self._lock:
            if not self._fh.closed:
                self._fh.close()

    def __enter__(self) -> "Journal":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def verify_chain(path: str) -> int:
    """Number of records in the journal at ``path``; raises ``JournalError`` if the chain is broken anywhere but at a
    torn last line."""
    with Journal(path, fsync=False) as j:
        return len(j.records())


# ------------------------------------------------------------------ what a restarted loop needs to know

def resume_state(records: List[Mapping[str, Any]]) -> Dict[str, Any]:
    """From the records of one hop: the signed outcome if the hop finished, else, per action key, the request time of
    an action that was requested and has no result yet (``pending``), and the results already recorded."""
    done: Optional[Mapping[str, Any]] = None
    pending: Dict[str, Mapping[str, Any]] = {}
    results: Dict[str, Mapping[str, Any]] = {}
    for r in records:
        if r["kind"] == "outcome":
            done = r.get("signed")
        elif r["kind"] == "intent":
            pending[r["key"]] = r
        elif r["kind"] == "result":
            pending.pop(r["key"], None)
            results[r["key"]] = r
    return {"outcome": done, "pending": pending, "results": results}
