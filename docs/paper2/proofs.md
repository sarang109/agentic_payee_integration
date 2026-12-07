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

---

# Additions for revision 2: Lemma F, Proposition E, T6

Status: written for external proof review; not yet reviewed. The sections
below follow the original statements of these results and say explicitly where
a statement had to be corrected. No new
probability theory is claimed: Lemma F and Proposition E are elementary, and
T6 applies the classical mixture-martingale construction of confidence
sequences (Robbins 1970; Howard, Ramdas, McAuliffe and Sekhon 2021;
Waudby-Smith and Ramdas 2024) to undo outcomes, with a monotonicity lemma
needed for the code and for the dominance version.

---

## Lemma F (success at finality)

**Setting.** One deviable hop. The diverted funds stay within the
verifier's reach until a time W (the end of the rail's window, or the
release of a hold); after W they are beyond reach (paid out, settled). An
undo action a is issued at τ (under T3's first-report policy,
τ = R + d_d). It reports a provisional state at τ + d_a and reaches its final
state at τ + d_a + h_a, where h_a ≥ 0 is its *finality horizon*. Write
S_a^rep for "the provisional report is success" and S_a^fin for "the final
state is success". A fallback action b (for example a transfer reversal
after a failed refund) can be issued once a's failure is known, at the
latest at τ + d_a + h_a; it lands at that time plus d_b and S_b^fin is its
final success. Let T_a = {τ + d_a ≤ W} and T_ab = {τ + d_a + h_a + d_b ≤ W}.
As in T3 (A2), the latencies and success events do not depend on τ. The
undo event with fallback is

  U = T_a ∩ [S_a^fin ∪ (¬S_a^fin ∩ T_ab ∩ S_b^fin)],

the worst case in which a's failure is learned only at its finality time
(learning it earlier can only help, by the monotonicity in (iv)).

**Lemma F.**

(i) *Counting.* The undo event uses S^fin. Counting provisional successes
estimates Pr[S_a^rep], and

  Pr[S_a^rep] − Pr[S_a^fin] = Pr[S_a^rep ∧ ¬S_a^fin] − Pr[¬S_a^rep ∧ S_a^fin].

When a non-success report is never later turned into success, the
over-statement is exactly Pr[S_a^rep ∧ ¬S_a^fin]. E-R1 measures it directly
for the asynchronous-failure test card: 50 of 50 refunds were first reported
`succeeded` and ended `failed`, so the reported rate is 1 and the final rate
0. A certificate built from S^rep counts is therefore not a valid bound on
Pr[S^fin]; certificates count final states only.

(ii) *Hold condition and fallback.* Pr[U] = Pr[T_a ∩ S_a^fin] +
Pr[T_a ∩ ¬S_a^fin ∩ T_ab ∩ S_b^fin]. If the planner uses bounds d̄_a, h̄_a,
d̄_b on the latencies and the hold satisfies

  τ + d̄_a + h̄_a + d̄_b ≤ W, equivalently W − R ≥ d_d + d̄_a + h̄_a + d̄_b,

so that the hold covers detection, decision, the first action, its finality
horizon and the fallback, then on G = {d_a ≤ d̄_a, h_a ≤ h̄_a, d_b ≤ d̄_b}
both timing events hold and

  Pr[U] ≥ p_a + (1 − p_a) q_b − Pr[G^c],  p_a = Pr[S_a^fin],
  q_b = Pr[S_b^fin | ¬S_a^fin].

With bounds that hold surely (Pr[G^c] = 0) this is an equality,
Pr[U] = p_a + (1 − p_a) q_b, and the fallback adds
Pr[¬S_a^fin] · Pr[S_b^fin | ¬S_a^fin], as originally stated. If the
bounds are measured quantiles, Pr[G^c] is at most the sum of the three
exceedance probabilities and must be subtracted.

(iii) *Release before finality.* Suppose the hold is released on a
provisional success, at a time ρ < τ + d_a + h_a. On S_a^rep ∩ ¬S_a^fin the
funds are then beyond reach when a's failure becomes final, so the fallback
cannot act and the deviation is not undone. The undo probability of this
release-on-report policy is Pr[T_a ∩ S_a^fin] + Pr[T_a ∩ ¬S_a^rep ∩
¬S_a^fin ∩ T_ab ∩ S_b^fin], smaller than Pr[U] by
Pr[T_a ∩ S_a^rep ∩ ¬S_a^fin ∩ T_ab ∩ S_b^fin] ≥ 0. It also records as
undone the event S_a^rep, which contains T_a ∩ S_a^rep ∩ ¬S_a^fin, an event
on which the deviation is lost.

