"""Candidate plan feasibility auditor, Pareto frontier sorter, and conflict escalation synthesizer."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Mapping, Sequence

from .spec_models import (
    AxisGrid,
    BoundClause,
    CoupledInequality,
    ExclusionRule,
    ObjectiveSpec,
    ObservationPoint,
    PlanProposal,
    ResourceSchedule,
    canonical_key,
    dec_to_json,
)
from .surrogate_math import SurrogateSummary


def _dominates(cand_a: tuple[float, float], cand_b: tuple[float, float], maximize_resp: bool) -> bool:
    """Check Pareto dominance over (response, cost): better/equal on both and strictly better on >=1."""
    ra, ca = cand_a
    rb, cb = cand_b
    resp_ge = (ra >= rb - 1e-9) if maximize_resp else (ra <= rb + 1e-9)
    resp_gt = (ra > rb + 1e-9) if maximize_resp else (ra < rb - 1e-9)
    cost_le = ca <= cb + 1e-9
    cost_lt = ca < cb - 1e-9
    return resp_ge and cost_le and (resp_gt or cost_lt)


class ParetoFrontEngine:
    """Audits versioned candidate plans or grid optima, ranks Pareto frontier, and handles infeasibility."""

    def audit_candidate_plans(
        self,
        plans: Sequence[PlanProposal],
        axes: Sequence[AxisGrid],
        single_bounds: Sequence[BoundClause],
        exclusions: Sequence[ExclusionRule],
        coupled_rules: Sequence[CoupledInequality],
        schedule: ResourceSchedule,
        surrogate: SurrogateSummary,
        primary_objective: ObjectiveSpec | None,
    ) -> dict[str, Any]:
        axis_map = {canonical_key(ax.name): ax for ax in axes}
        maximize_resp = (primary_objective.direction != "minimize") if primary_objective else True

        evaluations: list[dict[str, Any]] = []
        for plan in plans:
            bound_violations: list[str] = []
            exclusion_hits: list[dict[str, Any]] = []
            coupled_violations: list[dict[str, Any]] = []
            resource_violations: list[str] = []
            readiness_warnings: list[str] = []

            # 1. Finite domain, ceilings, and step grid check
            plan_ck_map = {canonical_key(k): v for k, v in plan.parameters.items()}
            for ax in axes:
                val = plan_ck_map.get(canonical_key(ax.name))
                if val is None:
                    bound_violations.append(f"missing_parameter:{ax.name}")
                    continue
                bound_violations.extend(ax.check_value(val))
                for clause in single_bounds:
                    if canonical_key(clause.parameter) == canonical_key(ax.name):
                        if not clause.satisfied_by(val):
                            bound_violations.append(
                                f"{ax.name}={val} violates {clause.label or clause.op or 'bound'}"
                            )

            # 2. Mutual exclusions
            for rule in exclusions:
                if rule.triggered_by(plan.parameters):
                    exclusion_hits.append(
                        {
                            "rule_id": rule.rule_id,
                            "description": rule.description,
                            "downgrade_hint": rule.downgrade_hint,
                        }
                    )

            # 3. Coupled algebraic inequalities
            for cr in coupled_rules:
                ok_coupled = cr.satisfied_by(plan.parameters)
                if ok_coupled is False:
                    coupled_violations.append(
                        {"rule_id": cr.rule_id, "expression": cr.expression, "description": cr.description}
                    )

            # 4. Prospective resource/cost/hours/window arithmetic
            pricing = schedule.price_plan(plan.sample_count)
            if pricing["within_budget"] is False:
                resource_violations.append(
                    f"total_cost({pricing['total_cost']}) > budget_limit({pricing['budget_limit']})"
                )
            if pricing["within_hours"] is False:
                resource_violations.append(
                    f"total_hours({pricing['total_hours']}) > schedule_limit_hours({pricing['schedule_limit_hours']})"
                )
            if pricing["within_windows"] is False:
                resource_violations.append(
                    f"booking_windows({pricing['booking_windows']}) > max_booking_windows({pricing['max_booking_windows']})"
                )
            if pricing["within_runs"] is False:
                resource_violations.append(
                    f"sample_count({pricing['sample_count']}) > max_runs({pricing['max_runs']})"
                )

            # 5. Controls, safety prerequisites, equipment readiness
            for eq_name, eq_state in plan.equipment_status.items():
                if eq_state.lower() in ("unavailable", "offline", "broken", "maintenance", "fault"):
                    resource_violations.append(f"equipment_{eq_name}_{eq_state}")
            if not plan.controls:
                readiness_warnings.append("no_controls_specified")
            for sp in plan.safety_prerequisites:
                if any(tok in sp.lower() for tok in ("pending", "unapproved", "待", "未批")):
                    readiness_warnings.append(f"safety_prerequisite_pending:{sp}")

            # 6. Surrogate cross-check if fitted
            surr_est = surrogate.predict(plan.parameters) if surrogate.status == "fitted" else None

            # Determine feasibility class
            hard_feasible = not (bound_violations or exclusion_hits or coupled_violations or resource_violations)
            if hard_feasible:
                feas_tag = "feasible"
            elif exclusion_hits:
                feas_tag = "infeasible_mutual_exclusion"
            elif bound_violations or coupled_violations:
                feas_tag = "infeasible_hard_bound"
            else:
                feas_tag = "infeasible_resource_cap"

            # Effective response & cost for Pareto comparison
            eff_resp = (
                float(plan.expected_response)
                if plan.expected_response is not None
                else (surr_est.point_mean if surr_est is not None else None)
            )
            eff_cost = float(pricing["total_cost"]) if pricing["total_cost"] is not None else float(plan.sample_count)
            cost_per_unit = (
                round(eff_cost / eff_resp, 4) if (eff_resp is not None and abs(eff_resp) > 1e-9) else None
            )

            evaluations.append(
                {
                    "version_id": plan.version_id,
                    "label": plan.label,
                    "sample_count": plan.sample_count,
                    "parameters": {k: dec_to_json(v) for k, v in plan.parameters.items()},
                    "expected_response": dec_to_json(plan.expected_response, 4),
                    "surrogate_check": surr_est.to_dict() if surr_est is not None else None,
                    "resource_audit": pricing,
                    "feasible": hard_feasible,
                    "feasibility_class": feas_tag,
                    "bound_violations": bound_violations,
                    "exclusion_violations": exclusion_hits,
                    "coupled_violations": coupled_violations,
                    "resource_violations": resource_violations,
                    "readiness_warnings": readiness_warnings,
                    "controls_specified": list(plan.controls),
                    "safety_prerequisites": list(plan.safety_prerequisites),
                    "equipment_status": dict(plan.equipment_status),
                    "cost_per_response_unit": cost_per_unit,
                    "pareto_rank": None,
                    "pareto_status": "infeasible_excluded",
                    "dominated_by": [],
                    "_eff_resp": eff_resp,
                    "_eff_cost": eff_cost,
                }
            )

        # Pareto classification strictly among FEASIBLE plans
        feasible_idxs = [i for i, ev in enumerate(evaluations) if ev["feasible"] and ev["_eff_resp"] is not None]
        remaining = list(feasible_idxs)
        layer = 1
        while remaining:
            front: list[int] = []
            for idx_a in remaining:
                pt_a = (evaluations[idx_a]["_eff_resp"], evaluations[idx_a]["_eff_cost"])
                dom_by: list[str] = []
                for idx_b in remaining:
                    if idx_a == idx_b:
                        continue
                    pt_b = (evaluations[idx_b]["_eff_resp"], evaluations[idx_b]["_eff_cost"])
                    if _dominates(pt_b, pt_a, maximize_resp):
                        dom_by.append(evaluations[idx_b]["version_id"])
                if not dom_by:
                    front.append(idx_a)
                else:
                    evaluations[idx_a]["dominated_by"] = dom_by
            for idx_f in front:
                evaluations[idx_f]["pareto_rank"] = layer
                evaluations[idx_f]["pareto_status"] = "pareto_frontier" if layer == 1 else f"dominated_layer_{layer}"
            remaining = [i for i in remaining if i not in front]
            layer += 1

        # Handle feasible plans without expected_response
        for ev in evaluations:
            if ev["feasible"] and ev["pareto_rank"] is None:
                ev["pareto_rank"] = 1
                ev["pareto_status"] = "feasible_unscored"

        # Compute pairwise marginal trade-offs along feasible Pareto frontier (sorted by ascending cost)
        frontier_items = [ev for ev in evaluations if ev["feasible"] and ev["pareto_rank"] == 1]
        frontier_items.sort(key=lambda e: (e["_eff_cost"], -(e["_eff_resp"] or 0.0)))
        marginal_tradeoffs: list[dict[str, Any]] = []
        for lo, hi in zip(frontier_items, frontier_items[1:]):
            dc = hi["_eff_cost"] - lo["_eff_cost"]
            dr = (hi["_eff_resp"] or 0.0) - (lo["_eff_resp"] or 0.0)
            marginal_tradeoffs.append(
                {
                    "from_version": lo["version_id"],
                    "to_version": hi["version_id"],
                    "delta_cost": round(dc, 2),
                    "delta_response": round(dr, 4),
                    "marginal_cost_per_response_unit": round(dc / dr, 4) if abs(dr) > 1e-9 else None,
                    "delta_hours": round(
                        (hi["resource_audit"]["total_hours"] or 0.0) - (lo["resource_audit"]["total_hours"] or 0.0), 2
                    )
                    if (hi["resource_audit"]["total_hours"] is not None and lo["resource_audit"]["total_hours"] is not None)
                    else None,
                    "delta_windows": (
                        (hi["resource_audit"]["booking_windows"] or 0) - (lo["resource_audit"]["booking_windows"] or 0)
                    )
                    if (
                        hi["resource_audit"]["booking_windows"] is not None
                        and lo["resource_audit"]["booking_windows"] is not None
                    )
                    else None,
                }
            )

        # Recommend best cost-efficient Pareto frontier plan (prefer best cost/response among frontier)
        recommended_id: str
        recommendation_basis: str
        escalation: dict[str, Any] | None = None
        if frontier_items:
            scored_front = sorted(
                frontier_items,
                key=lambda e: (
                    len(e["readiness_warnings"]),
                    e["cost_per_response_unit"] if e["cost_per_response_unit"] is not None else float("inf"),
                    e["_eff_cost"],
                ),
            )
            winner = scored_front[0]
            recommended_id = winner["version_id"]
            recommendation_basis = (
                f"在全部硬约束、互斥规则及资源预算内可行且位于 Pareto 第 1 前沿，"
                f"单位响应成本最优（{winner['cost_per_response_unit']}），且预留预算与窗口余量支持后续确认实验。"
            )
        else:
            recommended_id = "none_feasible_require_downgrade"
            recommendation_basis = "全部候选方案均触碰硬参数边界、互斥规则或资源上限，严禁强行推荐；已触发冲突降级与人工审批流程。"
            escalation = self.synthesize_infeasible_escalation(evaluations, axes, schedule)

        # Strip private scratch fields before returning
        for ev in evaluations:
            ev.pop("_eff_resp", None)
            ev.pop("_eff_cost", None)

        return {
            "total_plans": len(evaluations),
            "feasible_plan_count": sum(1 for e in evaluations if e["feasible"]),
            "all_infeasible": len(evaluations) > 0 and all(not e["feasible"] for e in evaluations),
            "recommended_version_id": recommended_id,
            "recommendation_basis": recommendation_basis,
            "pareto_frontier_ids": [e["version_id"] for e in frontier_items],
            "marginal_tradeoffs": marginal_tradeoffs,
            "evaluations": evaluations,
            "all_infeasible_escalation": escalation,
        }

    def synthesize_infeasible_escalation(
        self,
        evaluations: Sequence[Mapping[str, Any]],
        axes: Sequence[AxisGrid],
        schedule: ResourceSchedule,
    ) -> dict[str, Any]:
        """Construct structured downgrade, minimal relaxation, and human escalation protocol."""
        relaxations: list[dict[str, Any]] = []
        for ev in evaluations:
            for v in ev.get("bound_violations", []):
                relaxations.append(
                    {
                        "source_plan": ev["version_id"],
                        "conflict": v,
                        "action": "调整候选参数回到有效安全交集内（首选降级）；若确需放宽限值须设备/材料负责人书面批准。",
                        "requires_owner_approval": True,
                    }
                )
            for ex in ev.get("exclusion_violations", []):
                relaxations.append(
                    {
                        "source_plan": ev["version_id"],
                        "conflict": f"{ex['rule_id']}: {ex['description']}",
                        "action": ex.get("downgrade_hint") or "拆解互斥因子组合，至少将其中一个参数退回安全步进档位。",
                        "requires_owner_approval": True,
                    }
                )
            for rv in ev.get("resource_violations", []):
                relaxations.append(
                    {
                        "source_plan": ev["version_id"],
                        "conflict": rv,
                        "action": "削减首轮筛查样品数以匹配预算/机时/窗口上限，或向课题负责人申请增补机时配额。",
                        "requires_owner_approval": True,
                    }
                )

        safe_downgrade: dict[str, Any] = {}
        for ax in axes:
            levels, _ = ax.discrete_levels()
            if levels:
                safe_downgrade[ax.name] = dec_to_json(levels[len(levels) // 2])

        return {
            "recommended_version_id": "none_feasible_require_downgrade",
            "status_advisory": "infeasible_escalate",
            "conflict_count": len(relaxations),
            "relaxation_options": relaxations[:10],
            "safe_downgrade_parameters": safe_downgrade,
            "human_escalation_trigger": "全部版本化方案或可行网格均违背硬约束/互斥规则/预算上限时，禁止自动裁剪或隐式覆盖，须提交课题与 EHS 负责人审批。",
            "termination_criterion": "若放宽非安全类资源约束仍无法形成可行交集，或唯一可行路径触碰材料/EHS 安全红线，则立即终止实验方案执行。",
        }

    def recommend_over_lattice(
        self,
        feasible_candidates: Sequence[Mapping[str, Decimal]],
        axes: Sequence[AxisGrid],
        observations: Sequence[ObservationPoint],
        surrogate: SurrogateSummary,
        primary_objective: ObjectiveSpec | None,
    ) -> dict[str, Any]:
        """Rank feasible grid points via surrogate or observed best or honest exploration anchors."""
        feasible_interval: dict[str, Any] = {}
        for ax in axes:
            levels, _ = ax.discrete_levels()
            if levels:
                feasible_interval[ax.name] = {
                    "min": dec_to_json(min(levels)),
                    "max": dec_to_json(max(levels)),
                    "unit": ax.unit,
                }

        if not feasible_candidates:
            return {
                "recommended_values": None,
                "recommended_values_source": "none_feasible",
                "feasible_interval": feasible_interval,
                "basis": "可行参数网格为空，无可行解；严禁强行给出推荐点，须负责人审批约束调整。",
                "extrapolation_warning": None,
            }

        maximize = (primary_objective.direction != "minimize") if primary_objective else True

        if surrogate.status == "fitted" and primary_objective is not None:
            scored: list[tuple[float, dict[str, Decimal], dict[str, Any]]] = []
            for pt in feasible_candidates:
                est = surrogate.predict(pt)
                if est is not None:
                    scored.append((est.point_mean, dict(pt), est.to_dict()))
            scored.sort(key=lambda item: item[0], reverse=maximize)
            if scored:
                top_val, top_pt, top_est = scored[0]
                runner_val = scored[1][0] if len(scored) > 1 else None
                margin = round(abs(top_val - runner_val), 4) if runner_val is not None else None
                return {
                    "objective": primary_objective.name,
                    "direction": primary_objective.direction,
                    "unit": primary_objective.unit,
                    "recommended_values": {k: dec_to_json(v) for k, v in top_pt.items()},
                    "recommended_values_source": "qr_ridge_surrogate",
                    "predicted_response": round(top_val, 4),
                    "prediction_interval_95": top_est["predicted_range_95"],
                    "in_observed_hull": top_est["in_observed_hull"],
                    "extrapolated_axes": top_est["extrapolated_axes"],
                    "runner_up_predicted_response": round(runner_val, 4) if runner_val is not None else None,
                    "predicted_margin": margin,
                    "feasible_interval": feasible_interval,
                    "basis": (
                        "基于 QR-Ridge 线性代理模型在严格可行离散网格上的前瞻预测排名（非实测最优值）。"
                        + (
                            "注意：推荐点落出历史观测边界盒，属于外推假设，须先做确认实验！"
                            if not top_est["in_observed_hull"]
                            else "推荐点位于历史观测边界盒内，仍须补做独立确认重复。"
                        )
                    ),
                }

        # Fallback 1: Best observed feasible point (no fabricated prediction!)
        if primary_objective is not None and observations:
            feas_keys = {
                tuple((k, pt[k]) for k in sorted(pt)) for pt in feasible_candidates
            }
            target_ck = canonical_key(primary_objective.name)
            obs_scored: list[tuple[float, dict[str, Decimal]]] = []
            for obs in observations:
                r_map = {canonical_key(k): float(v) for k, v in obs.responses.items()}
                if target_ck not in r_map:
                    continue
                if not all(ax.name in obs.parameters for ax in axes):
                    continue
                sig = tuple((ax.name, obs.parameters[ax.name]) for ax in sorted(axes, key=lambda a: a.name))
                if sig in feas_keys:
                    obs_scored.append((r_map[target_ck], {ax.name: obs.parameters[ax.name] for ax in axes}))
            if obs_scored:
                obs_scored.sort(key=lambda item: item[0], reverse=maximize)
                best_obs_val, best_obs_pt = obs_scored[0]
                return {
                    "objective": primary_objective.name,
                    "direction": primary_objective.direction,
                    "unit": primary_objective.unit,
                    "recommended_values": {k: dec_to_json(v) for k, v in best_obs_pt.items()},
                    "recommended_values_source": "observed_feasible_best",
                    "observed_response": round(best_obs_val, 4),
                    "feasible_interval": feasible_interval,
                    "basis": "未拟合有效代理模型，仅返回历史观测中最优的可行点，不宣称全局预测最优。",
                }

        # Fallback 2: Pure exploration anchors
        mid_pt = feasible_candidates[len(feasible_candidates) // 2]
        anchors = [{k: dec_to_json(v) for k, v in mid_pt.items()}]
        for corner in (feasible_candidates[0], feasible_candidates[-1]):
            cdict = {k: dec_to_json(v) for k, v in corner.items()}
            if cdict not in anchors:
                anchors.append(cdict)
        return {
            "objective": primary_objective.name if primary_objective else None,
            "recommended_values": None,
            "recommended_values_source": "exploration_anchors_only",
            "exploration_anchors": anchors,
            "feasible_interval": feasible_interval,
            "basis": "无可用历史观测与代理模型，仅提供可行域内中心与边界探索锚点，不伪造预测最优。",
        }
