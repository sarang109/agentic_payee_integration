# Paper 2: proofs of T1–T5 and T2′

Status: written for external proof review; not yet reviewed. Code that
implements or checks each statement is named at the end of each section.

## Notation

N relevant observers with delays d_1, …, d_N ∈ [0, ∞] (∞ = never reports);
suppression budget f with N ≥ f + 1; slack t = W − d_d − d_v; response
success event S. A_i = {d_i ≤ t} is the on-time event of observer i and
d_(k) the k-th smallest delay. For a set F of f observers,
H_F = min_{i∉F} d_i and E_F = {H_F ≤ t} ∩ S (the response lands in time when
the reports of F are suppressed). L_f = Pr[{d_(f+1) ≤ t} ∩ S].
Q_f = {Σ_i 1{A_i} ≥ f + 1}; note {d_(f+1) ≤ t} = Q_f.

---

## T1 (sandwich)

**Theorem.** Let P_ad be the worst-case undo probability against an adversary
that chooses F after seeing (d, t, S), and P_obl the worst case against an
adversary that fixes F, possibly at random independently of (d, t, S), before
they are realized. Then

  P_ad = L_f ≤ P_obl ≤ 1 − (1 − L_f)/C(N, f),

both inequalities are attained for every value of L_f ∈ [0, 1], and if
d_1, …, d_N are mutually independent, independent of (t, S), and totally
ordered by first-order stochastic dominance, the worst oblivious F is the set
F* of the f stochastically fastest observers and
P_obl = E[1_S (1 − Π_{i∉F*}(1 − F_i(t)))].

**Lemma 1.1.** For every F with |F| = f, H_F ≤ d_(f+1), with equality when F
is the set of the f smallest delays (ties broken arbitrarily).

*Proof.* The complement of F has N − f elements and F excludes only f, so
among the f + 1 smallest delays at least one lies outside F; hence
H_F ≤ d_(f+1). Removing the f smallest leaves d_(f+1) as the minimum. ∎

*Proof of T1.*

(Equality.) By Lemma 1.1, 1{E_F} ≥ 1{Q_f ∩ S} for every F, with equality for
the f fastest. The realization-aware adversary picks that set on every
realization, so its undo event is ∩_F E_F = Q_f ∩ S and P_ad = L_f.

(Oblivious adversary uses pure sets.) If F is drawn from a law π independent
of (d, t, S), the undo probability is Σ_F π(F) Pr[E_F] ≥ min_F Pr[E_F]. So
P_obl = min_F Pr[E_F].

(Left inequality.) Pr[E_F] ≥ Pr[∩_G E_G] = L_f for every F.

(Right inequality.) 1 − L_f = Pr[∪_F E_F^c] ≤ Σ_F Pr[E_F^c]
≤ C(N, f) · max_F Pr[E_F^c] = C(N, f)(1 − P_obl). Rearranging gives the bound.

(Attainment.) Fix t = 0 and S certain. Let λ ∈ [0, 1]. With probability λ all
delays are 0; with probability 1 − λ a uniformly random f-subset U has delay 0
and the others delay ∞. Then Q_f holds exactly on the first branch, so
L_f = λ. For a fixed F, E_F fails only on the second branch with U = F, so
Pr[E_F] = 1 − (1 − λ)/C(N, f) for every F, which is the upper bound. The
lower bound is attained by any law in which the f fastest observers are the
same fixed set on every realization (for example deterministic delays): then
the oblivious adversary can suppress that set and P_obl = L_f.

(Ordering.) Under the independence hypotheses,
Pr[E_F] = E[1_S · (1 − Π_{i∉F}(1 − F_i(t)))]. For each value of t the
integrand is smallest when the product is largest, i.e. when the kept
observers are those with the smallest F_i(t), equivalently F holds the f
largest F_i(t). Stochastic ordering, F_1(x) ≥ F_2(x) ≥ … ≥ F_N(x) for all x,
makes F* = {1, …, f} a minimizer for every t simultaneously, hence of the
expectation. ∎

**Remark (gap).** P_obl − P_ad ≤ (1 − L_f)(1 − 1/C(N, f)), with equality in
the attainment construction.