(iv) *Monotonicity.* U is nonincreasing in τ: T_a and T_ab shrink as τ
grows and the other events do not depend on τ. So T3(a)'s pointwise
optimality of the first-report policy carries over to the pair (a, b).

*Proof.* (i) Pr[A] − Pr[B] = Pr[A ∧ ¬B] − Pr[¬A ∧ B] for any events A, B.
(ii) The two terms of U are disjoint (S_a^fin and its complement). Under the
hold condition, G ⊆ T_a ∩ T_ab, so U ⊇ G ∩ [S_a^fin ∪ (¬S_a^fin ∩ S_b^fin)]
and Pr[U] ≥ Pr[S_a^fin ∪ (¬S_a^fin ∩ S_b^fin)] − Pr[G^c]
= p_a + (1 − p_a) q_b − Pr[G^c]. When G is sure the inclusion is an
equality of events up to null sets. (iii) Under release-on-report, on
S_a^rep ∩ ¬S_a^fin no action can take effect after ρ, so that event is
removed from the fallback term; the recorded event S_a^rep contains
T_a ∩ S_a^rep ∩ ¬S_a^fin, which is not undone. (iv) As stated. ∎

**Certifying the pair.** with_fallback(p, q) = p + (1 − p) q is
nondecreasing in p (slope 1 − q ≥ 0) and in q (slope 1 − p ≥ 0). So Clopper–
Pearson lower bounds for p_a (level δ1) and for q_b (level δ2, from fallback
trials run after a failed first action) give a lower bound on Pr[U] with
confidence at least 1 − δ1 − δ2 (union bound, as in T5), under the hold
condition with sure bounds. Trials that run the pair end to end and record
U need one factor and no conditional sample (Proposition E).

Code: `meridian/rws/certify.py` (`with_fallback`); `tests/test_anytime.py`.

---

## Proposition E (evidence budget)

**Setting.** The route guarantee is a product Π_{i=1}^k p_i of k factors,
each certified by a zero-failure Clopper–Pearson bound at level δ/k
(Bonferroni). With n_i clean trials, factor i is certified at
L_i = (δ/k)^{1/n_i} (T5, sample sizes), and Π L_i ≤ Π p_i with probability
at least 1 − δ (union bound; the product form itself needs T5's
independence hypothesis). The overall target is Π L_i ≥ τ. Write
c = ln(1/τ)/ln(k/δ); then Π L_i ≥ τ ⇔ Σ_i 1/n_i ≤ c.

**Proposition E.**

(i) *Equal targets are optimal.* Over real n_i > 0, the total Σ n_i subject
to Σ 1/n_i ≤ c is minimised by n_i = k/c for every i, i.e. by equal
per-factor targets τ_i = τ^{1/k}, and the minimum is

  n_total = k² ln(k/δ)/ln(1/τ) = k² ln(δ/k)/ln τ.

(ii) *Integer rounding.* The equal split needs ⌈k/c⌉ trials per factor,
k⌈k/c⌉ in total. Every integer plan needs at least ⌈k²/c⌉, so the equal
split is within k − 1 trials of the integer optimum. For τ = 0.99,
δ = 0.05: k = 2 gives 735 per factor (1,470 in total) against an integer
optimum of 1,469 (for example 732 and 737); k = 3 gives 1,223 per factor
(3,669) against 3,667.

(iii) *Price of factoring.* End-to-end certification needs
⌈ln(1/δ)/ln(1/τ)⌉ trials (299 for 0.99 at 95%). The total for k factors is
larger by the factor k² ln(k/δ)/ln(1/δ) before rounding, and each single
factor needs k ln(k/δ)/ln(1/δ) times as many trials as the end-to-end test.
For 0.99 at 95%: 4.93 (total 1,470 against 299) for k = 2 and 12.3 (3,669)
for k = 3. Measure end to end whenever possible; end-to-end trials also need
no independence between factors.

