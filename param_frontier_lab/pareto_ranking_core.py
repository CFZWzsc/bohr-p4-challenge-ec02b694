"""Ridge/OLS LOOCV surrogate modeling, multi-objective Pareto layering, and exploration-exploitation planning."""
from __future__ import annotations

import csv
import json
import math
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from .grid_domain_parser import (
    CaseIntakeBundle,
    FactorAxis,
    HistoricalTrial,
    IntakeHealth,
    ObjectiveAxis,
    ObjectiveGoal,
    ingest_case_directory,
)
from .safety_bounds_check import (
    FeasibilityTier,
    LatticeAudit,
    ProposalAudit,
    audit_candidate_plans,
    build_feasible_lattice,
)

sys.dont_write_bytecode = True

DOSSIER_BYTE_LIMIT = 6200


@dataclass(slots=True)
class SurrogateModel:
    status: str
    response_name: str
    response_unit: str
    goal: str
    feature_names: list[str]
    n_obs: int
    intercept: float = 0.0
    weights: dict[str, float] = field(default_factory=dict)
    means: dict[str, float] = field(default_factory=dict)
    scales: dict[str, float] = field(default_factory=dict)
    obs_bounds: dict[str, tuple[float, float]] = field(default_factory=dict)
    xtx_inv: list[list[float]] = field(default_factory=list)
    r2: float | None = None
    residual_std: float | None = None
    loocv_rmse: float | None = None
    fitted_rows: list[dict[str, Any]] = field(default_factory=list)

    def predict(self, point: Mapping[str, float]) -> dict[str, Any] | None:
        if self.status != "fitted" or not self.xtx_inv:
            return None
        z_vec = [1.0]
        extrapolated = False
        for fname in self.feature_names:
            if fname not in point:
                return None
            xval = float(point[fname])
            lo, hi = self.obs_bounds[fname]
            if xval < lo - 1e-9 or xval > hi + 1e-9:
                extrapolated = True
            z_vec.append((xval - self.means[fname]) / self.scales[fname])

        y_hat = self.intercept + sum(
            self.weights[fname] * z_vec[idx + 1] for idx, fname in enumerate(self.feature_names)
        )
        lev = 0.0
        dim = len(z_vec)
        for i in range(dim):
            row_sum = sum(self.xtx_inv[i][j] * z_vec[j] for j in range(dim))
            lev += z_vec[i] * row_sum
        lev = max(0.0, lev)
        s_res = self.residual_std if (self.residual_std is not None and self.residual_std > 0) else 0.0
        pred_se = s_res * math.sqrt(1.0 + lev)
        margin = 1.96 * pred_se
        return {
            "predicted": round(y_hat, 4),
            "pred_se": round(pred_se, 4),
            "ci95_low": round(y_hat - margin, 4),
            "ci95_high": round(y_hat + margin, 4),
            "leverage": round(lev, 4),
            "extrapolated": extrapolated,
        }

    def summary_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "response_name": self.response_name,
            "response_unit": self.response_unit,
            "goal": self.goal,
            "n_obs": self.n_obs,
            "feature_names": list(self.feature_names),
            "standardized_intercept": round(self.intercept, 4),
            "standardized_weights": {k: round(v, 4) for k, v in self.weights.items()},
            "r2": round(self.r2, 4) if self.r2 is not None else None,
            "residual_std": round(self.residual_std, 4) if self.residual_std is not None else None,
            "loocv_rmse": round(self.loocv_rmse, 4) if self.loocv_rmse is not None else None,
            "basis_note": "Linear Ridge surrogate (lambda=1e-3); prospective model only, not a mechanistic proof or wet-lab measurement.",
        }