Code: `meridian/rws/bounds.py` (`p_adaptive`, `p_oblivious`,
`p_oblivious_independent`, `tight_oblivious_law`); `tests/test_bounds.py`.

---

## T2 (correlation-robust quorum)

Let X = (1{A_1}, …, 1{A_N}) ∈ {0,1}^N. Data: p_i = Pr[A_i] and
p_ij = Pr[A_i ∩ A_j].

**(i) Sharp bound.** Any joint law of (d, t) induces a law x on the 2^N atoms
of {0,1}^N with x ≥ 0, Σ_a x_a = 1, Σ_{a: a_i = 1} x_a = p_i and
Σ_{a: a_i = a_j = 1} x_a = p_ij, and Pr[Q_f] = Σ_{a: |a| ≥ f+1} x_a. The set of
such x is a polytope (nonempty when the data are consistent), so the linear
minimum R_f is attained. It is sharp: an optimal x is realized by delays,
taking t = 0 and d_i = 0 when a_i = 1 and d_i = ∞ otherwise. Hence R_f is the
least value of Pr[Q_f] over all laws consistent with the data.

**(ii) Guarantee.** The realization-aware undo probability is
Pr[Q_f ∩ S] (T1). If S is independent of X it equals Pr[Q_f] · s_v ≥
R_f · s_v. Otherwise add S as event N + 1 with its own marginal and the
measured intersections, and minimize Pr[Q_f ∩ S] by the same LP over 2^{N+1}
atoms.

**(iii) Binomial-moment relaxation.** For a feasible x let
v_k = Σ_{|a| = k} x_a. Then Σ_k v_k = 1, Σ_k k v_k = Σ_i p_i = S1 and
Σ_k C(k, 2) v_k = Σ_{i<j} p_ij = S2, because each atom with |a| = k
contributes k to Σ_i 1{a_i = 1} and C(k, 2) to Σ_{i<j} 1{a_i = a_j = 1}. The
objective Σ_{k ≥ f+1} v_k is unchanged. So every feasible x gives a feasible v
of equal value and R_f^BM ≤ R_f.

*Exchangeable data* (p_i = q, p_ij = r for all i, j): given v feasible for
the moment LP, put x_a = v_{|a|}/C(N, |a|). Then
Pr[A_i] = Σ_k v_k · k/N = S1/N = q and
Pr[A_i ∩ A_j] = Σ_k v_k · k(k − 1)/(N(N − 1)) = 2 S2/(N(N − 1)) = r, so x is
feasible for the exact LP with the same objective; hence R_f ≤ R_f^BM and the
two are equal.

For f = 0 the moment LP is the classical problem of the sharpest lower bound
on Pr[∪ A_i] given S1 and S2, whose value is the Dawson–Sankoff bound
2 S1/(k + 1) − 2 S2/(k(k + 1)) with k = 1 + ⌊2 S2/S1⌋ (Dawson and Sankoff
1967; Kwerel 1975; Boros and Prékopa 1989 for general f).

**(iv) Pairwise independence is not enough (instance).** N = 5, p_i = 0.9,
p_ij = 0.81. Then S1 = 4.5, S2 = 8.1, k = 4 and the bound for f = 0 is
1.8 − 0.81 = 0.99, against 1 − 0.1^5 = 0.99999 under independence. An
extremal law: with probability 0.01 all observers are silent, with
probability 0.45 a uniformly random set of four is on time, and with
probability 0.54 all five are on time. Its marginals are
0.45 · 4/5 + 0.54 = 0.9 and its pairwise probabilities
0.45 · 6/10 + 0.54 = 0.81, so every pair is uncorrelated, yet
Pr[all silent] = 0.01. For f = 1 the LP gives 0.98333 against 0.99954.

**(v) Data hierarchy.** Adding the equality constraints for k-wise
intersections shrinks the feasible polytope, so the minimum cannot decrease.
With all intersections up to order N the atom probabilities are determined by
inclusion–exclusion (Möbius inversion on the subset lattice), the polytope is
one point and the LP value is exact. For f = 0, Q_0 is the complement of
{all silent}, so the exact value is 1 − Pr[all silent]: adding the
joint-silence probability as a constraint makes the f = 0 LP exact. A common
cause that silences every observer with probability γ (Proposition 4.4)
gives Pr[all silent] ≥ γ. ∎