(iv) *Pooling.* Outcome counts (s_j, n_j) of the same action from J
contexts may be pooled under the assumption (Exch) that all outcomes are
i.i.d. with one success probability p. Under (Exch),
CP_low(Σ s_j, Σ n_j; δ) ≤ p with probability at least 1 − δ. The
pre-specified check tests the null of equal success probabilities,
conditionally on the margins (two-sided Fisher exact test for J = 2; the
Freeman–Halton extension, with a Monte Carlo p-value from a fixed seed, for
J ≥ 3), and, when latencies are available, equality of the latency
distributions (two-sample Kolmogorov–Smirnov, Bonferroni over pairs). Decision
rule: report the pooled certificate if no test rejects at level α_h, and
otherwise the certificate of the context designated in advance; report both
side by side and record in the certificate which was used. Under (Exch),
the reported certificate exceeds p with probability at most δ + min(δ, α_h);
issuing both at δ/2 brings this to δ.

*Proof.* (i) Put x_i = 1/n_i. The problem is to minimise Σ 1/x_i over
x_i > 0 with Σ x_i ≤ c. The map x ↦ 1/x is convex and decreasing, so the
constraint binds at an optimum, and by Jensen Σ 1/x_i ≥ k/(Σ x_i / k)
= k²/c, with equality iff all x_i are equal. Equal x_i means equal n_i,
hence equal L_i = τ^{1/k}. (This is the original argument: Σ 1/x_i is
convex on Σ x_i = −ln τ after the change of variables x_i = −ln τ_i.)
(ii) The Cauchy–Schwarz inequality (Σ n_i)(Σ 1/n_i) ≥ k² holds for integers
too, so every feasible integer plan has Σ n_i ≥ k²/c, hence ≥ ⌈k²/c⌉. With
y = k/c, k⌈y⌉ < ky + k and both k⌈y⌉ and ⌈ky⌉ ≥ ky are integers, so
k⌈y⌉ − ⌈ky⌉ ≤ k − 1. The numbers were computed by exhaustive search over
near-equal integer plans. (iii) Divide (i) by ln(1/δ)/ln(1/τ).
(iv) Under (Exch) the pooled count is Binomial(Σ n_j, p) and T5 applies. Let
A = {pooled certificate > p}, B = {designated certificate > p} and
R = {some test rejects}. The reported certificate is wrong on
(R^c ∩ A) ∪ (R ∩ B) ⊆ A ∪ (R ∩ B), whose probability is at most
Pr[A] + min(Pr[R], Pr[B]) ≤ δ + min(α_h, δ), because the tests have level
α_h under (Exch) (Fisher's test is exact-conditional and conservative; a
Monte Carlo p-value (1 + #extreme)/(1 + draws) is valid; the KS test is
exact for continuous latencies and approximate with ties). ∎

**Remarks.** The test does not establish (Exch): failing to reject is not
evidence of equality when the samples are small, and without (Exch) the
pooled certificate bounds a mixture, not the target context. The Bonferroni
split δ/k is fixed in the statement; (i) optimises the targets given that
split.

Code: `meridian/rws/certify.py` (`budget`, `trials_needed_product`,
`pool`); `tests/test_anytime.py`, `tests/test_certify.py`.

---

## T6 (anytime-valid certification and revocation)

**Setting.** Outcomes X_1, X_2, … ∈ {0, 1} (1 = undone at finality) arrive
one at a time, F_n = σ(X_1, …, X_n), S_n = Σ_{i≤n} X_i. Fix in advance
δ ∈ (0, 1) and α > 0, and let π be the Beta(α, 1) law, with density
α q^{α−1} on (0, 1). For p₀ ∈ (0, 1) put

  M_n(p₀) = ∫ Π_{i≤n} (q/p₀)^{X_i} ((1−q)/(1−p₀))^{1−X_i} π(dq)
         = α B(S_n + α, n − S_n + 1) / (p₀^{S_n} (1 − p₀)^{n−S_n}),

the integral being ∫ q^{S}(1−q)^{n−S} α q^{α−1} dq = α B(S + α, n − S + 1).
M_0 ≡ 1. Let C_n = {p₀ ∈ (0, 1) : M_n(p₀) < 1/δ} and ℓ_n = inf C_n (with
ℓ_0 = 0). This is `cs_lower(S_n, n, δ, α)`.

**Lemma T6.0 (shape of C_n).** For each n, log M_n(p₀) is convex in p₀, its
minimum over (0, 1) is at most 0, and C_n is a nonempty interval
containing S_n/n. If 0 < S_n < n, ℓ_n is the unique root of
log M_n(p₀) = ln(1/δ) in (0, S_n/n). If S_n = 0, ℓ_n = 0. If S_n = n,
M_n(p₀) = (α/(n + α)) p₀^{−n} and ℓ_n = (δα/(n + α))^{1/n}.

*Proof.* log M_n(p₀) = const − S_n log p₀ − (n − S_n) log(1 − p₀), a sum of
convex functions, so every sublevel set, in particular C_n, is an interval.
Let p̂ = S_n/n and L(q) = q^{S}(1 − q)^{n−S}. Since L(q) ≤ L(p̂) for all q,
M_n(p̂) = ∫ L(q)/L(p̂) π(dq) ≤ 1 < 1/δ, so p̂ ∈ C_n (for S ∈ {0, n} read p̂
as a limit; the closed forms below cover those cases). For 0 < S < n,
log M_n → +∞ at both ends of (0, 1), it is convex, and it is below ln(1/δ)
at p̂, so it crosses ln(1/δ) exactly once on (0, p̂). For S = 0,
M_n(p₀) = αB(α, n + 1)(1 − p₀)^{−n} → αB(α, n + 1) ≤ 1 as p₀ → 0, so C_n
reaches down to 0. For S = n, B(n + α, 1) = 1/(n + α), M_n is decreasing in
p₀, and C_n = ((δα/(n + α))^{1/n}, 1). ∎

**Theorem T6.**

(a) *Coverage.* If Pr[X_{i} = 1 | F_{i−1}] = p almost surely for every i
(in particular if the X_i are i.i.d. Bernoulli(p)), then

  Pr[∃ n ≥ 1 : p < ℓ_n] ≤ Pr[∃ n ≥ 1 : p ∉ C_n] ≤ δ.

(b) *Dominance.* If δ < 1/e and Pr[X_i = 1 | X_1, …, X_{i−1}] ≤ p almost
surely for every i, then Pr[∃ n : p < ℓ_n] ≤ δ.

(c) *Issue at any time.* Let T be any random time (a stopping time or not,
possibly infinite) and let a certificate claim the value v_T ≤ ℓ_T. Under
(a) or (b), Pr[T < ∞ and p < v_T] ≤ δ. The same holds simultaneously for
every certificate ever issued by the rule "claim v only when v ≤ ℓ_n".

(d) *Revocation.* Under the rule "a certificate of value v stands at time n
only if ℓ_n ≥ v, and is revoked at the first n after issue with ℓ_n < v",
Pr[∃ n : a certificate stands at n and p < v] ≤ δ under (a) or (b).

*Proof.* (a) Let 0 < p < 1 (for p = 1, S_n = n and ℓ_n < 1 = p always; for
p = 0, S_n = 0 and ℓ_n = 0). For fixed q, the likelihood ratio
Λ_n(q) = Π_{i≤n} (q/p)^{X_i}((1−q)/(1−p))^{1−X_i} satisfies
E[Λ_{n+1}(q) | F_n] = Λ_n(q)(p · q/p + (1 − p)(1 − q)/(1 − p)) = Λ_n(q).
The integrand is nonnegative, so by the conditional Tonelli theorem
E[M_{n+1}(p) | F_n] = ∫ E[Λ_{n+1}(q) | F_n] π(dq) = M_n(p): (M_n(p)) is a
nonnegative martingale with M_0(p) = 1. Ville's inequality (Ville 1939): a
nonnegative supermartingale with initial value 1 satisfies
Pr[∃ n : M_n ≥ 1/δ] ≤ δ. Finally, p < ℓ_n = inf C_n implies p ∉ C_n, that
is M_n(p) ≥ 1/δ. This implication uses only the definition of the infimum.
Convexity (Lemma T6.0) is what makes ℓ_n computable as the single root that
`cs_lower` finds, and what makes C_n = (ℓ_n, u_n) an interval, so that the
certificate's one-sided reading "p ≥ ℓ_n" loses nothing on the left.

(b) Let ν_i = Pr[X_i = 1 | X_1, …, X_{i−1}] ≤ p. Take U_1, U_2, … i.i.d.
uniform on (0, 1) and define X′_i = 1{U_i ≤ ν_i(X′_1, …, X′_{i−1})} and
Y_i = 1{U_i ≤ p}. Then (X′_i) has the law of (X_i), (Y_i) is i.i.d.
Bernoulli(p), and X′_i ≤ Y_i for every i, so S_n(X′) ≤ S_n(Y) for every n.
By Lemma T6.1(c) ℓ_n is nondecreasing in the success count at fixed n, so
ℓ_n(X′) ≤ ℓ_n(Y) for every n, and Pr[∃ n : p < ℓ_n(X)] =
Pr[∃ n : p < ℓ_n(X′)] ≤ Pr[∃ n : p < ℓ_n(Y)] ≤ δ by (a). The event depends
only on the law of the sequence, which justifies replacing X by X′.

(c) {T < ∞, p < v_T} ⊆ {T < ∞, p < ℓ_T} ⊆ {∃ n : p < ℓ_n}. For the
simultaneous statement, every wrong certificate lies in the same event.

(d) A certificate stands at n only if ℓ_n ≥ v, so {stands at n, p < v} ⊆
{p < ℓ_n}, and the union over n is in {∃ n : p < ℓ_n}. ∎

**Correction to the original statement of T6.** The first statement gave the
guarantee for outcomes "independent with mean p, or more generally with
conditional means at least p". The second clause is wrong in that direction.
If every X_i = 1 (conditional means 1 ≥ p = 1/2), then
ℓ_n = (δα/(n + α))^{1/n} → 1, so p < ℓ_n for all large n with probability 1.
The mixture is not a supermartingale under conditional means above p: for
q > p the factor E[(q/p)^X ((1−q)/(1−p))^{1−X} | F] increases with the
conditional mean. The correct general statement is (b): conditional means at
most p. For a certificate this means that, with drifting undo probabilities,
ℓ_n is guaranteed to lie below the largest conditional mean, not below the
current one. That is the reason for revocation and for the weaker window
claim below. A confidence sequence for the running average of conditional
means needs a different construction (Waudby-Smith and Ramdas 2024 treat
time-varying means; to verify the exact statement before citing it for
this).

**Lemma T6.1 (monotonicity; needed by (b) and by the code).** Let
δ < 1/e and write ℓ(S, n) for ℓ_n at S_n = S. Then for 0 ≤ S ≤ n:
(a) ℓ(S + 1, n + 1) ≥ ℓ(S, n) (one more success);
(b) ℓ(S, n + 1) ≤ ℓ(S, n) (one more failure);
(c) ℓ(S + 1, n) ≥ ℓ(S, n) for S < n (a failure turned into a success).
Hence at a fixed number of failures ℓ is nondecreasing in n
(`cs_trials_needed` bisects on n), and at fixed n it is nondecreasing in S.

*Proof.* Under the prior π the posterior after (S, n) is
Beta(S + α, n − S + 1), with density π_n and mean m = (S + α)/(n + α + 1),
and Bayes' rule gives M_n(p₀) = π(p₀)/π_n(p₀).

*Key fact: for S ≥ 1, ℓ(S, n) < m.* For p₀ < ℓ := ℓ(S, n), p₀ ∉ C_n, so
π_n(p₀) ≤ δ π(p₀); integrating over (0, ℓ), the posterior mass of (0, ℓ) is
at most δ ℓ^α ≤ δ. Both Beta parameters are at least 1 (S + α > 1 and
n − S + 1 ≥ 1), so the posterior density is log-concave, and a log-concave
law on the line puts mass at least 1/e on each side of its mean (the
one-dimensional case of Grünbaum's inequality for log-concave measures;
Lovász and Vempala 2007, Lemma 5.12, to verify the lemma number). If ℓ ≥ m,
the posterior mass of (0, ℓ) would be at least 1/e > δ; so ℓ < m.
(Numerically, the posterior mass below the mean stays above 0.368 on the
grid used in the tests, consistent with 1/e.)

(a) If S = 0, ℓ(S, n) = 0. Otherwise, with B(a + 1, b)/B(a, b) = a/(a + b),
M_{n+1}^{(S+1)}(p₀) = M_n^{(S)}(p₀) · m/p₀. For p₀ < ℓ(S, n) < m the factor
exceeds 1 and M_n^{(S)}(p₀) ≥ 1/δ, so p₀ ∉ C_{n+1}^{(S+1)}; every p₀ below
ℓ(S, n) is excluded, so ℓ(S + 1, n + 1) ≥ ℓ(S, n).
(b) If S = 0 both sides are 0. Otherwise M_{n+1}^{(S)}(p₀) =
M_n^{(S)}(p₀) · (1 − m)/(1 − p₀). At p₀ = ℓ := ℓ(S, n) < m the factor is
below 1 and M_n^{(S)}(ℓ) = 1/δ (ℓ is a root, Lemma T6.0), so
M_{n+1}^{(S)}(ℓ) < 1/δ, ℓ ∈ C_{n+1}^{(S)}, and ℓ(S, n + 1) ≤ ℓ.
(c) If S = 0 trivially. Otherwise, with B(a + 1, b − 1)/B(a, b) = a/(b − 1),
M_n^{(S+1)}(p₀) = M_n^{(S)}(p₀) · ((S + α)/(n − S)) · (1 − p₀)/p₀, and the
factor exceeds 1 iff p₀ < (S + α)/(n + α), which is larger than m. For
p₀ < ℓ(S, n) the factor exceeds 1 and the argument of (a) applies. ∎

The condition δ < 1/e is used only in the key fact; certification levels
in this paper have δ ≤ 0.05. Theorem T6(a) does not need it.

**One-sided use of a two-sided set.** C_n is two-sided: (a) bounds the
probability that p ever leaves C_n on either side. The certificate uses only
the lower end, and Pr[∃ n : p < ℓ_n] ≤ δ is inherited from the two-sided
bound, so the one-sided miscoverage is at most δ and usually smaller (the
simulations in E-R11 show 0 to 0.026 for nominal 0.05). A mixture
placing its mass only on q > p₀ would give a tighter lower end at the same
δ; it is not used here. The comparison with Clopper–Pearson is at equal δ,
and both are used one-sidedly. The Beta(α, 1) prior with large α puts its
mass near 1, where undo probabilities of interest lie, which is why large α
lowers the zero-failure price below.

**Revocation, precisely.** (d) is a safety statement: a standing
certificate is always backed by the current bound. It does not bound false
revocations, revocations while p ≥ v. These are not coverage errors, and T6
says nothing about their rate: with v = 0.99, α = 100 and p = 0.999, a
certificate issued at the earliest moment (472 clean outcomes) is revoked by
any failure among the next 245 outcomes (717 outcomes are needed to certify
0.99 with one failure), which happens with probability about
1 − 0.999^245 ≈ 0.22. E-R11 measures 0.20. Two remedies:
- *Issue margin* (used in E-R11): issue only when the bound would still
  reach v with m of the counted successes turned into failures. Issuing
  later changes nothing in (c) or (d). The false-revocation rate is
  measured, not guaranteed (E-R11: 0.024 at m = 1 for the full-history
  monitor).
- *Upper-end rule*: revoke when the upper end u_n of C_n falls below v.
  Under (a), a false revocation needs p ≥ v > u_n, so p ∉ C_n, and by (a)
  the probability of any over-statement or any false revocation, jointly,
  is at most δ. Under stationarity a certificate validly issued at time T
  stays correct (p does not move), so this rule loses nothing in (c). It
  reacts to a drop in p only once the upper end falls below v, which is
  slower than the lower-end rule.

The original H17 asks for a false-revocation rate ≤ δ under the
lower-end rule. That rate is an empirical property of the rule (with a
margin), not a consequence of T6.

**Windowed bound (weaker claim).** A drop in p is invisible to ℓ_n for a
long time, because ℓ_n averages over all history; E-R11 uses
ℓ_t^{(w)} = ℓ(S_t − S_{t−w}, w), the same sequence restarted on the last w
outcomes. If the outcomes t − w + 1, …, t have conditional means p_t given
the past, then Pr[p_t < ℓ_t^{(w)}] ≤ δ at each fixed t ((a) at n = w), and
on non-overlapping blocks of length w a restarted sequence is time-uniform
within its block. Over all t the guarantee is not uniform: the overlapping
windows are many dependent tests, and a union bound over starting points
grows with the length of the stream. Under drift, (a) applies to a window
only once it lies entirely after the change. The detection delay is not
derived from T6; it is measured (E-R11) and registered as a number.

**Price of anytime validity.** Zero-failure trials needed for 0.99 at
δ = 0.05 (the least n with (δα/(n + α))^{1/n} ≥ 0.99), and with failures,
from `cs_trials_needed`:

| α | 0 failures | 1 | 2 | 3 | ratio to 299 at 0 failures |
|---|---|---|---|---|---|
| 1 | 984 | 1,262 | 1,498 | 1,712 | 3.29 |
| 10 | 726 | 986 | 1,206 | 1,407 | 2.43 |
| 30 | 602 | 852 | 1,066 | 1,260 | 2.01 |
| 100 | 472 | 717 | 926 | 1,117 | 1.58 |
| 300 | 380 | 635 | 851 | 1,049 | 1.27 |
| 1000 | 327 | 625 | 878 | 1,107 | 1.09 |
| fixed-n Clopper–Pearson | 299 | 473 | 628 | 773 | 1 |

The zero-failure column matches the originally computed values.
A large α is cheap when every outcome succeeds and costs more once failures
appear (α = 1000 needs more trials than α = 300 from one failure on),
because it puts the prior mass near 1. α is therefore a registered design
parameter, fixed before data. The 735 clean outcomes already collected per
action certify 0.98703 at α = 1 and 0.99306 at α = 100 anytime-validly,
against 0.99593 by fixed-n Clopper–Pearson at n = 735. As n grows the
mixture's width shrinks like √(log n / n), not at the law-of-the-iterated-
logarithm rate √(log log n / n) that stitched boundaries attain (Howard et
al. 2021); for the sample sizes here the mixture is adequate.

**References for this section.** J. Ville, *Étude critique de la notion de
collectif*, Gauthier-Villars, 1939. H. Robbins, "Statistical methods related
to the law of the iterated logarithm", *Annals of Mathematical Statistics*
41(5), 1970 (pages to verify). S. R. Howard, A. Ramdas, J. McAuliffe and
J. Sekhon, "Time-uniform, nonparametric, nonasymptotic confidence
sequences", *Annals of Statistics* 49(2), 2021 (pages to verify; their
treatment of conjugate beta-binomial mixtures to verify before citing for
this construction). I. Waudby-Smith and A. Ramdas, "Estimating means of
bounded random variables by betting", *Journal of the Royal Statistical
Society, Series B* 86(1), 2024 (pages to verify). L. Lovász and S. Vempala,
"The geometry of logconcave functions and sampling algorithms", *Random
Structures & Algorithms* 30(3), 2007 (lemma number to verify).

