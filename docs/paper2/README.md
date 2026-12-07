# Paper 2 artifact: After Authorization (ACM TOPS)

Code, data and scripts behind *After Authorization: Certified Reversibility for
Agentic Payments under Correlated Observers*. Paper 1 (*Authority to Receive*,
under review at IEEE TIFS) is archived separately at v1.0.2; Paper 2 cites release v2.0.0.

## Use the tool

`meridian-r` is the operator-facing command line of Paper 2 (plan, certify, verify, certify from your own logs,
evidence budget, MCP server). The operator quick start, with every command and what each REJECT reason means, is
[QUICKSTART.md](QUICKSTART.md). The route manifest it reads is specified in `docs/spec/route-manifest.md`, the
certificate in `docs/spec/reversibility-certificate-v2.md`.

| Command | What it does |
|---|---|
| `meridian-r atlas show [--rail R]` | what can be undone on a rail, how and until when (Reversibility Atlas, `config/atlas.yaml`) |
| `meridian-r plan ROUTE --amount A --target T [--evidence P]` | per deviable hop: action, hold, certified value, or REJECT (control-limited, evidence-limited) |
| `meridian-r certify ROUTE --evidence P --out FILE (--key PEM \| --ephemeral-test-key)` | plan, then a signed `meridian-r/2` certificate if the plan reaches the target |
| `meridian-r verify CERT --route ROUTE --issuer KEY [--snapshot FILE]` | check bindings and recompute the statistical bounds; reject tampered, wrong-route and expired certificates (evidence integrity and control availability are declared, not checked) |
| `meridian-r certify-from-logs --action A --log FILE [--anytime]` | certified bound from your own CSV log, final states only, data stays local |
| `meridian-r budget --target T --delta D --factors K` | clean outcomes to collect (Proposition E) |
| `meridian-r undo-status --payment-id ID --store FILE --issuer KEY` | what the signed undo outcomes of a payment say |
| `meridian-r serve-mcp [--issuer KEY] [--store FILE]` | MCP tools `plan_reversibility`, `verify_certificate`, `undo_status` (optional `mcp` package) |

Install with `pip install -e .` (add `".[mcp]"` for the MCP server). Exit status: 0 ok, 1 a REJECT, 2 a usage or
input error. The commands work offline. The logic is in `meridian/rws/tools.py`; `cli.py` and `mcp_server.py` are
thin wrappers.

Make targets: `make paper2-test` (all Paper 2 tests, including the new modules), `make paper2-atlas` (E-R12),
`make paper2-closed-loop` (the closed-loop runner), `make paper2-spec-vectors` (regenerate the certificate test
vectors, then check them).

## Documents

| File | What it is |
|---|---|
| [QUICKSTART.md](QUICKSTART.md) | install and use `meridian-r` |
| [OPERATIONS.md](OPERATIONS.md) | notes for deployers: certifying from logs, running the undo loop, keys, monitoring |
| [LIMITATIONS.md](LIMITATIONS.md) | what the evidence does not show, including the registered results that failed |
| [proofs.md](proofs.md) | statements and proofs (T1 to T6, Lemma F, Proposition E) |
| [t6_numbers.md](t6_numbers.md) | the anytime-valid parameters, their derivation and the H17 confirmation |
| `docs/spec/` | certificate v2 specification, route manifest, protocol bindings, test vectors |

## Reproduce every table and figure

No keys and no network connection are needed.

```bash
make setup               # once: Python environment (see the top-level README)
make paper2-reproduce    # tests, theory checks, then every runner
```

or, without Docker build caches, `docker compose run --rm paper2`.

