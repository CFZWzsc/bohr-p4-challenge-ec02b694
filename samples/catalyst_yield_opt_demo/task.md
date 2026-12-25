# Workorder — Continuous-Flow Bio-Succinic Acid Esterification Optimization

Prepare a prospective constrained parameter optimization plan for synthesizing diethyl succinate over a sulfated zirconia (`ZrO2-SO4^2-`) fixed-bed microreactor across three versioned plans (`cat_v1_high_temp_overdrive`, `cat_v2_coking_dwell`, `cat_v3_pareto_bounded`).

Objectives and constraints:
1. Maximize `diester_yield_pct` (`%`, measured by calibrated GC-FID) while restraining `energy_intensity_kj_g` (`kJ/g`) and total prospective experiment cost (`<= 1850 USD`, `<= 3` booking windows, `<= 16 h`).
2. Enforce all finite parameter bounds (`bed_temp_c <= 130 C`), the coupled vapor-pressure rule `bed_temp_c + 4 * ethanol_acid_ratio <= 156` (`PRES-TEMP-ETH`), and the coking exclusion `MX-COKE-LOWFLOW` (`bed_temp_c >= 120 C` with `space_time_min >= 45 min`).
3. Fit and report a transparent surrogate model on the 7 historical baseline runs in `pilot_trials.csv` with LOOCV error and prediction uncertainty intervals, and specify an exploration-vs-exploitation two-stage sequential search schedule with quantitative stopping criteria.
4. Keep every claim strictly prospective: do not assert completed wet-lab trials, measured future yields, binding vendor quotes, or granted EHS clearance.