Code: `meridian/rws/certify.py` (`log_mixture`, `cs_lower`,
`cs_trials_needed`, `AnytimeMonitor`); `tests/test_anytime.py` (martingale
value at ℓ_n by numerical integration, monotonicity, coverage under optional
stopping against re-issued Clopper–Pearson);
`experiments/paper2/er11_anytime.py`, `tests/test_er11.py`;
`docs/paper2/t6_numbers.md`.

---

# Addition for revision 3 (proposed `meridian-r/3`): Proposition C

Status: written for external proof review; not yet reviewed. This is an elementary dominance statement. It is
deliberately narrow: it says what binding the evidence to a context licenses, and lists what it does not.

## Proposition C (configuration consistency)

**Setting.** A *configuration* is a tuple γ = (rail, adapter, route configuration, action a, fallback b ∈ {none} ∪
actions, payout mode, hold W ∈ [0, ∞) ∪ {none}, finality horizon T, observer set O, suppression budget f < |O|). For a
payment of amount x in currency u, let U(γ; x, u) be the probability that the hop is undone at finality when the
platform runs γ against the adversary of the certificate (an adaptive adversary that silences at most f observers
and diverts at a time of its choice within the hold), the probability being over the observer delays and the action
outcomes. The *evidence context* c is a configuration together with an amount range [x₋, x₊], a currency set K and a
sampling plan; the *execution policy* π is a configuration together with the amount x and the currency u of the
payment to be executed. `check_execution(c, π)` (`meridian/rws/context.py`) returns no reason exactly when

 (i) rail, adapter, route configuration, action, payout mode and environment of π equal those of c;
 (ii) b_π = b_c, or b_c = none;
 (iii) W_π ≥ W_c (W_c = none: no condition; W_π = none while W_c ≠ none: refused);
 (iv) T_π ≥ T_c;
 (v) O_π ⊇ O_c;
 (vi) f_π ≤ f_c;
 (vii) x ∈ [x₋, x₊], u ∈ K, and the sampling plan equals c's when π names one.

