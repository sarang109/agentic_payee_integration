"""Failure-domain map: which observers share an upstream dependency.

``config/domains.yaml`` records, for every observer in ``config/rails.yaml``,
its operator, upstream dependency (sequencer, card network, PSP) and hosting
provider where known, and the failure domain those facts imply. Every fact
carries a source; a field without a source is treated as unknown, and an
observer without a documented domain is placed in its own domain only when
the caller asks for that (``unknown="own"``), never silently.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import yaml

_CONFIG = os.path.join(os.path.dirname(__file__), "..", "..", "config", "domains.yaml")
FACTS = ("operator", "upstream", "hosting")


@dataclass
class ObserverDomain:
    observer: str
    domain: Optional[str]
    facts: Dict[str, Optional[str]] = field(default_factory=dict)
    sources: Dict[str, Optional[str]] = field(default_factory=dict)

    def documented(self, fact: str) -> bool:
        return self.facts.get(fact) is not None and bool(self.sources.get(fact))


def load_domains(path: Optional[str] = None) -> Dict[str, ObserverDomain]:
    path = os.path.abspath(path or _CONFIG)
    with open(path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}
    out: Dict[str, ObserverDomain] = {}
    for name, spec in (cfg.get("observers") or {}).items():
        spec = spec or {}
        facts = {k: (spec.get(k) or {}).get("value") for k in FACTS}
        sources = {k: (spec.get(k) or {}).get("source") for k in FACTS}
        dom = spec.get("domain") or {}
        domain = dom.get("value") if dom.get("source") or dom.get("derived_from") else None
        out[name] = ObserverDomain(name, domain, facts, sources)
    return out


def domain_assignment(observers: List[str], domains: Dict[str, ObserverDomain],
                      unknown: str = "error") -> List[int]:
    """Domain index per observer, for ``joint.DomainMixture`` and T2'.
    ``unknown`` is "error" (refuse) or "own" (a separate domain each)."""
    labels: Dict[str, int] = {}
    out = []
    for o in observers:
        d = domains.get(o)
        label = d.domain if d is not None else None
        if label is None:
            if unknown != "own":
                raise KeyError(f"no documented failure domain for observer {o!r}")
            label = f"unknown:{o}"
        out.append(labels.setdefault(label, len(labels)))
    return out
