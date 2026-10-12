"""Numerical checks of the Paper 2 statements on constructed inputs.

    python3 docs/paper2/theory_checks.py

These check the statements of T1, T2, T2', T4 and T5 of Paper 2;
they are not results about real rails. Exit status is non-zero if a check
fails.
"""

from __future__ import annotations

import os
import sys
from math import comb

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from meridian.rws import bounds as B  # noqa: E402
from meridian.rws import certify as C  # noqa: E402
from meridian.rws import escrow as E  # noqa: E402

FAILED = []


def check(name: str, ok: bool) -> None:
    if not ok:
        FAILED.append(name)
        print(f"  FAIL {name}")


def t1(n_laws: int = 3000, seed: int = 20261010) -> None:
    print("T1 sandwich")
    rng = np.random.default_rng(seed)
    held = 0
    for _ in range(n_laws):
        N = int(rng.integers(2, 6))
        f = int(rng.integers(0, N))
        law = B.random_discrete_law(rng, N)
        L = B.p_adaptive(law, f)
        P, _ = B.p_oblivious(law, N, f)
        held += (L <= P + 1e-12) and (P <= B.sandwich_upper(L, N, f) + 1e-12)
    print(f"  inequalities held on {held}/{n_laws} random discrete joint laws (N = 2-5)")
    check("T1 inequalities", held == n_laws)
    for N, f in [(2, 1), (4, 1), (5, 2), (8, 2)]:
        law = B.tight_oblivious_law(N, f, 0.0)
        P, _ = B.p_oblivious(law, N, f)
        want = 1 - 1 / comb(N, f)
        print(f"  tight ({N},{f}): P_obl = {P:.4f}, 1 - 1/C(N,f) = {want:.4f}")
        check(f"T1 tight {N},{f}", abs(P - want) < 1e-12 and B.p_adaptive(law, f) == 0.0)
    for L in (0.3, 0.9):
        law = B.tight_oblivious_law(5, 2, L)
        P, _ = B.p_oblivious(law, 5, 2)
        check(f"T1 tight mixture L={L}", abs(B.p_adaptive(law, 2) - L) < 1e-12
              and abs(P - B.sandwich_upper(L, 5, 2)) < 1e-12)


def t2() -> None:
    print("T2 correlation-robust quorum (exchangeable q, rho)")
    print(f"  {'N':>2} {'q':>5} {'rho':>4} {'f':>2} {'indep':>8} {'exactLP':>8} {'momentLP':>8} {'D-S':>8}")
    for N, q, rho, f in [(3, .95, 0, 0), (3, .95, 0, 1), (3, .95, .3, 0), (3, .95, .3, 1),
                         (5, .9, 0, 0), (5, .9, 0, 1), (5, .9, .3, 0), (5, .9, .3, 1),
                         (5, .9, .6, 0), (5, .9, .6, 1)]:
        p, P = B.exchangeable_data(N, q, rho)
        ind = B.poisson_binomial_tail(p, f + 1)
        ex = B.robust_quorum(N, f, B.pairwise_data(p, P)).value
        S1, S2 = B.binomial_moments(p, P)
        bm = B.moment_lp(N, f, S1, S2)
        ds = B.dawson_sankoff(S1, S2) if f == 0 else None
        ds_s = f"{ds:8.5f}" if ds is not None else f"{'-':>8}"
        print(f"  {N:>2} {q:>5} {rho:>4} {f:>2} {ind:8.5f} {ex:8.5f} {bm:8.5f} {ds_s}")
        check(f"T2 exchangeable LP = moment LP ({N},{q},{rho},{f})", abs(ex - bm) < 1e-7)
        if ds is not None:
            check(f"T2 Dawson-Sankoff ({N},{q},{rho})", abs(ds - ex) < 1e-7)
        check(f"T2 robust <= independent ({N},{q},{rho},{f})", ex <= ind + 1e-9)
    rng = np.random.default_rng(4)
    worst = 0.0
    for _ in range(200):
        w = rng.dirichlet(np.ones(16) * 0.5)
        atoms = B._atom_matrix(4)
        p = [float(w @ atoms[:, i]) for i in range(4)]
        P = np.array([[float(w @ (atoms[:, i] & atoms[:, j])) for j in range(4)] for i in range(4)])
        ex = B.robust_quorum(4, 1, B.pairwise_data(p, P)).value
        S1, S2 = B.binomial_moments(p, P)
        worst = max(worst, ex - B.moment_lp(4, 1, S1, S2))
        check("T2 relaxation below exact LP", B.moment_lp(4, 1, S1, S2) <= ex + 1e-7)
    print(f"  heterogeneous N = 4, f = 1, 200 random laws: largest exact LP - moment LP gap {worst:.3f}")


