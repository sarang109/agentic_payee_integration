"""The undo loop's journal: append-only, fsynced, hash-chained, tolerant of a torn last write."""

import json

import pytest

from meridian.rws.journal import GENESIS, Journal, JournalError, resume_state, verify_chain


def test_records_are_chained_and_survive_a_reopen(tmp_path):
    p = str(tmp_path / "j.jsonl")
    with Journal(p) as j:
        a = j.append("intent", "p1", 0, action="refund", key="k1", issued_ms=1000)
        b = j.append("result", "p1", 0, action="refund", key="k1", record={"x": 1})
        assert a["prev"] == GENESIS and b["prev"] != GENESIS and (a["seq"], b["seq"]) == (0, 1)
    with Journal(p) as j2:
        assert [r["kind"] for r in j2.records()] == ["intent", "result"]
        c = j2.append("outcome", "p1", 0, signed={"s": 1})
        assert c["seq"] == 2 and c["prev"] != b["prev"]
    assert verify_chain(p) == 3


def test_a_record_changed_or_removed_in_the_middle_breaks_the_chain(tmp_path):
    p = tmp_path / "j.jsonl"
    with Journal(str(p)) as j:
        for i in range(4):
            j.append("intent", "p1", i, action="refund", key=f"k{i}", issued_ms=i)
    lines = p.read_text().splitlines()
    tampered = json.loads(lines[1])
    tampered["issued_ms"] = 99
    p.write_text("\n".join([lines[0], json.dumps(tampered, sort_keys=True, separators=(",", ":")), *lines[2:]]) + "\n")
    with pytest.raises(JournalError):
        Journal(str(p))
    p.write_text("\n".join([lines[0], *lines[2:]]) + "\n")                 # a record removed
    with pytest.raises(JournalError):
        Journal(str(p))


def test_a_torn_last_write_is_not_a_record_and_the_next_append_starts_a_new_line(tmp_path):
    p = tmp_path / "j.jsonl"
    with Journal(str(p)) as j:
        j.append("intent", "p1", 0, action="refund", key="k1", issued_ms=1)
        j.append("result", "p1", 0, action="refund", key="k1", record={})
    full = p.read_bytes()
    p.write_bytes(full[:-17])                                                # the crash cut the last line short
    with Journal(str(p)) as j2:
        assert [r["kind"] for r in j2.records()] == ["intent"]
        j2.append("error", "p1", 0, action="refund", key="k1", error="TimeoutError")
    with Journal(str(p)) as j3:
        assert [r["kind"] for r in j3.records()] == ["intent", "error"]
    assert verify_chain(str(p)) == 2


def test_unknown_kind_and_unknown_version_are_refused(tmp_path):
    p = tmp_path / "j.jsonl"
    with Journal(str(p)) as j:
        with pytest.raises(ValueError):
            j.append("rumour", "p1", 0)
        j.append("intent", "p1", 0, action="a", key="k", issued_ms=0)
        j.append("intent", "p1", 1, action="a", key="k2", issued_ms=0)
    lines = p.read_text().splitlines()
    bad = json.loads(lines[0])
    bad["v"] = "meridian-r/journal/9"
    p.write_text("\n".join([json.dumps(bad), lines[1]]) + "\n")
    with pytest.raises(JournalError):
        Journal(str(p))


def test_resume_state_separates_finished_hops_from_requests_with_no_result(tmp_path):
    p = str(tmp_path / "j.jsonl")
    with Journal(p) as j:
        j.append("intent", "p1", 0, action="refund", key="k1", issued_ms=5)
        j.append("result", "p1", 0, action="refund", key="k1", record={"r": 1})
        j.append("intent", "p1", 0, action="transfer_reversal", key="k2", issued_ms=9)
        j.append("intent", "p1", 1, action="refund", key="k3", issued_ms=7)
        j.append("outcome", "p1", 1, signed={"s": 1})
        st0 = resume_state(j.for_hop("p1", 0))
        st1 = resume_state(j.for_hop("p1", 1))
    assert st0["outcome"] is None and list(st0["pending"]) == ["k2"] and list(st0["results"]) == ["k1"]
    assert st1["outcome"] == {"s": 1} and list(st1["pending"]) == ["k3"]
    assert st0["pending"]["k2"]["issued_ms"] == 9


def test_an_unterminated_last_line_is_torn_even_when_it_parses(tmp_path):
    p = tmp_path / "j.jsonl"
    with Journal(str(p), fsync=False) as j:
        j.append("intent", "p1", 0, action="refund", key="k0", issued_ms=0)
        j.append("intent", "p1", 1, action="refund", key="k1", issued_ms=1)
    data = p.read_bytes()
    p.write_bytes(data[:-1])                    # the final newline never reached the disk: never acknowledged
    with Journal(str(p), fsync=False) as j2:
        assert [r["key"] for r in j2.records()] == ["k0"]
        j2.append("intent", "p1", 2, action="refund", key="k2", issued_ms=2)
    assert verify_chain(str(p)) == 2