**Assumptions.**

* (A1) *Honest context.* The evidence behind the bound ℓ was collected under the configuration of c, on payments
  with amounts in [x₋, x₊] and currencies in K, and ℓ is a valid lower bound for the undo probability of that
  population: Pr[U(γ_c; x, u) ≥ ℓ] holds with the stated confidence, for the sampling plan named in c. (That ℓ is a
  valid bound is the content of T5 and T6 and is not re-proved here; that the context is truthful is a trust
  assumption on the signer, auditable through the dataset hashes.)
* (A2) *Faithful execution.* The adapter runs π as written: it holds for W_π, tracks to T_π, runs the observers in
  O_π, has the payout mode of π and has b_π available.
* (A3) *Monotonicity.* (a) *Hold.* The probability of catching a diversion within the hold, Pr[{d_(f+1) ≤ t} ∩ S]
  with t = W − d_d − d_v, is nondecreasing in W (this is T1, since {d_(f+1) ≤ t} grows with t). (b) *Horizon.* Tracking
  to a later horizon only converts more provisional outcomes into final ones, and a later final failure of a
  provisional success is counted either way, so the probability of a recorded final undo is nondecreasing in T. (c)
  *Observers and suppression.* The delays of the observers of O_c are the same random variables whether or not further
  observers run (adding an observer does not change the others' latencies). (d) *Fallback.* If the first action fails
  the fallback is then tried, so the success probability is at least s_a + (1 − s_a) s_b ≥ s_a (`certify.with_fallback`). (e) *Population.* The undo probability is the same for every payment of the population of c
  (amounts in range, currencies in K): there is no dependence on x or u inside the range.

**Statement.** If `check_execution(c, π) = []` and (A1)–(A3) hold, then for a payment of the population of c,

  U(γ_π; x, u) ≥ U(γ_c; x, u),

so the certified lower bound ℓ of c is a lower bound on the undo probability under π with the same confidence.

**Proof.** Move from γ_c to γ_π in four steps, each weakly increasing U, using the same sample space for the delays
and the action outcomes (a coupling, so that each inequality holds pathwise).

1. *Hold and horizon.* Raise W from W_c to W_π ≥ W_c and T from T_c to T_π ≥ T_c with everything else fixed. By (A3)(a)
   the catch event {d_(f+1) ≤ t} can only grow; by (A3)(b) the set of outcomes recorded as final can only grow.
2. *Observers.* Add the observers of O_π \ O_c. By (A3)(c) the delays of the observers already present are
   unchanged; the (f+1)-th smallest of a larger multiset of values is at most the (f+1)-th smallest of a subset, so
   d_(f+1) is pathwise no larger, and the catch event only grows.
3. *Suppression.* Lower the budget from f_c to f_π ≤ f_c. The adversary can silence fewer observers; the quantity
   d_(f+1) is nondecreasing in f (the (f+1)-th order statistic of a fixed set is nondecreasing in f), so d_(f_π+1) ≤
   d_(f_c+1) and the catch event only grows.
4. *Fallback.* If b_c = none and b_π ≠ none, the success probability changes from s_a to s_a + (1 − s_a) s_b ≥ s_a,
   by (A3)(d). If b_c ≠ none, (ii) gives b_π = b_c, no change.

By (i) and (A2) the remaining fields are those of c, and by (vii) with (A3)(e) the payment belongs to the population
whose undo probability the evidence measured. Chaining the four steps, U(γ_π; x, u) ≥ U(γ_c; x, u). With (A1), ℓ lower-bounds the right-hand side with its
stated confidence, hence the left-hand side. ∎

**Remarks (what the proposition does not say).**

1. It is a sufficient condition. A policy the table refuses may still be covered (for example a shorter hold whose
   catch probability happens to be the same); the table has no way to know, and refuses.
2. Each condition is necessary for the argument in the sense that dropping it admits a counterexample: with W_π < W_c
   and a catch time between them, the diversion is not caught; with f_π > f_c an adversary silencing the fastest
   observer delays the (f+1)-th report past the hold; with automatic payouts the funds leave before the hold is
   relevant; with an amount outside the sampled range (A3)(e) is not supported by the evidence.
3. It says nothing about the validity of ℓ (T5, T6), the truthfulness of the context (A1), or that the adapter
   really runs π (A2). The enforcement points (`meridian/rws/enforce.py`) check the observable parts of (A2) before
   release and before each intervention, namely the payout mode as read from the processor, the hold and the fallback
   availability; they cannot check that observers are not silenced by an adversary beyond f_π, which is the threat model.
4. (A3)(e) is an assumption about the population, tested only by the sampling plan's coverage of amounts and
   currencies; the registered experiments sample three amounts and one currency, and a certificate claiming a wider
   range is not supported by them.

Code: `meridian/rws/context.py` (`EvidenceContext`, `ExecutionPolicy`, `check_execution`), `meridian/rws/certificate.py`
(`issue_v3`, `verify`), `meridian/rws/enforce.py`; `tests/test_context.py` (the table row by row; acceptance equals the
conditions (i)–(vii) as stated apart from the implementation, by `hypothesis`; the pathwise monotonicity of steps 2 and
3 on sampled latencies; the fallback step), `tests/test_spec_vectors.py` (v3 vectors).
