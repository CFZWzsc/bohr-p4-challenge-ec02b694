# Microreactor Facility SOP — Sulfated Zirconia Continuous-Flow Esterification

## 1. Thermal Stability & Vapor-Pressure Envelope
- Although the furnace controller can heat to 160 C, sulfated zirconia undergoes rapid desulfation above 130 C; therefore, the hard catalyst and safety ceiling for `bed_temp_c` is 130 C on a 10 C discrete step grid (80-130 C feasible).
- Feed stoichiometry `ethanol_acid_ratio` is metered from 3.0 to 9.0 mol/mol in 1.0 mol/mol increments, and `space_time_min` is stepped from 15 to 60 min in 15 min increments.
- Coupled relief-valve constraint `PRES-TEMP-ETH`: to keep reactor back-pressure safely below the 12 bar relief valve setpoint, every operating condition must satisfy `bed_temp_c + 4 * ethanol_acid_ratio <= 156`.

## 2. Catalyst Coking Mutual Exclusion & Conflict Escalation
- Mutual exclusion `MX-COKE-LOWFLOW`: combining `bed_temp_c >= 120 C` with `space_time_min >= 45 min` induces heavy oligomer coking and irreversible sulfate leaching; downgrade to `bed_temp_c <= 110 C` or `space_time_min <= 30 min`.
- If all proposed recipes breach hard thermal, pressure, coking, or budget limits, halt booking immediately, set `recommended_version_id` to `none_feasible_require_downgrade`, and escalate relaxation choices to the microreactor lab lead and EHS officer.

## 3. Prospective Scheduling & Analytical Controls
- Facility booking windows handle up to 3 steady-state sample points per window (maximum 3 windows, schedule limit 16 h, prospective budget cap 1850 USD at 95 USD/h * 1.5 h/sample + 42 USD reagent + 28 USD consumables + 180 USD setup).
- Each acceptable execution plan requires at least two analytical controls (blank ethanol feed flush plus calibrated diethyl succinate GC-FID standard) and a center-point catalyst stability replicate.
- Prospective facility fee sheets and surrogate projections do not represent executed flow runs, binding commercial quotations, or granted EHS approvals.