def _invert_matrix_gauss_jordan(matrix: list[list[float]]) -> list[list[float]] | None:
    dim = len(matrix)
    aug = [list(matrix[r]) + [1.0 if r == c else 0.0 for c in range(dim)] for r in range(dim)]
    for col in range(dim):
        pivot_row = max(range(col, dim), key=lambda r: abs(aug[r][col]))
        pivot_val = aug[pivot_row][col]
        if abs(pivot_val) < 1e-12:
            return None
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]
        inv_p = 1.0 / aug[col][col]
        aug[col] = [val * inv_p for val in aug[col]]
        for r in range(dim):
            if r == col:
                continue
            factor = aug[r][col]
            if abs(factor) > 1e-15:
                aug[r] = [aug[r][j] - factor * aug[col][j] for j in range(2 * dim)]
    return [row[dim:] for row in aug]


def fit_ridge_surrogate(
    axes: Sequence[FactorAxis],
    trials: Sequence[HistoricalTrial],
    objectives: Sequence[ObjectiveAxis],
    ridge_lambda: float = 1e-3,
) -> SurrogateModel:
    if not objectives:
        return SurrogateModel(
            status="no_objective_declared",
            response_name="",
            response_unit="",
            goal="maximize",
            feature_names=[a.name for a in axes],
            n_obs=len(trials),
        )

    primary = objectives[0]
    usable = [
        tr
        for tr in trials
        if primary.name in tr.responses and all(a.name in tr.factors for a in axes)
    ]
    fnames = [a.name for a in axes]
    if len(usable) < 3 or not fnames:
        return SurrogateModel(
            status="insufficient_observations",
            response_name=primary.name,
            response_unit=primary.unit,
            goal=primary.goal.value,
            feature_names=fnames,
            n_obs=len(usable),
        )

    means: dict[str, float] = {}
    scales: dict[str, float] = {}
    obs_bounds: dict[str, tuple[float, float]] = {}
    for fn in fnames:
        col = [tr.factors[fn] for tr in usable]
        mu = statistics.fmean(col)
        sd = statistics.pstdev(col)
        means[fn] = mu
        scales[fn] = sd if sd > 1e-9 else 1.0
        obs_bounds[fn] = (min(col), max(col))

    z_rows: list[list[float]] = []
    y_vals: list[float] = []
    for tr in usable:
        z_rows.append([1.0] + [(tr.factors[fn] - means[fn]) / scales[fn] for fn in fnames])
        y_vals.append(tr.responses[primary.name])

    dim = len(fnames) + 1
    xtx = [[0.0] * dim for _ in range(dim)]
    xty = [0.0] * dim
    for z, y in zip(z_rows, y_vals):
        for i in range(dim):
            xty[i] += z[i] * y
            for j in range(dim):
                xtx[i][j] += z[i] * z[j]
    for d in range(1, dim):
        xtx[d][d] += ridge_lambda

    inv = _invert_matrix_gauss_jordan(xtx)
    if inv is None:
        return SurrogateModel(
            status="singular_design_matrix",
            response_name=primary.name,
            response_unit=primary.unit,
            goal=primary.goal.value,
            feature_names=fnames,
            n_obs=len(usable),
        )

    beta = [sum(inv[i][j] * xty[j] for j in range(dim)) for i in range(dim)]
    y_mean = statistics.fmean(y_vals)
    ss_tot = sum((y - y_mean) ** 2 for y in y_vals)

    residuals: list[float] = []
    loo_sq_errs: list[float] = []
    fitted_rows: list[dict[str, Any]] = []
    for tr, z, y in zip(usable, z_rows, y_vals):
        pred = sum(beta[j] * z[j] for j in range(dim))
        err = y - pred
        residuals.append(err)
        h_ii = sum(z[i] * sum(inv[i][j] * z[j] for j in range(dim)) for i in range(dim))
        denom = max(0.05, 1.0 - h_ii)
        loo_sq_errs.append((err / denom) ** 2)
        fitted_rows.append(
            {
                "trial_id": tr.trial_id,
                **tr.factors,
                f"observed_{primary.name}": round(y, 4),
                f"predicted_{primary.name}": round(pred, 4),
                "residual": round(err, 4),
                "origin": tr.origin,
            }
        )

    ss_res = sum(e * e for e in residuals)
    dof = max(1, len(usable) - dim)
    res_std = math.sqrt(ss_res / dof)
    r2 = (1.0 - ss_res / ss_tot) if ss_tot > 1e-12 else 0.0
    loocv = math.sqrt(sum(loo_sq_errs) / len(loo_sq_errs))

    return SurrogateModel(
        status="fitted",
        response_name=primary.name,
        response_unit=primary.unit,
        goal=primary.goal.value,
        feature_names=fnames,
        n_obs=len(usable),
        intercept=beta[0],
        weights={fn: beta[idx + 1] for idx, fn in enumerate(fnames)},
        means=means,
        scales=scales,
        obs_bounds=obs_bounds,
        xtx_inv=inv,
        r2=r2,
        residual_std=res_std,
        loocv_rmse=loocv,
        fitted_rows=fitted_rows,
    )