Code: `meridian/rws/bounds.py` (`robust_quorum`, `moment_lp`,
`dawson_sankoff`, `robust_undo_lp`, `robust_quorum_box`);
`tests/test_bounds.py`; `docs/paper2/theory_checks.py`.

---

## T2′ (failure-domain allocation)

Observers sit in K independent domains; domain k is down with probability
γ_k (all its observers silent) and, when up, its n_k observers are
conditionally independent and on time with probability q.

**(a) f = 0, identical domains (γ_k = γ), 0 < q < 1.** The value is
V(n) = 1 − Π_k g(n_k) with g(n) = γ + (1 − γ)(1 − q)^n. Write
(1 − q)^n = e^{−an}, a > 0, and h(n) = log g(n). Then
h′(n) = −a(1 − γ)e^{−an}/g(n) and h″(n) = a² γ (1 − γ) e^{−an}/g(n)² ≥ 0,
so h is convex. Maximizing V means minimizing Σ_k h(n_k) over integer
vectors with Σ n_k = N. The balanced vector (entries differing by at most 1)
is majorized by every such vector, and Σ_k h(n_k) is Schur-convex for convex
h (Karamata), so the balanced allocation is optimal. If q = 1 the value is
1 − γ^{m} with m the number of nonempty domains, maximized by
m = min(N, K), which the balanced allocation achieves.

**(b) Quorum r = N.** All N observers must be on time, which needs every used
domain up: the value is q^N Π_{k used}(1 − γ_k), maximized by putting all
observers in the single most reliable domain.

**(c) No universal rule; exact computation.** With N = 4, γ = 0.1, q = 1,
spreading over four domains gives 0.9963 at quorum 2 and 0.6561 at quorum 4,
while one domain gives 0.9 at both: spreading is better at quorum 2 and worse
at quorum 4. For any allocation, the number of on-time observers is the sum
of independent per-domain counts, each a mixture of a point mass at 0
(weight γ_k) and a Poisson-binomial law; its distribution is the convolution
over domains, computed exactly in O(K N²). Exhaustive search over the
C(N + K − 1, K − 1) allocations is practical for N ≤ 12. ∎

Code: `meridian/rws/bounds.py` (`domain_count_pmf`, `domain_quorum`,
`best_allocation`); `meridian/rws/joint.py` (`DomainMixture.quorum_exact`).

---

## T3 (route-level value of response)

**Setting.** Hops j ∈ D (deviable) and C (controlled). For hop j, R_j is the
first unsuppressed relevant report for hop j, d_{d,j} the decision delay,
d_{v,j} the action latency, W_j the window and S_j the success event. An
evidence-triggered policy π acts on hop j at a time τ_j^π ≥ R_j + d_{d,j};
the first-report policy π* acts at τ_j^* = R_j + d_{d,j}.

Assumptions: (A1) all hop variables are defined whether or not the hop
deviates; (A2) d_{v,j}, S_j, W_j do not depend on τ_j; (A3) a hop-j deviation
is undone only by an action on hop j. Under (A2)–(A3) a hop-j deviation is
undone iff j ∈ C and U_j(τ_j) = {τ_j + d_{v,j} ≤ W_j} ∩ S_j occurs.

L_j is the T1 value of hop j (= Pr of U_j(τ_j^*) under the worst within-hop
suppression) when j ∈ C and |N_j| ≥ f_j + 1, and 0 otherwise.

**(a) Pointwise optimality.** U_j(τ) is nonincreasing in τ (a later action
lands no earlier), and τ_j^π ≥ τ_j^* on every realization and for every
suppression pattern. Hence 1{U_j(τ_j^π)} ≤ 1{U_j(τ_j^*)} pointwise.