def t2_domains() -> None:
    print("T2' failure domains (N = 4, gamma = 0.1, q = 1)")
    g = [0.1] * 4
    for r, want in [(2, 0.9963), (3, 0.9477), (4, 0.6561)]:
        v = B.domain_quorum([1, 1, 1, 1], g, 1.0, r)
        print(f"  spread over four domains, quorum {r}: {v:.4f}")
        check(f"T2' spread r={r}", abs(v - want) < 5e-5)
    v = B.domain_quorum([4, 0, 0, 0], g, 1.0, 4)
    print(f"  one domain, quorum 4: {v:.4f}")
    check("T2' one domain", abs(v - 0.9) < 1e-12)
    alloc, _ = B.best_allocation(4, g, 1.0, 4)
    check("T2' r = N concentrates", sorted(alloc) == [0, 0, 0, 4])
    alloc, _ = B.best_allocation(6, [0.1] * 3, 0.9, 1)
    check("T2' f = 0 balances", sorted(alloc) == [2, 2, 2])


def t4() -> None:
    print("T4 optimal escrow (N = 3, f = 1, mu = 1/3 per s, phi = 0.02 per hour)")
    N, f, mu, phi = 3, 1, 1 / 3, 0.02 / 3600
    c = E.exp_catch(N, f, mu)
    prev = -1.0
    for kappa in (1, 10, 100, 1000):
        w, _ = E.optimal_window(c, kappa, phi, w_max=3600)
        ll = E.log_law_window(N, f, mu, kappa, phi)
        print(f"  kappa = {kappa:>4}: numeric w* = {w:.2f} s, log law = {ll:.2f} s")
        check(f"T4 log law kappa={kappa}", round(w, 2) == round(ll, 2) or abs(w - ll) < 0.01)
        check(f"T4 monotone kappa={kappa}", w >= prev)
        prev = w
    check("T4 cap", abs(E.exp_catch(N, f, mu, 1.0, 0.05)(1e6) - 0.95) < 1e-9)


def t5() -> None:
    print("T5 certification")
    n1 = C.trials_needed(0.99, 0.05)
    n2 = C.trials_needed_product(0.99, 0.05, 2)
    lb = C.cp_lower(299, 299, 0.05)
    print(f"  zero failures: {n1} trials certify >= 0.99 at 95% (lower bound {lb:.5f}); "
          f"two factors at overall 95% need {n2} each")
    check("T5 299", n1 == 299 and lb >= 0.99)
    check("T5 735", n2 == 735)
    a, b = C.cp_lower(30, 30, 0.05), C.cp_lower(30, 30, 0.025)
    print(f"  30 zero-failure trials certify {a:.3f} (delta = 0.05) or {b:.3f} (delta = 0.025)")
    check("T5 30 voids", round(a, 3) == 0.905 and round(b, 3) == 0.884)


if __name__ == "__main__":
    t1()
    t2()
    t2_domains()
    t4()
    t5()
    print("These are checks of the statements on constructed inputs, not results about real rails.")
    if FAILED:
        print(f"{len(FAILED)} check(s) failed")
        sys.exit(1)
    print("all checks passed")
