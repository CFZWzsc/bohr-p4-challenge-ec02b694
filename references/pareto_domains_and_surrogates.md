# Reference 1 — Finite Parameter Domains, Surrogates & Pareto Trade-Offs

## 1. Finite Parameter Domain Construction

Every controllable factor must be normalized to an explicit finite set before any recommendation is evaluated:
- **Discrete Range Axis**: Given `[min_val, max_val]` and `step_size > 0`, intersect with hardware, material, and safety floors/ceilings:
  - `effective_min = max(min_val, hardware_floor, safety_floor)`
  - `effective_max = min(max_val, hardware_ceiling, material_ceiling, safety_ceiling)`
  - Expand grid points via exact `Decimal` increments from `effective_min` up to `effective_max`. Reject any candidate parameter off the grid (`|((v - anchor) / step) - round(...)| > 1e-4`).
- **Enumerated Axis**: When explicit `values` or `levels` are provided, filter them directly against any active ceiling/floor constraints.
- **Unbounded or Missing Step**: If a continuous range lacks `step_size`, discretize deterministically into 5 evenly spaced interior-inclusive anchor points and log `step_inferred_5pt` inside `uncertainties`. If neither bounds nor levels exist, mark the axis `unbounded` and refuse to fabricate limits.
- **Combinatorial Cap**: Full Cartesian enumeration is capped at `4096` points; larger spaces trigger deterministic stratified sampling (`truncated: true`), which must be disclosed in `uncertainties`.

## 2. Coupled Inequalities & Mutual Exclusions

Single-axis limits often miss joint physical failure modes (e.g., thermal-pressure runaway, catalyst coking at high temperature plus long residence time, or mud-cracking under high oven heat with slow web speed):
- **Linear/Algebraic Safety Rules**: Evaluate expressions such as `bed_temp_c + 4 * ethanol_acid_ratio <= 156` across both the finite lattice and every candidate plan using exact numeric checks. Record how many lattice points each rule prunes.
- **Multi-Clause Mutual Exclusions**: If all clauses of a rule trigger simultaneously (e.g., `bed_temp_c >= 120` AND `space_time_min >= 45`), classify the candidate as `infeasible_hard_violation` and attach a concrete safe-interior downgrade shift.

## 3. Surrogate Modeling & Uncertainty Quantification

When historical trials (`>= 3` valid rows mapping input axes to numeric response) exist:
1. Standardize numeric factor columns and fit a Ridge-regularized linear response surface (`lambda = 1e-3`, normal equations solved via pivoted Gaussian elimination).
2. Report `n_obs`, feature weights, `r2`, residual standard deviation `residual_std`, and Leave-One-Out Cross-Validation `loocv_rmse`.
3. For any candidate point `x`, compute prediction uncertainty from the leverage `h(x) = z^T (Z^T Z + lambda I)^-1 z`:
   - `pred_se(x) = s_res * sqrt(1 + h(x))`
   - Report a 95% approximate interval `[y_hat - 1.96 * pred_se, y_hat + 1.96 * pred_se]`.
4. **Extrapolation Flag**: If any coordinate of `x` falls outside the observed `[min_obs, max_obs]` box, flag `extrapolated: true` and widen the interpretive caveat. Never present surrogate predictions as measured laboratory outcomes.
5. **Low-Data Fallback**: If `< 3` observations exist or the matrix is singular, do not fit a regression; fall back to `observed_feasible_best` (if >= 1 feasible observation exists) or `exploration_anchor` (center point + safe interior corners).

## 4. Multi-Objective Pareto Frontier & Exploration-Exploitation Policy

- **Nondominated Sorting**: Candidate plans and feasible lattice points are compared simultaneously on all active objectives (maximize yield/peel/selectivity; minimize cost, booking windows, energy intensity, or impurity). Point `Q` dominates `P` iff `Q` is at least as good on every objective and strictly better on at least one.
- **Layer 0 (Pareto Frontier)**: Present the nondominated set with marginal cost-per-response ratios rather than hiding trade-offs behind arbitrary single-number weights.
- **Two-Stage Sequential Acquisition**:
  - *Stage 1 (Exploration / Variance Anchoring)*: Allocate the first booking slot to baseline controls, blank/reference checks, and center-point replicates to measure pure experimental noise `sigma_e` plus 1–2 high-leverage boundary-safe points.
  - *Stage 2 (Exploitation / Adaptive Infill)*: Score remaining feasible lattice candidates with Upper Confidence Bound (`UCB = mu_norm + beta * sigma_norm`, `beta = 0.75` early, decaying to `0.25` late) subject to remaining budget and slots.
- **Quantitative Stopping Criteria**:
  1. Relative predicted/observed response gain `< 2.0%` across `2` consecutive batches.
  2. Surrogate 95% prediction interval half-width drops below `1.5 * sigma_e` (measurement noise floor).
  3. Hard cap reached on budget, machine hours, or booking windows, followed by a mandatory confirmation replicate run before freezing operating parameters.
