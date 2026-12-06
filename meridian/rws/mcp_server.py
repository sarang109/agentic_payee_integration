"""MCP server for MERIDIAN-R: lets an agent ask "can I undo this?" before it pays (Paper 2).

Three tools, each a thin wrapper over ``tools.py`` (which holds the logic and is tested directly):

    plan_reversibility(route, evidence, target, amount)   plan a route manifest: hold and certified value per hop,
                                                          or REJECT with a reason
    verify_certificate(certificate, route, snapshot, allow_status_unchecked)
                                                          recompute a certificate against the route the agent expects
    undo_status(payment_id)                               what the signed undo outcomes of a payment say

What an agent may rely on is fixed when the server starts, not by tool arguments: the trusted issuer keys
(``--issuer``) and the undo store (``--store``). The tools never read a path they are given (evidence is counts, the
route is the manifest itself), never write a file and never open a network connection. The ``mcp`` package is an
optional dependency imported inside ``serve``, so importing this module never fails; both the v1 ``FastMCP`` and the
v2 ``MCPServer`` interfaces are supported.
"""

from __future__ import annotations

import functools
from typing import Any, Dict, Mapping, Optional, Union

from ..core.keys import PublicKey
from . import tools as T

TOOL_NAMES = ("plan_reversibility", "verify_certificate", "undo_status")


class Toolbox:
    """The three tools with the server's fixed settings: trusted issuer keys and the undo store."""

    def __init__(self, issuers: Optional[Mapping[str, PublicKey]] = None, store: Optional[str] = None) -> None:
        self.issuers = dict(issuers or {})
        self.store = store

    def plan_reversibility(self, route: Union[Dict[str, Any], str], evidence: Optional[Dict[str, Any]] = None,
                           target: float = 0.99, amount: Optional[float] = None,
                           observer_latency_s: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        """Plan a payment route for reversibility. ``route`` is a route manifest (object, or its YAML or JSON
        text). ``evidence`` maps an action to its clean outcomes at finality, for example
        {"void": {"successes": 735, "n": 735}}. Returns mode PLAN or REJECT, the hold and certified value of every
        deviable hop, and for a REJECT the reason (control-limited or evidence-limited) and what is missing."""
        if evidence is not None and not isinstance(evidence, Mapping):
            raise ValueError("evidence must be a mapping of action to counts, not a path")
        return T.plan(route, amount, target, evidence, observer_latency_s=observer_latency_s)

    def verify_certificate(self, certificate: Union[Dict[str, Any], str], route: Union[Dict[str, Any], str],
                           snapshot: Optional[Dict[str, Any]] = None,
                           allow_status_unchecked: bool = False) -> Dict[str, Any]:
        """Verify a meridian-r/2 certificate against the route manifest you expect, with the issuer keys this
        server trusts. Returns ok, the reasons it failed, warnings, the certified route value and its expiry."""
        return T.verify(certificate, route, snapshot, issuers=self.issuers,
                        allow_status_unchecked=allow_status_unchecked)

    def undo_status(self, payment_id: str) -> Dict[str, Any]:
        """What the signed undo outcomes of a payment say: undone, not_undone, unresolved or no-verified-record,
        per hop, counting only outcomes whose signature verifies."""
        if self.store is None:
            raise ValueError("this server was started without an undo store (--store)")
        return T.undo_status(payment_id, self.store, self.issuers)


def build(issuers: Optional[Mapping[str, PublicKey]] = None, store: Optional[str] = None):
    """The MCP server object with the three tools registered (needs the ``mcp`` package)."""
    try:
        try:
            from mcp.server.mcpserver import MCPServer                    # mcp 2.x
            from mcp.server.mcpserver.exceptions import ToolError
        except ImportError:
            from mcp.server.fastmcp import FastMCP as MCPServer           # mcp 1.x
            from mcp.server.fastmcp.exceptions import ToolError
    except ImportError as e:
        raise ImportError("serve-mcp needs the optional mcp package: pip install 'meridian[mcp]'") from e
    box = Toolbox(issuers, store)
    server = MCPServer("meridian-r")

    def register(method):
        @functools.wraps(method)
        def tool(*args, **kwargs):
            try:
                return method(*args, **kwargs)
            except ValueError as e:      # bad input: tell the agent what to change instead of a generic failure
                raise ToolError(str(e)) from None
        server.tool(name=method.__name__)(tool)

    for method in (box.plan_reversibility, box.verify_certificate, box.undo_status):
        register(method)
    return server


def serve(issuers: Optional[Mapping[str, PublicKey]] = None, store: Optional[str] = None) -> None:
    """Run the server on stdio until the client disconnects."""
    build(issuers, store).run()