**(b) Hop fixed in advance, adaptive suppression within the hop.** Fix π*.
If the adversary deviates on hop j and suppresses adaptively, the undo
probability is L_j: for j ∈ C with enough observers this is T1's equality;
for j ∉ C it is 0 by (A3); if |N_j| ≤ f_j, every report is suppressed, no
evidence-triggered action is ever taken, and it is 0. A randomized choice of j
independent of the delays gives Σ_j π_j L_j ≥ min_{j∈D} L_j, and the
adversary attains the minimum by choosing argmin_j L_j. For any other
evidence-triggered π, the adversary that is worst for π* is at least as bad
for π by (a), so the worst case of π is at most min_j L_j. Thus the optimal
worst-case undo probability is min_{j∈D} L_j, attained by π*.

**(c) Hop chosen after the delays are seen.** Let G_j be the event that π*
undoes a hop-j deviation under the worst within-hop suppression on that
realization; Pr[G_j] = L_j. An adversary who observes every variable picks a
hop on which G_j fails if there is one, so π* undoes the deviation exactly on
∩_{j∈D} G_j. By the union bound
Pr[∩ G_j] ≥ 1 − Σ_j (1 − L_j), and Pr[∩ G_j] ≤ min_j Pr[G_j]. By (a),
G_j^π ⊆ G_j for any evidence-triggered π, so π* is again optimal and the
value lies in [max{0, 1 − Σ_{j∈D}(1 − L_j)}, min_{j∈D} L_j].

Attainment. If the failure events are nested (G_{j1}^c ⊆ G_{j2}^c ⊆ …),
∩ G_j is the event of the weakest hop and the upper end is attained. If
Σ_j (1 − L_j) ≤ 1, take U uniform on [0, 1] and disjoint intervals I_j of
length 1 − L_j; let the observers of hop j be late beyond W_j exactly when
U ∈ I_j, with s_j = 1. Then the G_j^c are disjoint and
Pr[∩ G_j] = 1 − Σ_j (1 − L_j), the lower end.

**(d) D ⊄ C.** The adversary deviates on some j ∈ D \ C; by (A3) no action
undoes it, for every policy, evidence-triggered or not. ∎

Code: `meridian/rws/routeplan.py`; `tests/test_routeplan.py`.

---

## T4 (optimal escrow hold)

J(w; κ) = κ(1 − c(w)) + φw + F0 with c nondecreasing, right-continuous, with
values in [0, 1].

**(a) Existence and monotonicity.** g = 1 − c is nonincreasing and
right-continuous, hence lower semicontinuous: from the left g(x) ≥ g(w), from
the right g(x) → g(w). So J(·; κ) is lower semicontinuous. If φ > 0,
J(w; κ) ≥ φw while J(0; κ) ≤ κ + F0, so minimizers lie in the compact interval
[0, (κ + F0)/φ]; on a compact interval this holds directly. A lower
semicontinuous function attains its minimum on a compact set, and the
minimizer set is compact and nonempty, so least and greatest minimizers exist.
For w′ > w and κ′ > κ,

  [J(w′; κ′) − J(w; κ′)] − [J(w′; κ) − J(w; κ)] = −(κ′ − κ)(c(w′) − c(w)) ≤ 0,

so J has decreasing differences in (w, κ), equivalently −J has increasing
differences. By Topkis's monotonicity theorem the set of maximizers of −J,
which is the minimizer set of J, is nondecreasing in κ in the strong set order,
and so are its least and greatest elements.

**(b) Common-cause ceiling.** On Γ no report arrives before any deadline, so
no catch occurs on Γ: c(w) = Pr[catch] ≤ Pr[Γ^c ∩ S_e] = (1 − γ)s_e for every
w, using independence of Γ and S_e. A target 1 − ε above (1 − γ)s_e is
therefore infeasible for every hold.

**(c) Exponential observers.** With G(w) = 1 − e^{−μw}, the number of on-time
observers is Binomial(N, G), so the timing failure probability is
T(w) = Σ_{j≤f} C(N, j) G^j e^{−(N−j)μw} and 1 − c(w) = (1 − s_e) + s_e T(w).
Differentiating the binomial distribution function,
T′(w) = −N C(N − 1, f) G^f (1 − G)^{N−f−1} · μ(1 − G)
= −(N − f) C(N, f) μ G^f e^{−(N−f)μw}. Write K = κ s_e (N − f) C(N, f) μ and
m(w) = G(w)^f e^{−(N−f)μw}; then J′(w) = φ − K m(w).

