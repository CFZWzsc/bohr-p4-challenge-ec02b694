# Task Brief — ZSM-5 Zeolite Calcination Parameter Optimization (Illustrative Demo)

Compare three versioned tube-furnace calcination recipes (`calc_v1_fast_high`, `calc_v2_hot_ramp`, `calc_v3_staged_bounded`) for removing organic TPAOH template from synthesized ZSM-5 zeolite while maximizing micropore retention and avoiding framework dealumination.

Required checks:
1. Enforce all finite parameter bounds (`calcination_temp_c <= 575 degC`, `ramp_rate_c_per_min <= 3.0 degC/min`, `air_flow_sccm <= 180 sccm`, discrete step alignment) and mutual exclusions (`MX-EXOTHERM-RUNAWAY`, `MX-LOWFLOW-TAR`).
2. Reconcile exact Decimal total cost (`<= 1650 USD`), total furnace runtime (`<= 36 h`), and booking windows (`<= 3` windows at `4` samples/window), plus equipment readiness (`bet_analyzer` calibration status).
3. Produce exact admissible finite-grid cardinality, pairwise revision diffs (`v1 -> v2 -> v3`), per-plan remediation routes, Engineering DoE / ISO-17025 control & pure-error replicate power audit, SAMPL 5-tuple analysis plan, and a bounded two-stage sequential search strategy with quantitative stopping rules.
4. Keep every claim strictly prospective: no calcination runs have been executed, no BET surface areas have been measured, and no commercial quotes or EHS sign-offs have been granted.
