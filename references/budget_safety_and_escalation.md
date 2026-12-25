# Reference 2 — Resource Arithmetic, Safety Gates & Conflict Escalation

## 1. Exact `Decimal` Resource & Booking-Window Accounting

All cost and scheduling numbers must be computed in exact `Decimal` arithmetic (rounded half-up to 2 decimal places) so any reviewer can reproduce totals to the cent:
- **Machine Hours**: `total_machine_hours = sample_count * hours_per_sample`
- **Component Costs**:
  - `instrument_cost = total_machine_hours * instrument_rate_per_hour`
  - `reagent_cost = sample_count * reagent_gas_per_sample`
  - `consumable_cost = sample_count * consumable_per_sample`
  - `setup_fee = fixed_setup_fee` if `sample_count > 0` else `0.00`
  - `total_cost = instrument_cost + reagent_cost + consumable_cost + setup_fee`
- **Flat-Rate & Tiered Schedules**:
  - When a case supplies only `cost_per_run`, compute `planned_cost = planned_runs * cost_per_run` and verify `planned_cost <= budget_limit` and `planned_runs <= max_runs`. If `cost_per_run` is absent, set budget comparison to `null` and log the omission in `uncertainties`.
  - When a contract specifies tiered blocks or explicit `line_items`, verify `sum(line_items) == total_cost` within `0.05` currency units without forcing a linear formula.
- **Booking Windows**:
  - `booking_windows_required = ceil(sample_count / samples_per_window)` for `sample_count > 0` (`0` otherwise).
  - Verify `booking_windows_required <= max_booking_windows` and `schedule_hours <= schedule_limit_hours`.

## 2. Safety, Controls & Equipment Readiness Gates

Before marking any candidate plan `feasible`, check four operational gates:
1. **Hard Safety / Material / Coupled Envelopes**: Any breach immediately forces `verdict = "infeasible_hard_violation"`.
2. **Boundary Margin Check**: A setting exactly equal to `safety_ceiling` triggers a `pending_gates` note requiring written EHS boundary sign-off (`conditionally_feasible_pending_signoff`).
3. **Equipment Availability**: Status `unavailable`, `broken`, or `missing` is a hard violation; `needs_procurement`, `outsourceable`, or `pending` caps the verdict at `conditionally_feasible_pending_signoff`.
4. **Controls & Approvals**: Plans specifying fewer than `2` controls (e.g., missing blank or reference/center-point replicate) or carrying pending EHS/IRB/IACUC/interlock approvals cannot be declared unconditionally executable; place every open prerequisite into `confirmation_items`.

## 3. All-Infeasible & Constraint-Conflict Escalation Protocol

Real experimental design tasks frequently feature an empty feasible region or `3/3` candidate plans that all violate at least one hard limit (e.g., target yield requires temperature above catalyst sintering ceiling, or minimum replicate count exceeds booking budget).

When **no candidate plan is feasible** (or `feasible_lattice_count == 0`):
1. **Honest Status & Recommendation**:
   - Set `status` to `"infeasible_escalate"` (or `"partial"` if required by contract enum).
   - Set `recommended_version_id` to `"none_feasible_require_downgrade"`.
   - NEVER promote the "least bad" violating plan to `feasible` or `recommended`.
2. **Minimal Conflict Witness**:
   - Enumerate the exact conflicting clauses (axis ceilings, coupled inequalities, mutual exclusions, or resource caps) and quantify each violation margin.
3. **Four-Tier Remediation & Decision Matrix**:
   - **Parameter Downgrade**: Propose the closest safe-interior parameter adjustment (e.g., lower temperature below sintering limit or shorten residence time below coking onset) and disclose the expected response trade-off.
   - **Constraint Relaxation Proposal (Human Approval Required)**: Specify which soft/resource constraint (e.g., extra booking slot or higher budget ceiling) would unlock feasibility, clearly noting it cannot be assumed unilaterally.
   - **Human Escalation**: Assign explicit owner roles (principal investigator, facility engineer, EHS officer) to resolve equipment or safety conflicts.
   - **Run Termination / Abort Criterion**: Define when to halt booking altogether (e.g., safety interlock failure, missing critical instrument, or unreconcilable material/thermal conflict).