- f = 0: m is strictly decreasing, so J′ is increasing and the unique
  minimizer is w* = max{0, ln(K/φ)/(Nμ)}, exactly.
- f ≥ 1: log m(w) = f log(1 − e^{−μw}) − (N − f)μw is strictly concave, so m
  is unimodal with m(0) = 0 and m(∞) = 0. If K max m > φ, J′ has exactly two
  zeros w_1 < w_2 (a local maximum and a local minimum of J), and the global
  minimizer is 0 or w_2. Since J(0) = κ + F0 while
  J(w_2) = κ(1 − s_e) + κ s_e T(w_2) + φ w_2 + F0 with w_2 = O(log(κ/φ)),
  w* = w_2 once κ/φ is large. At w_2,

    w_2 = [ln(K/φ) + f ln(1 − e^{−μ w_2})] / ((N − f)μ),

  and the second term tends to 0 as w_2 → ∞. Hence
  w*(κ) = ln(κ s_e C(N, f)(N − f)μ/φ)/((N − f)μ) + o(1) as κ/φ → ∞. ∎

Code: `meridian/rws/escrow.py`; `tests/test_escrow.py`;
`docs/paper2/theory_checks.py`.

---

## T5 (certification)

**Clopper–Pearson.** For X ~ Binomial(n, p) and CP_low(x, n; δ) the
δ-quantile of Beta(x, n − x + 1) (0 for x = 0),
Pr_p[CP_low(X, n; δ) ≤ p] ≥ 1 − δ for every p.

**Theorem.** Let n i.i.d. joint timing trials (each including a draw of the
slack t) give k_T timing failures (Q_f fails) and m i.i.d. response trials
give k_S failures, and let timing be independent of response success. Then
L_cert = CP_low(n − k_T, n; δ1) · CP_low(m − k_S, m; δ2) ≤ L_f with
probability at least 1 − δ1 − δ2.

*Proof.* Under independence L_f = Pr[Q_f] · Pr[S] = p_T p_S. Let
B1 = {CP_low(n − k_T, n; δ1) ≤ p_T} and B2 = {CP_low(m − k_S, m; δ2) ≤ p_S}.
Pr[B1^c ∪ B2^c] ≤ δ1 + δ2 by the union bound, which needs no independence
between the two samples. On B1 ∩ B2 the product of the two nonnegative lower
bounds is at most p_T p_S. ∎

End-to-end trials that record Q_f ∩ S directly need one factor:
CP_low(n − k, n; δ) ≤ L_f with probability at least 1 − δ, with no
independence assumption.

**Sample sizes.** With zero failures CP_low(n, n; δ) = δ^{1/n} (the Beta(n, 1)
distribution function is x^n). So certifying 1 − ε at confidence 1 − δ needs
δ^{1/n} ≥ 1 − ε, i.e. n ≥ ln δ / ln(1 − ε): 299 trials for 0.99 at δ = 0.05
(0.05^{1/299} = 0.99003). For two factors at overall δ = 0.05 with target
0.99, each factor must reach √0.99 at δ/2 = 0.025: n ≥ ln 0.025 / ln √0.99,
i.e. 735 trials per factor. Thirty zero-failure trials certify
0.05^{1/30} = 0.905, or 0.025^{1/30} = 0.884.

**Confidence-box LP.** With only marginal and pairwise counts from n trials,
take two-sided Clopper–Pearson intervals at level δ/M for each of the
M = N + C(N, 2) probabilities. By the union bound all M true values lie in
their intervals with probability at least 1 − δ; on that event the true law
of X is feasible for the LP with box constraints in place of equalities, so
the box-LP minimum is at most Pr[Q_f]. Box constraints are linear, so it
remains an LP. ∎

**Scope.** The certificate covers the law the trials were drawn from: trials
in a test environment certify that environment, not production rails.

Code: `meridian/rws/certify.py`; `meridian/rws/certificate.py`
(recomputation on verification); `tests/test_certify.py`,
`tests/test_certificate.py`.
