# Shared Catalysis Facility SOP — Quartz Tube Furnace Zeolite Calcination

## 1. Thermal, Ramp & Gas-Flow Operating Limits
- Quartz tube furnace hardware reaches `650 degC`, but ZSM-5 framework dealumination and micropore collapse accelerate sharply above `575 degC` in dry air (`step 25 degC`).
- Exothermic oxidation of occluded TPAOH template induces internal bed hot-spots above `3.0 degC/min`; keep ramp rates strictly within `0.5–3.0 degC/min` (`step 0.5 degC/min`).
- Dry synthetic air mass-flow controller is calibrated from `40` to `180 sccm` (`step 20 sccm`).

## 2. Coupled Mutual Exclusions & Equipment Interlocks
- Operating at `calcination_temp_c >= 550 degC` paired with `ramp_rate_c_per_min >= 2.5 degC/min` (`MX-EXOTHERM-RUNAWAY`) risks localized steam dealumination and must be rejected.
- Operating at `air_flow_sccm == 40 sccm` and `calcination_temp_c == 550 degC` (`MX-LOWFLOW-TAR`) leaves incomplete coke combustion and residual tar inside micropores.
- Any downstream characterization unit flagged as `awaiting_calibration` blocks batch execution until calibration sign-off is logged by the equipment engineer.

## 3. Prospective Scheduling & Safety Notice
- Shared furnace bookings hold up to `4` quartz sample boats per booking window (`max 3` windows, `<= 36 h` total runtime, `<= 1650 USD` prospective budget).
- This prospective fee schedule and SOP do not represent executed calcination runs, measured BET isotherms, binding commercial vendor quotations, or granted institutional EHS clearance.
