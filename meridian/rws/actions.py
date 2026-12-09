"""Post-authorization actions and their state machines (Paper 2, Lemma F).

An action a is issued at time tau and reports a provisional outcome after d_a;
its final outcome is fixed only after the finality horizon h_a. A refund that
Stripe reports as ``succeeded`` can later turn ``failed`` (E-R1: 50 of 50
asynchronous-failure refunds), so counting the first success report overstates
recovery by Pr[reported success and not final success].

``Action`` records, for one action on one rail, whether the verifier can take it
without anyone else's decision (``unilateral``: True, False, or "conditional"
when the verifier can start it but needs a precondition or another party's
accepting decision), its window, the states it reports, the finality horizon
and the fallback used when it fails. The catalogue is read from
``config/atlas.yaml``; the states are the object statuses the measurement
harness records.

``final_outcome`` classifies a complete sequence of reported states (observed up
to the finality horizon): the last state decides, and no state may follow a
final one.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple, Union

import yaml

ACTION_NAMES = ("void", "refund", "transfer_reversal", "payout_hold", "payout_cancel", "escrow_release",
                "escrow_refund", "chargeback", "recall_request")
SUCCEEDED, FAILED, PENDING = "succeeded", "failed", "pending"

_CONFIG = os.path.join(os.path.dirname(__file__), "..", "..", "config", "atlas.yaml")

Unilateral = Union[bool, str]


def check_unilateral(u: Any) -> Unilateral:
    if u is True or u is False or u == "conditional":
        return u
    raise ValueError(f"unilateral must be true, false or 'conditional', got {u!r} "
                     "(write the YAML values yes and no as true and false)")


def unilateral_label(u: Unilateral) -> str:
    return "conditional" if u == "conditional" else ("yes" if u else "no")


@dataclass(frozen=True)
class Action:
    name: str
    rail: str
    unilateral: Unilateral
    window_s: Optional[float] = None
    provisional_states: Tuple[str, ...] = ()
    final_states: Tuple[str, ...] = ()
    success_states: Tuple[str, ...] = ()
    finality_horizon_s: Optional[float] = None
    fallback: Optional[str] = None
    notes: str = ""

    def __post_init__(self) -> None:
        if self.name not in ACTION_NAMES:
            raise ValueError(f"unknown action {self.name!r}")
        check_unilateral(self.unilateral)
        if set(self.provisional_states) & set(self.final_states):
            raise ValueError(f"{self.rail}.{self.name}: a state cannot be both provisional and final")
        if not set(self.success_states) <= set(self.provisional_states) | set(self.final_states):
            raise ValueError(f"{self.rail}.{self.name}: success states must be provisional or final states")
        for what, v in (("window_s", self.window_s), ("finality_horizon_s", self.finality_horizon_s)):
            if v is not None and v < 0:
                raise ValueError(f"{self.rail}.{self.name}: {what} must be non-negative")
        if self.fallback is not None and (self.fallback not in ACTION_NAMES or self.fallback == self.name):
            raise ValueError(f"{self.rail}.{self.name}: fallback {self.fallback!r} must be another action")

    def final_outcome(self, states: Sequence[str]) -> str:
        """"succeeded", "failed" or "pending" for a complete sequence of reported states:
        refund ``succeeded`` then ``failed`` is failed; ``pending`` then ``succeeded`` is succeeded."""
        known = set(self.provisional_states) | set(self.final_states)
        if not known:
            raise ValueError(f"{self.rail}.{self.name} has no state machine")
        if not states:
            raise ValueError("no states reported")
        for i, s in enumerate(states):
            if s not in known:
                raise ValueError(f"{self.rail}.{self.name}: unknown state {s!r}")
            if i and states[i - 1] in self.final_states:
                raise ValueError(f"{self.rail}.{self.name}: state {s!r} reported after final state {states[i - 1]!r}")
        last = states[-1]
        if last in self.success_states:
            return SUCCEEDED
        return FAILED if last in self.final_states else PENDING

    def provisional_success_overstatement(self, runs: Sequence[Sequence[str]]) -> float:
        """Share of runs whose first report was a success but whose final outcome is not:
        Pr[S_reported and not S_final], the first term of Lemma 1 (i) only. It equals the gap
        Pr[S_reported] - Pr[S_final] exactly when no reported non-success is later turned into a success; use
        ``provisional_report_gap`` for the gap itself."""
        if not runs:
            raise ValueError("no runs")
        bad = sum(1 for r in runs if r[0] in self.success_states and self.final_outcome(r) != SUCCEEDED)
        return bad / len(runs)

    def provisional_report_gap(self, runs: Sequence[Sequence[str]]) -> float:
        """Pr[S_reported] - Pr[S_final] over complete runs: the first term of Lemma 1 (i) minus the second,
        Pr[not S_reported and S_final] (a pending report later turned into a success). Positive when first reports
        overstate success; negative when they understate it."""
        if not runs:
            raise ValueError("no runs")
        rep = sum(1 for r in runs if r[0] in self.success_states)
        fin = sum(1 for r in runs if self.final_outcome(r) == SUCCEEDED)
        return (rep - fin) / len(runs)


def _horizon(cell: Mapping) -> Optional[float]:
    """Largest measured or documented finality horizon of a cell and its scenarios, in seconds."""
    blocks = [cell.get("finality_horizon")] + [s.get("finality_horizon") for s in cell.get("scenarios", [])]
    vals = [b.get("max_s", b.get("p90_s")) for b in blocks if b]
    vals = [v for v in vals if v is not None]
    return max(vals) if vals else None


def action_from_cell(rail: str, name: str, cell: Mapping, machine: Optional[Mapping]) -> Action:
    m = machine or {}
    return Action(name, rail, check_unilateral(cell["unilateral"]), cell.get("window_s"),
                  tuple(m.get("provisional_states", ())), tuple(m.get("final_states", ())),
                  tuple(m.get("success_states", ())), _horizon(cell), cell.get("fallback"),
                  str(cell.get("note") or "").strip())


def load_catalogue(path: Optional[str] = None) -> Dict[Tuple[str, str], Action]:
    """Actions keyed by (rail, action name) from the Atlas file. A cell whose provenance is unknown has no
    unilateral value yet and is left out."""
    with open(os.path.abspath(path or _CONFIG), encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    machines = cfg.get("state_machines", {})
    out: Dict[Tuple[str, str], Action] = {}
    for rail, cells in cfg["cells"].items():
        for name, cell in cells.items():
            if cell.get("unilateral") is None:
                continue
            m = machines.get(name)
            out[(rail, name)] = action_from_cell(rail, name, cell, m if m and rail in m.get("rails", ()) else None)
    return out