def assign_pareto_layers(audits: list[ProposalAudit]) -> list[ProposalAudit]:
    """Assign NSGA-style Pareto dominance layers across feasible/conditional candidate plans."""
    eligible = [item for item in audits if item.verdict != FeasibilityTier.INFEASIBLE]
    for item in audits:
        if item.verdict == FeasibilityTier.INFEASIBLE:
            item.pareto_layer = -1
            item.pareto_status = "infeasible_excluded"

    def _dominates(cand_q: ProposalAudit, cand_p: ProposalAudit) -> bool:
        q_resp = cand_q.expected_response if cand_q.expected_response is not None else 0.0
        p_resp = cand_p.expected_response if cand_p.expected_response is not None else 0.0
        no_worse = (
            cand_q.total_cost <= cand_p.total_cost + 1e-6
            and cand_q.booking_windows <= cand_p.booking_windows
            and q_resp >= p_resp - 1e-6
        )
        strictly_better = (
            cand_q.total_cost < cand_p.total_cost - 1e-6
            or cand_q.booking_windows < cand_p.booking_windows
            or q_resp > p_resp + 1e-6
        )
        return no_worse and strictly_better

    remaining = list(eligible)
    layer = 0
    while remaining:
        front = [
            p
            for p in remaining
            if not any(_dominates(q, p) for q in remaining if q.version_id != p.version_id)
        ]
        if not front:
            front = list(remaining)
        front_ids = {p.version_id for p in front}
        for p in front:
            p.pareto_layer = layer
            p.pareto_status = "pareto_frontier_feasible" if layer == 0 else f"dominated_layer_{layer}"
        remaining = [p for p in remaining if p.version_id not in front_ids]
        layer += 1
    return audits


def _normalized_min_dist(point: Mapping[str, float], trials: Sequence[HistoricalTrial], axes: Sequence[FactorAxis]) -> float:
    if not trials:
        return 1.0
    spans = {
        a.name: max(1e-6, (a.effective_max - a.effective_min))
        if (a.effective_min is not None and a.effective_max is not None)
        else 1.0
        for a in axes
    }
    best = float("inf")
    for tr in trials:
        sq = 0.0
        cnt = 0
        for a in axes:
            if a.name in point and a.name in tr.factors:
                sq += ((point[a.name] - tr.factors[a.name]) / spans[a.name]) ** 2
                cnt += 1
        if cnt > 0:
            best = min(best, math.sqrt(sq / cnt))
    return 1.0 if not math.isfinite(best) else round(best, 4)


