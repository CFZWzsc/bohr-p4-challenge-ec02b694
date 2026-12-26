"""Pure-stdlib Modified Gram-Schmidt QR-Ridge surrogate and finite-lattice search planner."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import itertools
import math
from typing import Any, Mapping, Sequence

from .spec_models import (
    AxisGrid,
    BoundClause,
    CoupledInequality,
    ExclusionRule,
    ObjectiveSpec,
    ObservationPoint,
    ResourceSchedule,
    canonical_key,
    dec_to_json,
)

MAX_GRID_ENUM = 12000

# Two-sided 95% Student-t critical values by degrees of freedom (df=1..30, fallback 1.96)
_T95_TABLE: dict[int, float] = {
    1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571,
    6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228,
    12: 2.179, 15: 2.131, 20: 2.086, 25: 2.060, 30: 2.042,
}


def _t_critical_95(df: int) -> float:
    if df <= 0:
        return 2.571
    if df in _T95_TABLE:
        return _T95_TABLE[df]
    for k in sorted(_T95_TABLE):
        if df <= k:
            return _T95_TABLE[k]
    return 1.96


def _dot(u: Sequence[float], v: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(u, v))


def _qr_mgs(cols: list[list[float]]) -> tuple[list[list[float]], list[list[float]]] | None:
    """Modified Gram-Schmidt QR decomposition on column-major matrix A (m x p)."""
    p = len(cols)
    if p == 0:
        return None
    m = len(cols[0])
    q_cols: list[list[float]] = []
    r_mat: list[list[float]] = [[0.0] * p for _ in range(p)]
    for j in range(p):
        v = list(cols[j])
        for i in range(j):
            rij = _dot(q_cols[i], v)
            r_mat[i][j] = rij
            qi = q_cols[i]
            v = [v[row] - rij * qi[row] for row in range(m)]
        norm_v = math.sqrt(_dot(v, v))
        if norm_v < 1e-11:
            return None
        r_mat[j][j] = norm_v
        q_cols.append([val / norm_v for val in v])
    return q_cols, r_mat


def _back_substitute(r_mat: list[list[float]], rhs: Sequence[float]) -> list[float] | None:
    p = len(rhs)
    sol = [0.0] * p
    for i in range(p - 1, -1, -1):
        diag = r_mat[i][i]
        if abs(diag) < 1e-12:
            return None
        acc = rhs[i] - sum(r_mat[i][k] * sol[k] for k in range(i + 1, p))
        sol[i] = acc / diag
    return sol


def _invert_upper_tri(r_mat: list[list[float]]) -> list[list[float]] | None:
    p = len(r_mat)
    inv = [[0.0] * p for _ in range(p)]
    for col in range(p):
        basis = [1.0 if row == col else 0.0 for row in range(p)]
        vec = _back_substitute(r_mat, basis)
        if vec is None:
            return None
        for row in range(p):
            inv[row][col] = vec[row]
    return inv


@dataclass(frozen=True, slots=True)
class PredictionEstimate:
    point_mean: float
    ci95_half_width: float
    lower_95: float
    upper_95: float
    leverage: float
    extrapolating: bool
    extrapolated_axes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "predicted_mean": round(self.point_mean, 4),
            "pi95_half_width": round(self.ci95_half_width, 4),
            "predicted_range_95": [round(self.lower_95, 4), round(self.upper_95, 4)],
            "leverage": round(self.leverage, 4),
            "in_observed_hull": not self.extrapolating,
            "extrapolated_axes": list(self.extrapolated_axes),
        }


@dataclass(frozen=True, slots=True)
class SurrogateSummary:
    status: str  # "fitted" | "insufficient_observations" | "singular_design" | "no_objective"
    objective_name: str | None
    usable_n: int
    feature_names: tuple[str, ...]
    ridge_lambda: float
    coefficients: dict[str, float] | None
    r_squared: float | None
    residual_sigma: float | None
    loocv_rmse: float | None
    observed_box: dict[str, tuple[float, float]]
    _means: tuple[float, ...] = ()
    _scales: tuple[float, ...] = ()
    _beta_std: tuple[float, ...] = ()
    _r_inv: tuple[tuple[float, ...], ...] = ()
    _df: int = 1

    def predict(self, assignment: Mapping[str, Decimal | float]) -> PredictionEstimate | None:
        if self.status != "fitted" or not self._beta_std:
            return None
        norm_lookup = {canonical_key(k): float(v) for k, v in assignment.items()}
        z_vec = [1.0]
        extrap_axes: list[str] = []
        for idx, fname in enumerate(self.feature_names):
            raw_v = norm_lookup.get(canonical_key(fname))
            if raw_v is None:
                return None
            lo, hi = self.observed_box[fname]
            if raw_v < lo - 1e-9 or raw_v > hi + 1e-9:
                extrap_axes.append(fname)
            z_vec.append((raw_v - self._means[idx]) / self._scales[idx])
        pred = _dot(z_vec, self._beta_std)
        # Leverage h = || R^{-T} z ||^2
        p = len(z_vec)
        proj = [sum(self._r_inv[row][col] * z_vec[row] for row in range(p)) for col in range(p)]
        lev = max(0.0, _dot(proj, proj))
        sigma = self.residual_sigma if self.residual_sigma is not None else 0.0
        half_w = _t_critical_95(self._df) * sigma * math.sqrt(1.0 + lev)
        return PredictionEstimate(
            point_mean=pred,
            ci95_half_width=half_w,
            lower_95=pred - half_w,
            upper_95=pred + half_w,
            leverage=lev,
            extrapolating=bool(extrap_axes or lev > 0.95),
            extrapolated_axes=tuple(extrap_axes),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "method": "modified_gram_schmidt_qr_ridge_linear",
            "objective": self.objective_name,
            "usable_observations": self.usable_n,
            "ridge_lambda": self.ridge_lambda,
            "coefficients": self.coefficients,
            "r_squared": self.r_squared,
            "residual_sigma": self.residual_sigma,
            "loocv_rmse": self.loocv_rmse,
            "observed_envelope": {
                k: {"min": round(v[0], 6), "max": round(v[1], 6)} for k, v in self.observed_box.items()
            },
            "epistemic_note": (
                "线性代理模型仅用于前瞻排序与区间估计，不是机理模型或已实测结果；落出观测边界盒的点须视为待验证外推假设。"
            ),
        }


class QRRidgeSurrogate:
    """Fits a standardized linear surrogate via augmented Modified Gram-Schmidt QR."""

    def __init__(self, ridge_lambda: float = 1e-4) -> None:
        self.ridge_lambda = ridge_lambda

    def fit(
        self,
        observations: Sequence[ObservationPoint],
        axes: Sequence[AxisGrid],
        objective: ObjectiveSpec | None,
    ) -> tuple[SurrogateSummary, list[dict[str, Any]]]:
        if objective is None or not axes:
            return (
                SurrogateSummary(
                    status="no_objective",
                    objective_name=objective.name if objective else None,
                    usable_n=0,
                    feature_names=tuple(ax.name for ax in axes),
                    ridge_lambda=self.ridge_lambda,
                    coefficients=None,
                    r_squared=None,
                    residual_sigma=None,
                    loocv_rmse=None,
                    observed_box={},
                ),
                [],
            )

        fnames = tuple(ax.name for ax in axes)
        target_ck = canonical_key(objective.name)
        usable: list[tuple[ObservationPoint, list[float], float]] = []
        for obs in observations:
            p_lookup = {canonical_key(k): float(v) for k, v in obs.parameters.items()}
            r_lookup = {canonical_key(k): float(v) for k, v in obs.responses.items()}
            if target_ck not in r_lookup:
                continue
            if not all(canonical_key(fn) in p_lookup for fn in fnames):
                continue
            x_raw = [p_lookup[canonical_key(fn)] for fn in fnames]
            usable.append((obs, x_raw, r_lookup[target_ck]))

        n = len(usable)
        k_feat = len(fnames)
        obs_box: dict[str, tuple[float, float]] = {}
        for j, fn in enumerate(fnames):
            col_vals = [row[1][j] for row in usable]
            if col_vals:
                obs_box[fn] = (min(col_vals), max(col_vals))

        if n < max(3, k_feat + 1):
            return (
                SurrogateSummary(
                    status="insufficient_observations",
                    objective_name=objective.name,
                    usable_n=n,
                    feature_names=fnames,
                    ridge_lambda=self.ridge_lambda,
                    coefficients=None,
                    r_squared=None,
                    residual_sigma=None,
                    loocv_rmse=None,
                    observed_box=obs_box,
                ),
                [],
            )

        means = [sum(row[1][j] for row in usable) / n for j in range(k_feat)]
        scales = []
        for j in range(k_feat):
            var = sum((row[1][j] - means[j]) ** 2 for row in usable) / n
            sd = math.sqrt(var)
            scales.append(sd if sd > 1e-12 else 1.0)

        p = k_feat + 1
        sqrt_lam = math.sqrt(max(self.ridge_lambda, 0.0))
        # Build augmented column-major matrix [Z; sqrt(lam) * D] where intercept is unpenalized
        aug_cols: list[list[float]] = []
        for col_idx in range(p):
            col_data: list[float] = []
            for _, x_raw, _ in usable:
                if col_idx == 0:
                    col_data.append(1.0)
                else:
                    col_data.append((x_raw[col_idx - 1] - means[col_idx - 1]) / scales[col_idx - 1])
            for reg_idx in range(k_feat):
                col_data.append(sqrt_lam if (col_idx - 1) == reg_idx else 0.0)
            aug_cols.append(col_data)

        y_aug = [row[2] for row in usable] + [0.0] * k_feat
        qr_res = _qr_mgs(aug_cols)
        if qr_res is None:
            return (
                SurrogateSummary(
                    status="singular_design",
                    objective_name=objective.name,
                    usable_n=n,
                    feature_names=fnames,
                    ridge_lambda=self.ridge_lambda,
                    coefficients=None,
                    r_squared=None,
                    residual_sigma=None,
                    loocv_rmse=None,
                    observed_box=obs_box,
                ),
                [],
            )

        q_cols, r_mat = qr_res
        qty = [_dot(q_cols[j], y_aug) for j in range(p)]
        beta_std = _back_substitute(r_mat, qty)
        r_inv = _invert_upper_tri(r_mat)
        if beta_std is None or r_inv is None:
            return (
                SurrogateSummary(
                    status="singular_design",
                    objective_name=objective.name,
                    usable_n=n,
                    feature_names=fnames,
                    ridge_lambda=self.ridge_lambda,
                    coefficients=None,
                    r_squared=None,
                    residual_sigma=None,
                    loocv_rmse=None,
                    observed_box=obs_box,
                ),
                [],
            )

        # Back-transform coefficients into physical units
        raw_intercept = beta_std[0] - sum(beta_std[j + 1] * means[j] / scales[j] for j in range(k_feat))
        coeff_map: dict[str, float] = {"intercept": round(raw_intercept, 6)}
        for j, fn in enumerate(fnames):
            coeff_map[fn] = round(beta_std[j + 1] / scales[j], 6)

        y_vals = [row[2] for row in usable]
        mean_y = sum(y_vals) / n
        residuals: list[float] = []
        loocv_sq: list[float] = []
        obs_audit: list[dict[str, Any]] = []
        for idx, (obs, x_raw, y_obs) in enumerate(usable):
            z_row = [1.0] + [(x_raw[j] - means[j]) / scales[j] for j in range(k_feat)]
            y_hat = _dot(z_row, beta_std)
            err = y_obs - y_hat
            residuals.append(err)
            h_ii = sum(q_cols[col][idx] ** 2 for col in range(p))
            denom = max(1.0 - h_ii, 0.05)
            loocv_sq.append((err / denom) ** 2)
            obs_audit.append(
                {
                    "row_index": obs.row_index,
                    "parameters": {k: dec_to_json(v) for k, v in obs.parameters.items()},
                    "observed": round(y_obs, 6),
                    "predicted": round(y_hat, 6),
                    "residual": round(err, 6),
                    "leverage": round(h_ii, 4),
                    "origin": obs.origin,
                }
            )

        ss_res = sum(e * e for e in residuals)
        ss_tot = sum((y - mean_y) ** 2 for y in y_vals)
        r2 = (1.0 - ss_res / ss_tot) if ss_tot > 1e-12 else None
        df = max(n - p, 1)
        sigma = math.sqrt(ss_res / df)
        loocv_rmse = math.sqrt(sum(loocv_sq) / n)

        summary = SurrogateSummary(
            status="fitted",
            objective_name=objective.name,
            usable_n=n,
            feature_names=fnames,
            ridge_lambda=self.ridge_lambda,
            coefficients=coeff_map,
            r_squared=round(r2, 6) if r2 is not None else None,
            residual_sigma=round(sigma, 6),
            loocv_rmse=round(loocv_rmse, 6),
            observed_box=obs_box,
            _means=tuple(means),
            _scales=tuple(scales),
            _beta_std=tuple(beta_std),
            _r_inv=tuple(tuple(row) for row in r_inv),
            _df=df,
        )
        return summary, obs_audit


class LatticeSearchPlanner:
    """Enumerates constrained finite lattices and builds sequential search schedules."""

    def build_feasible_lattice(
        self,
        axes: Sequence[AxisGrid],
        single_bounds: Sequence[BoundClause],
        exclusions: Sequence[ExclusionRule],
        coupled_rules: Sequence[CoupledInequality],
    ) -> dict[str, Any]:
        per_axis_levels: dict[str, list[Decimal]] = {}
        axis_reports: list[dict[str, Any]] = []
        pruning_notes: list[str] = []

        for ax in axes:
            raw_levels, mode = ax.discrete_levels()
            eff_lo, eff_hi, binding = ax.effective_bounds()
            filtered = list(raw_levels)
            for clause in single_bounds:
                if canonical_key(clause.parameter) != canonical_key(ax.name):
                    continue
                before = len(filtered)
                filtered = [v for v in filtered if clause.satisfied_by(v)]
                if len(filtered) != before:
                    pruning_notes.append(f"{ax.name}: pruned {before}->{len(filtered)} by {clause.label or clause.origin}")
            per_axis_levels[ax.name] = filtered
            axis_reports.append(
                {
                    "name": ax.name,
                    "unit": ax.unit,
                    "nominal_range": [dec_to_json(ax.low), dec_to_json(ax.high)],
                    "step_size": dec_to_json(ax.step),
                    "safe_effective_range": [dec_to_json(eff_lo), dec_to_json(eff_hi)],
                    "binding_limits": binding,
                    "grid_mode": mode,
                    "feasible_level_count": len(filtered),
                    "feasible_levels_preview": [dec_to_json(v) for v in filtered[:12]],
                    "constraint_basis": ax.basis,
                }
            )

        names = [ax.name for ax in axes]
        nominal_total = 1 if names else 0
        for nm in names:
            nominal_total *= len(per_axis_levels[nm])

        truncated = nominal_total > MAX_GRID_ENUM
        candidates: list[dict[str, Decimal]] = []
        rejected_exclusions = 0
        rejected_coupled = 0

        if names and nominal_total > 0:
            if not truncated:
                raw_iter = (
                    dict(zip(names, combo))
                    for combo in itertools.product(*(per_axis_levels[nm] for nm in names))
                )
            else:
                # Deterministic golden-ratio stride sampling across factor grids
                raw_iter = self._stratified_sample(names, per_axis_levels, MAX_GRID_ENUM)

            for pt in raw_iter:
                if any(rule.triggered_by(pt) for rule in exclusions):
                    rejected_exclusions += 1
                    continue
                if any(cr.satisfied_by(pt) is False for cr in coupled_rules):
                    rejected_coupled += 1
                    continue
                candidates.append(pt)

        return {
            "axis_reports": axis_reports,
            "per_axis_levels": per_axis_levels,
            "nominal_grid_size": nominal_total,
            "truncated": truncated,
            "rejected_by_exclusions": rejected_exclusions,
            "rejected_by_coupled": rejected_coupled,
            "feasible_candidates": candidates,
            "feasible_count": len(candidates),
            "pruning_notes": pruning_notes,
        }

    def _stratified_sample(
        self,
        names: Sequence[str],
        per_axis: Mapping[str, list[Decimal]],
        limit: int,
    ) -> list[dict[str, Decimal]]:
        primes = (1, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31)
        out: list[dict[str, Decimal]] = []
        seen: set[tuple[Decimal, ...]] = set()
        idx = 0
        while len(out) < limit and idx < limit * 4:
            tup = tuple(
                per_axis[nm][(idx * primes[pos % len(primes)] + pos) % len(per_axis[nm])]
                for pos, nm in enumerate(names)
            )
            if tup not in seen:
                seen.add(tup)
                out.append(dict(zip(names, tup)))
            idx += 1
        return out

    def build_sequential_schedule(
        self,
        feasible_candidates: Sequence[Mapping[str, Decimal]],
        recommended_runs: int | None,
        schedule: ResourceSchedule,
        surrogate: SurrogateSummary,
        best_point: Mapping[str, Decimal] | None = None,
    ) -> dict[str, Any]:
        """Design a concrete multi-stage sequential search & confirmation schedule."""
        cap_by_runs = schedule.max_runs
        cap_by_windows = (
            schedule.max_booking_windows * schedule.samples_per_window
            if (schedule.max_booking_windows and schedule.samples_per_window)
            else None
        )
        var_cost = schedule.variable_cost_per_sample()
        cap_by_budget = None
        if schedule.budget_limit is not None and var_cost is not None and var_cost > Decimal("0"):
            net_budget = schedule.budget_limit - (schedule.setup_fee or Decimal("0"))
            if net_budget >= Decimal("0"):
                cap_by_budget = int(net_budget // var_cost)
            else:
                cap_by_budget = 0
        cap_by_hours = (
            int(schedule.schedule_limit_hours // schedule.hours_per_sample)
            if (schedule.schedule_limit_hours is not None and schedule.hours_per_sample and schedule.hours_per_sample > Decimal("0"))
            else None
        )
        hard_caps = [c for c in (cap_by_runs, cap_by_windows, cap_by_budget, cap_by_hours) if c is not None]
        effective_max_runs = min(hard_caps) if hard_caps else None

        if recommended_runs is not None and recommended_runs > 0:
            total_runs = recommended_runs
        elif effective_max_runs is not None:
            total_runs = min(effective_max_runs, max(len(feasible_candidates), 1)) if feasible_candidates else 0
        else:
            total_runs = min(len(feasible_candidates), 9)

        stages: list[dict[str, Any]] = []
        if total_runs <= 0:
            strategy_mode = "halted_no_feasible_budget_or_domain"
        elif total_runs <= 3:
            strategy_mode = "compact_confirmation_batch"
            stages.append(
                {
                    "stage": 1,
                    "name": "可行域锚点与确认批",
                    "batch_runs": total_runs,
                    "booking_windows": math.ceil(total_runs / schedule.samples_per_window)
                    if schedule.samples_per_window
                    else None,
                    "acquisition_rule": "围绕当前可行锚点执行基线+中心重复验证，检验响应重现性。",
                }
            )
        else:
            strategy_mode = "two_stage_sequential_pareto_refinement" if total_runs <= 10 else "three_stage_screen_refine_confirm"
            if total_runs <= 10:
                s1 = max(2, math.ceil(total_runs * 0.5))
                s2 = total_runs - s1
                stages.append(
                    {
                        "stage": 1,
                        "name": "第1轮：可行域边界与中心点筛选",
                        "batch_runs": s1,
                        "booking_windows": math.ceil(s1 / schedule.samples_per_window)
                        if schedule.samples_per_window
                        else None,
                        "acquisition_rule": "选取可行域内空间填充点与中心重复点，校准线性代理斜率并检验残差方差。",
                    }
                )
                stages.append(
                    {
                        "stage": 2,
                        "name": "第2轮：局部步进精修与确认重复",
                        "batch_runs": s2,
                        "booking_windows": math.ceil(s2 / schedule.samples_per_window)
                        if schedule.samples_per_window
                        else None,
                        "acquisition_rule": "基于第1轮实测更新代理模型（UCB/Pareto 边际增益排序），对最优邻域做 1 步精修并补做确认重复。",
                    }
                )
            else:
                s1 = max(3, math.ceil(total_runs * 0.4))
                s2 = max(2, math.ceil(total_runs * 0.35))
                s3 = max(1, total_runs - s1 - s2)
                stages.extend(
                    [
                        {
                            "stage": 1,
                            "name": "第1轮：可行空间正交/空间填充初筛",
                            "batch_runs": s1,
                            "booking_windows": math.ceil(s1 / schedule.samples_per_window)
                            if schedule.samples_per_window
                            else None,
                            "acquisition_rule": "覆盖有效安全交集内的中心与对角锚点，识别主效应与离群点。",
                        },
                        {
                            "stage": 2,
                            "name": "第2轮：代理模型更新与 Pareto 前沿定向加密",
                            "batch_runs": s2,
                            "booking_windows": math.ceil(s2 / schedule.samples_per_window)
                            if schedule.samples_per_window
                            else None,
                            "acquisition_rule": "利用第1轮实测重拟合 QR-Ridge 代理并收紧 95% 预测区间，沿最陡增益方向补点。",
                        },
                        {
                            "stage": 3,
                            "name": "第3轮：最优候选点独立重复确认",
                            "batch_runs": s3,
                            "booking_windows": math.ceil(s3 / schedule.samples_per_window)
                            if schedule.samples_per_window
                            else None,
                            "acquisition_rule": "在推荐可行点执行平行重复与阴性/基线对照，核验批间波动低于停止阈值。",
                        },
                    ]
                )

        # Exploration anchors when no single point is pre-selected
        anchors: list[dict[str, Any]] = []
        if best_point:
            anchors.append({"role": "primary_candidate", "parameters": {k: dec_to_json(v) for k, v in best_point.items()}})
        elif feasible_candidates:
            mid = feasible_candidates[len(feasible_candidates) // 2]
            anchors.append({"role": "feasible_center_anchor", "parameters": {k: dec_to_json(v) for k, v in mid.items()}})
            if feasible_candidates[0] != mid:
                anchors.append({"role": "feasible_low_corner", "parameters": {k: dec_to_json(v) for k, v in feasible_candidates[0].items()}})
            if feasible_candidates[-1] != mid and feasible_candidates[-1] != feasible_candidates[0]:
                anchors.append({"role": "feasible_high_corner", "parameters": {k: dec_to_json(v) for k, v in feasible_candidates[-1].items()}})

        sigma_str = f"{surrogate.residual_sigma:.4f}" if surrogate.residual_sigma is not None else "实测平行重复标准差 sigma_rep"
        stop_rules = [
            f"收敛停止：相邻两轮最佳可行点响应增益小于 max(相对增益 2%~5%, 1.0 * {sigma_str}) 且位于观测边界盒内，完成确认重复后停止。",
            "停滞停止：连续 2 轮更新代理模型后无新的非支配 Pareto 改进点，停止搜索并复盘约束边界。",
            "预算/机时硬停：累计样品数、预约窗口或费用触及前瞻资源上限时立即停止，禁止无审批超支。",
            "安全/异常急停：出现设备联锁报警、互斥风险征兆、对照失效或平行样偏差超 2*sigma 时立即中止并升级人工复核。",
        ]

        pricing = schedule.price_plan(total_runs)
        return {
            "strategy_mode": strategy_mode,
            "planned_total_runs": total_runs,
            "effective_max_feasible_runs": effective_max_runs,
            "stages": stages,
            "initial_anchors": anchors,
            "stopping_criteria": stop_rules,
            "resource_projection": pricing,
            "epistemic_note": "该排程为前瞻性确定性规划方案，实际每轮补点须以真实湿实验回传测量值重新拟合后触发。",
        }
