# Reversibility Atlas 2026.12.0

| rail | void | refund | transfer_reversal | payout_hold | payout_cancel | escrow_release | escrow_refund | chargeback | recall_request |
|---|---|---|---|---|---|---|---|---|---|
| card | yes, window 7 d, p50 0.409 s, 735/735 [M] | yes, p50 1.06 s, 300/300 [M] | cond., p50 0.929 s, 735/735 [M] | yes, p50 0.865 s, 50/50 [M] | cond., 0/10 [M] | - | - | cond., window 120 d [D] | - |
| psp_token | yes, window 7 d, p50 0.409 s, 735/735 [M] | yes, p50 1.06 s, 300/300 [M] | cond., p50 0.929 s, 735/735 [M] | yes, p50 0.865 s, 50/50 [M] | cond., 0/10 [M] | - | - | cond., window 120 d [D] | - |
| wallet | yes, p50 1.5 s [A] | ? [?] | - | - | - | - | - | ? [?] | - |
| bnpl | yes, p50 5 s [A] | ? [?] | - | - | - | - | - | cond., window 180 d [D] | - |
| a2a_instant | - | - | - | - | - | yes, window 10 min, p50 2 s [A] | cond., window 10 min, p50 2 s [A] | - | cond. [D] |
| ach | - | - | - | - | - | - | - | cond., window 60 d [D] | cond. [D] |
| stablecoin | no, window 0 s [A] | ? [?] | - | - | - | yes, window 10 min, p50 4 s [A] | cond., window 10 min, p50 4 s [A] | - | no [D] |
| x402 | cond. [D] | no [D] | - | - | - | ? [?] | ? [?] | - | - |

Cell: unilateral (yes, no, cond.), window, p50 latency, successes/n, provenance. [M] measured, [D] documented, [A] assumed, [?] unknown, - not applicable. 10 measured, 9 documented, 7 assumed, 6 unknown. Test-mode trials certify the sandbox, not production rails.