`make paper2-reproduce` runs the test suite, `docs/paper2/theory_checks.py`
(numerical checks of T1, T2, T2', T4 and T5 on constructed inputs) and
`python -m experiments.paper2.run`, which writes:

| Path | Contents |
|---|---|
| `results/paper2/REPORT.md` | status of every runner and all tables |
| `results/paper2/tables/` | each table as Markdown and CSV |
| `results/paper2/figures/` | figures |
| `results/paper2/derived/` | JSON behind the tables, including `profiles_used.json` (provenance of every input field) |
| `results/paper2/MANIFEST.sha256.json` | SHA-256 of every input measurement and output, commit, versions, seed |

Outputs are deterministic for a fixed seed (`MERIDIAN_P2_SEED`, default
20261012), except the E-R7 timings, which depend on the machine.
`MERIDIAN_QUICK=1` runs smaller Monte Carlo samples for a smoke test.

## Experiments

| ID | Runner | Inputs |
|---|---|---|
| E-R1 post-authorization actions | `experiments/paper2/er1_actions.py` | `results/paper2/raw/stripe_<action>.csv` |
| E-R2 payout hold and the custodian row | `er2_route.py` | `raw/stripe_route.csv` |
| E-R3 observer correlation, joint silence | `er3_correlation.py` | `raw/base_observers.csv`, `raw/monitor.csv`, `raw/statuspage_estimate.json` |
| E-R4 guarantee by correlation model | `er4_models.py` | profiles; E-R3 when present |
| E-R5 T4 escrow window vs 600 s | `er5_escrow.py` | profiles |
| E-R6 adversary-class gap (T1) | `er6_adversary.py` | profiles; Base Sepolia data when present |
| E-R7 certificate cost | `er7_certificate.py` | none (synthetic evidence) |
| E6' residual loss | `e6_rails_v2.py` | profiles; E-R2, E-R3 when present |
| E-R8 closed-loop diversion and undo (Stripe test mode; arms meridian, no_hold, benign) | `er8_closed_loop.py` | `raw/stripe_closed_loop_<arm>.csv` (collected by `python -m experiments.measure.collect closed-loop`) |
| E-R9 card-rail observers on two hosts (a cloud VM and the laptop, 500 payments) | `er9_card_observers.py` | `raw/er9_*.csv` (collected with `python -m experiments.measure.collect observers`, which prints the per-host commands) |
| E-R10 escrow loop on Base Sepolia | `er10_escrow.py` | `raw/escrow_closed_loop.csv`; **not run** (test-ETH budget) |
| E-R11 anytime-valid certification | `er11_anytime.py` | the archived outcome streams in `results/paper2/raw` (replayed), plus simulation |
| E-R12 Reversibility Atlas | `er12_atlas.py` | `config/atlas.yaml` and the derived E-R1 to E-R3 results |
| E-R13 integration cost: certificate size and latency inside AP2, x402 and ACP objects, tool round trip | `er13_integration.py` | none (synthetic evidence); the MCP stdio part runs only when `mcp` is installed and is otherwise recorded as `mcp: not available` |

Profiles start from the modelling assumptions in `config/rails.yaml`; each field
is replaced by its measurement when the measurement is archived, and
`profiles_used.json` records which. A runner whose measurements are missing is
reported as skipped with the reason, never silently filled in.

## Measurements (re-collecting them is optional)

The archived measurements in `results/paper2/raw` are what the paper reports.
Re-collecting them needs test credentials only; nothing uses live money:

| Harness | Needs |
|---|---|
| `experiments/measure/stripe_actions.py`, `stripe_route.py` | `STRIPE_SECRET_KEY=sk_test_...` with Connect enabled in test mode (live keys are refused) |
| `experiments/measure/base_observers.py` | `MERIDIAN_X402_KEY_FILE` (Base Sepolia test key with test ETH and test USDC), `MERIDIAN_BASE_RPCS` (Base Sepolia endpoints; any other chain is refused) |
| `experiments/measure/monitor.py` | public endpoints only; at most one probe per endpoint per 30 s |
| `experiments/measure/statuspage.py` | public status-page API only |

The protocol and hypotheses (H10-H13) are fixed in
`preregistration/paper2.yaml` and locked by `preregistration/LOCK_P2`
(`make lock-p2`); the harnesses refuse to write reported data before the lock.
Amendment 1 (`preregistration/paper2_amendment1.yaml`, locked by `LOCK_P2_A1`)
moves the two long-running parts, Base Sepolia observers and the monitor, to a
small cloud VM; nothing else changed. `scripts/paper2_vm` is how that VM was
set up, and `python -m experiments.measure.collect` runs every part from the
registration.
`--pilot` runs go to `results/paper2/pilot`, which is not part of the release.

## Theory

Statements and proofs: `docs/paper2/proofs.md`. Implementation:
`meridian/rws/bounds.py` (T1, T2, T2'), `routeplan.py` (T3), `escrow.py` (T4),
`certify.py` (T5), `joint.py` (correlated-delay models), `certificate.py`
(signed reversibility certificate bound to Paper 1's route commitment),
`scheduler2.py` (route-aware scheduler), `manifest.py` (route manifest), `tools.py`, `cli.py` and `mcp_server.py` (the
operator tool). `meridian/rws/scheduler.py` is
unchanged from v1.0.2 so earlier results stay reproducible.