def plan_exploration_exploitation(
    bundle: CaseIntakeBundle,
    lattice: LatticeAudit,
    surrogate: SurrogateModel,
    audits: Sequence[ProposalAudit],
) -> dict[str, Any]:
    all_plans_infeasible = bool(audits) and all(a.verdict == FeasibilityTier.INFEASIBLE for a in audits)
    lattice_empty = bool(bundle.axes) and lattice.feasible_count == 0
    infeasible_mode = all_plans_infeasible or (not audits and lattice_empty)

    frontier_plan = next((a for a in audits if a.pareto_layer == 0), None)
    if infeasible_mode:
        rec_version = "none_feasible_require_downgrade"
        basis = "conflict_escalation_no_feasible_plan"
    elif frontier_plan is not None:
        rec_version = frontier_plan.version_id
        basis = "surrogate_and_pareto_verified_plan" if surrogate.status == "fitted" else "pareto_verified_plan"
    elif surrogate.status == "fitted" and lattice.feasible_points:
        rec_version = "lattice_surrogate_optimum"
        basis = "surrogate_predicted_optimum"
    elif bundle.trials and lattice.feasible_points:
        rec_version = "observed_feasible_best"
        basis = "observed_feasible_best"
    else:
        rec_version = "exploration_anchor_batch"
        basis = "exploration_anchor"

    exploitation_top: list[dict[str, Any]] = []
    exploration_top: list[dict[str, Any]] = []
    direction_sign = -1.0 if surrogate.goal == ObjectiveGoal.MINIMIZE.value else 1.0

    if lattice.feasible_points:
        scored: list[dict[str, Any]] = []
        for pt in lattice.feasible_points:
            dist = _normalized_min_dist(pt, bundle.trials, bundle.axes)
            pred_info = surrogate.predict(pt) if surrogate.status == "fitted" else None
            if pred_info is not None:
                util = direction_sign * pred_info["predicted"]
                ucb = util + 0.75 * pred_info["pred_se"]
                scored.append({"point": pt, "utility": util, "ucb": ucb, "min_dist": dist, **pred_info})
            else:
                scored.append({"point": pt, "utility": 0.0, "ucb": dist, "min_dist": dist, "predicted": None, "pred_se": None, "extrapolated": None})

        if surrogate.status == "fitted":
            # Prefer interpolated (non-extrapolated) feasible points for exploitation; UCB + maximin for exploration
            scored_exp = sorted(scored, key=lambda r: (bool(r["extrapolated"]), -r["utility"], r["min_dist"]))
            exploitation_top = [
                {
                    "parameters": r["point"],
                    "predicted": r["predicted"],
                    "ci95": [r["ci95_low"], r["ci95_high"]],
                    "extrapolated": r["extrapolated"],
                    "min_dist_from_obs": r["min_dist"],
                }
                for r in scored_exp[:3]
            ]
            scored_ucb = sorted(scored, key=lambda r: (-r["ucb"], -r["min_dist"]))
            exploration_top = [
                {
                    "parameters": r["point"],
                    "ucb_score": round(r["ucb"], 4),
                    "predicted": r["predicted"],
                    "pred_se": r["pred_se"],
                    "extrapolated": r["extrapolated"],
                    "min_dist_from_obs": r["min_dist"],
                }
                for r in scored_ucb[:3]
            ]
        else:
            scored_dist = sorted(scored, key=lambda r: -r["min_dist"])
            exploration_top = [
                {"parameters": r["point"], "min_dist_from_obs": r["min_dist"]}
                for r in scored_dist[:3]
            ]

    tariff = bundle.tariff
    total_slots = tariff.max_booking_windows or 2
    stage1_slots = 1
    stage2_slots = max(1, total_slots - stage1_slots)

    return {
        "all_candidates_infeasible": infeasible_mode,
        "recommended_version_id": rec_version,
        "recommendation_basis": basis,
        "search_paradigm": "Two-stage constrained sequential acquisition balancing exploitation (Pareto/surrogate optimum) with exploration (UCB + maximin interior points)",
        "stages": [
            {
                "stage": "Stage_1_Anchor_and_Controls",
                "allocation_slots": stage1_slots,
                "goal": "Execute blank + reference standards + center-point stability replicate and 1 safe-interior exploration anchor to quantify pure experimental error sigma_e.",
            },
            {
                "stage": "Stage_2_Bounded_UCB_Infill",
                "allocation_slots": stage2_slots,
                "goal": "Acquire bounded feasible lattice points maximizing UCB = mu + beta*sigma (beta decaying 0.75 -> 0.25) strictly inside coupled safety, mutex, and budget ceilings, followed by a confirmation replicate.",
            },
        ],
        "exploitation_candidates": exploitation_top,
        "exploration_candidates": exploration_top,
        "stopping_criteria": [
            "Halt adaptive infill when relative response improvement stays below 2.0% across 2 consecutive batches.",
            "Halt when 95% surrogate prediction half-width drops below 1.5x Stage-1 pure replicate standard deviation sigma_e.",
            f"Hard resource cap: budget <= {tariff.budget_limit} {tariff.currency}, booking_windows <= {tariff.max_booking_windows}, schedule <= {tariff.schedule_limit_hours} h.",
            "Immediate conflict escalation/termination if all candidates breach hard constraints -> emit none_feasible_require_downgrade.",
        ],
    }


def prerender_companions(
    bundle: CaseIntakeBundle,
    audits: Sequence[ProposalAudit],
    surrogate: SurrogateModel,
    search_plan: Mapping[str, Any],
    output_dir: Path,
) -> list[str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []

    table_path = output_dir / "pareto-frontier-table.csv"
    with table_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "version_id",
                "label",
                "verdict",
                "pareto_layer",
                "pareto_status",
                "sample_count",
                "machine_hours",
                "instrument_cost",
                "reagent_cost",
                "consumable_cost",
                "setup_fee",
                "total_cost",
                "currency",
                "booking_windows",
                "expected_response",
                "marginal_cost_per_response",
                "hard_violations",
                "pending_gates",
            ]
        )
        for item in audits:
            writer.writerow(
                [
                    item.version_id,
                    item.label,
                    item.verdict.value,
                    item.pareto_layer,
                    item.pareto_status,
                    item.sample_count,
                    item.machine_hours,
                    item.instrument_cost,
                    item.reagent_cost,
                    item.consumable_cost,
                    item.setup_fee,
                    item.total_cost,
                    bundle.tariff.currency,
                    item.booking_windows,
                    item.expected_response,
                    item.marginal_cost_per_response,
                    " | ".join(item.hard_violations) or "none",
                    " | ".join(item.pending_gates) or "none",
                ]
            )
    written.append(table_path.name)

    sched_path = output_dir / "search-trajectory-plan.json"
    sched_path.write_text(
        json.dumps(
            {
                "case_id": bundle.case_id,
                "surrogate": surrogate.summary_dict(),
                "search_plan": dict(search_plan),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    written.append(sched_path.name)

    if surrogate.fitted_rows or bundle.trials:
        obs_path = output_dir / "observations-ledger.csv"
        rows = surrogate.fitted_rows if surrogate.fitted_rows else [
            {"trial_id": t.trial_id, **t.factors, **t.responses, "origin": t.origin} for t in bundle.trials
        ]
        headers = list(rows[0].keys())
        with obs_path.open("w", encoding="utf-8", newline="") as fh:
            dwriter = csv.DictWriter(fh, fieldnames=headers)
            dwriter.writeheader()
            for r in rows:
                dwriter.writerow(r)
        written.append(obs_path.name)

    return written


def compose_frontier_dossier(
    bundle: CaseIntakeBundle,
    lattice: LatticeAudit,
    audits: Sequence[ProposalAudit],
    surrogate: SurrogateModel,
    search_plan: Mapping[str, Any],
) -> str:
    tariff = bundle.tariff
    contract_json = json.dumps(bundle.output_contract, ensure_ascii=False, separators=(",", ":")) if bundle.output_contract else "{}"
    per_sample = round(
        tariff.instrument_rate_per_hour * tariff.hours_per_sample
        + tariff.reagent_gas_per_sample
        + tariff.consumable_per_sample,
        2,
    )
    all_inf = bool(search_plan.get("all_candidates_infeasible"))

    lines: list[str] = [
        f"# ParamFrontierLab Dossier — `{bundle.case_id}`",
        "",
        f"- **Health**: `{bundle.health.value}` | **All-Infeasible**: `{all_inf}` | **Sources**: {', '.join(bundle.source_files) or 'none'} (full text: `/app/work/source_corpus.md`).",
        "- **Prospective Guard**: Planning-only. NEVER claim completed wet-lab runs, measured future responses, binding supplier quotes, or granted EHS/IRB approvals.",
        "- **Direct Turn Rule**: Do NOT run `python3 -c`, `ls`, or `cat`. Write `/app/output/optimization-protocol-report.md` and `/app/output/result.json` (`<= 22,528 B`) once each, then run `verify --autofix`.",
        "",
        "## 1. Verbatim `output_contract` (`/input/case.json`)",
        f"`{contract_json}`",
        "",
        "## 2. Task Scope",
        bundle.task_summary[:240] or "(Refer to /input/case.json and mounted materials.)",
        "",
        "## 3. Finite Axes, Coupled Rules & Lattice Audit",
        f"- Lattice feasible points: `{lattice.feasible_count}/{lattice.evaluated_size}` (cartesian=`{lattice.total_cartesian_size}`, truncated=`{lattice.truncated}`, pruned=`{json.dumps(lattice.pruned_by_rule)}`).",
    ]
    if bundle.axes:
        lines.extend(["| Axis | Unit | Safe [lo, hi] | Step | Basis |", "|---|---|---|---|---|"])
        for ax in bundle.axes[:8]:
            lines.append(f"| `{ax.name}` | {ax.unit or '-'} | [{ax.effective_min}, {ax.effective_max}] | {ax.step_size or '-'} | {ax.basis[:44] or '-'} |")
    for cr in bundle.coupled_rules[:4]:
        lines.append(f"- Coupled `{cr.rule_id}`: `{cr.expression}` — {cr.description[:105]}")
    for mx in bundle.mutex_rules[:4]:
        lines.append(f"- Mutex `{mx.rule_id}`: {mx.description[:105]}")

    surr_sum = surrogate.summary_dict()
    lines.extend(
        [
            "",
            "## 4. Surrogate Diagnostics & Exploration-Exploitation Anchors",
            f"- Surrogate: status=`{surr_sum['status']}`, target=`{surr_sum['response_name']}` ({surr_sum['goal']}), n=`{surr_sum['n_obs']}`, intercept=`{surr_sum['standardized_intercept']}`, weights=`{json.dumps(surr_sum['standardized_weights'], ensure_ascii=False)}`, R2=`{surr_sum['r2']}`, residual_std=`{surr_sum['residual_std']}`, LOOCV_RMSE=`{surr_sum['loocv_rmse']}`.",
        ]
    )
    if search_plan.get("exploitation_candidates"):
        lines.append(f"- Exploitation (in-hull feasible) top: `{json.dumps(search_plan['exploitation_candidates'][0], ensure_ascii=False)}`")
    if search_plan.get("exploration_candidates"):
        lines.append(f"- Exploration (UCB/maximin) top: `{json.dumps(search_plan['exploration_candidates'][0], ensure_ascii=False)}`")
    if surrogate.status == "fitted" and audits:
        cand_preds = {}
        for a in audits:
            num_p = {k: float(v) for k, v in a.parameters.items() if isinstance(v, (int, float))}
            pr = surrogate.predict(num_p)
            if pr:
                cand_preds[a.version_id] = {"pred": pr["predicted"], "ci95": [pr["ci95_low"], pr["ci95_high"]], "extrap": pr["extrapolated"]}
        if cand_preds:
            lines.append(f"- Surrogate predictions at candidate plans: `{json.dumps(cand_preds, ensure_ascii=False)}`")

    lines.extend(
        [
            "",
            "## 5. Exact Decimal Candidate Audit & Pareto Layers",
            f"- Tariff: `{tariff.currency}` | Budget `<= {tariff.budget_limit}` | Schedule `<= {tariff.schedule_limit_hours} h` | Windows `<= {tariff.max_booking_windows}` (`{tariff.samples_per_window}`/slot) | Unit `{per_sample}`/sample + Setup `{tariff.setup_fee}`.",
        ]
    )
    if audits:
        lines.extend(
            [
                "| Version | N | Hrs | Instr | Reag | Cons | Setup | Total | Slots | Pareto | MC/Resp | Verdict |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|",
            ]
        )
        for a in audits:
            lines.append(
                f"| `{a.version_id}` | {a.sample_count} | {a.machine_hours} | {a.instrument_cost} | {a.reagent_cost} | {a.consumable_cost} | {a.setup_fee} | {a.total_cost} {tariff.currency} | {a.booking_windows} | `{a.pareto_status}` | {a.marginal_cost_per_response if a.marginal_cost_per_response is not None else '-'} | `{a.verdict.value}` |"
            )
        for a in audits:
            hv = "; ".join(a.hard_violations) or "none"
            pg = "; ".join(a.pending_gates) or "none"
            lines.append(f"- `{a.version_id}` (`{json.dumps(a.parameters, ensure_ascii=False)}`): hard=[{hv}] | pending=[{pg}]")
    if all_inf:
        lines.append(
            "- **ALL-INFEASIBLE ESCALATION**: Set `recommended_version_id: \"none_feasible_require_downgrade\"` and `status: \"infeasible_escalate\"` with explicit relaxation, downgrade, escalation, and termination rules."
        )

    closing = [
        "",
        "## 7. Action Sequence",
        "1. Companions pre-rendered in `/app/output/`: `pareto-frontier-table.csv`, `search-trajectory-plan.json` (plus `observations-ledger.csv` if trials exist).",
        "2. Write `/app/output/optimization-protocol-report.md` and `/app/output/result.json` (100% `output_contract` keys, `<= 22,528 B`, verbatim quotes, `sources`, `uncertainties`, `confirmation_items`, `change_records`).",
        "3. Run `python3 -B /skills/weekly-skill/bin/frontier_lab_cli.py verify --input /input --work /app/work --output /app/output --autofix`.",
    ]
    closing_bytes = len(("\n".join(closing) + "\n").encode("utf-8"))

    lines.extend(["", "## 6. Copy-Ready Verbatim Quotes"])
    for q in bundle.quote_bank[:8]:
        entry = f"- `[{q.source} | {q.location}]` \"{q.quote}\""
        if len(("\n".join(lines + [entry]) + "\n").encode("utf-8")) + closing_bytes <= DOSSIER_BYTE_LIMIT:
            lines.append(entry)
        else:
            break
    lines.extend(closing)

    rendered = "\n".join(lines) + "\n"
    raw = rendered.encode("utf-8")
    if len(raw) > DOSSIER_BYTE_LIMIT:
        tail_txt = "\n" + "\n".join(closing) + "\n"
        keep = DOSSIER_BYTE_LIMIT - len(tail_txt.encode("utf-8")) - 24
        rendered = raw[: max(600, keep)].decode("utf-8", errors="ignore").rstrip() + tail_txt
    return rendered


def run_prepare_pipeline(input_target: Path, work_dir: Path, output_dir: Path | None = None) -> dict[str, Any]:
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    bundle = ingest_case_directory(input_target)
    lattice = build_feasible_lattice(bundle)
    audits = assign_pareto_layers(audit_candidate_plans(bundle))
    surrogate = fit_ridge_surrogate(bundle.axes, bundle.trials, bundle.objectives)
    search_plan = plan_exploration_exploitation(bundle, lattice, surrogate, audits)

    snapshot: dict[str, Any] = {
        **bundle.to_serializable(),
        "lattice_audit": lattice.summary_dict(),
        "proposal_audits": [a.to_dict() for a in audits],
        "surrogate_summary": surrogate.summary_dict(),
        "search_plan": search_plan,
    }
    (work_dir / "intake_snapshot.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    dossier_txt = compose_frontier_dossier(bundle, lattice, audits, surrogate, search_plan)
    (work_dir / "frontier_dossier.md").write_text(dossier_txt, encoding="utf-8", newline="\n")

    corpus_sections = [
        f"## Source: `{rel}`\n\n{txt.strip()}\n"
        for rel, txt in sorted(bundle.file_texts.items())
        if rel != "case.json" and not rel.lower().endswith((".csv", ".tsv")) and txt.strip()
    ]
    if corpus_sections:
        (work_dir / "source_corpus.md").write_text("\n".join(corpus_sections), encoding="utf-8", newline="\n")

    companions: list[str] = []
    if output_dir is not None and bundle.health == IntakeHealth.HEALTHY:
        companions = prerender_companions(bundle, audits, surrogate, search_plan, Path(output_dir))
    snapshot["prerendered_companions"] = companions
    return snapshot
