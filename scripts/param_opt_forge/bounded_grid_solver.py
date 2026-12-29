"""Exact Decimal finite-domain evaluator, admissible grid enumerator, remediation & Pareto solver."""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Callable

from .bundle_reader import (
    CandidatePlanSpec,
    ExclusionPredicate,
    ExclusionRule,
    IngestedBundle,
    LineItemRate,
    ParameterAxis,
    ResourceRateCard,
    parse_decimal,
    truncate_word_safe,
)

TWO_PLACES = Decimal("0.01")
FOUR_PLACES = Decimal("0.0001")
EXACT_ENUM_CAP = 200_000

BLOCKED_EQUIP_STATES = frozenset(
    {
        "offline",
        "unavailable",
        "fault",
        "faulty",
        "broken",
        "maintenance",
        "under_maintenance",
        "awaiting_calibration",
        "uncalibrated",
        "out_of_service",
        "blocked",
        "decommissioned",
        "down",
    }
)


def quant2(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def fmt_dec(val: Decimal | None) -> str:
    if val is None:
        return "null"
    norm = val.normalize()
    text = format(norm, "f")
    return text if text != "-0" else "0"


def _dec_to_json_num(val: Any) -> Any:
    if isinstance(val, Decimal):
        txt = fmt_dec(val)
        return float(txt) if "." in txt else int(txt)
    return val


def _cmp_ge(a: Decimal, b: Decimal) -> bool:
    return a >= b


def _cmp_gt(a: Decimal, b: Decimal) -> bool:
    return a > b


def _cmp_le(a: Decimal, b: Decimal) -> bool:
    return a <= b


def _cmp_lt(a: Decimal, b: Decimal) -> bool:
    return a < b


def _cmp_eq(a: Decimal, b: Decimal) -> bool:
    return a == b


def _cmp_ne(a: Decimal, b: Decimal) -> bool:
    return a != b


NUMERIC_COMPARATORS: dict[str, Callable[[Decimal, Decimal], bool]] = {
    ">=": _cmp_ge,
    "ge": _cmp_ge,
    "gte": _cmp_ge,
    ">": _cmp_gt,
    "gt": _cmp_gt,
    "<=": _cmp_le,
    "le": _cmp_le,
    "lte": _cmp_le,
    "<": _cmp_lt,
    "lt": _cmp_lt,
    "==": _cmp_eq,
    "=": _cmp_eq,
    "eq": _cmp_eq,
    "!=": _cmp_ne,
    "ne": _cmp_ne,
    "neq": _cmp_ne,
}


@dataclass(frozen=True)
class ConstraintFault:
    code: str
    category: str
    target: str
    severity: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "category": self.category,
            "target": self.target,
            "severity": self.severity,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class GridCardinality:
    nominal_unclamped_grid_points: int
    raw_grid_points: int
    excluded_by_mutual_exclusion: int
    admissible_grid_points: int
    axis_cardinalities: dict[str, int]
    per_rule_exclusions: dict[str, int]
    enumeration_mode: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "nominal_unclamped_grid_points": self.nominal_unclamped_grid_points,
            "raw_grid_points": self.raw_grid_points,
            "excluded_by_mutual_exclusion": self.excluded_by_mutual_exclusion,
            "admissible_grid_points": self.admissible_grid_points,
            "axis_cardinalities": dict(self.axis_cardinalities),
            "per_rule_exclusions": dict(self.per_rule_exclusions),
            "enumeration_mode": self.enumeration_mode,
        }


@dataclass(frozen=True)
class ResourceLedger:
    currency: str
    sample_count: int
    booking_windows: int
    total_hours: Decimal
    instrument_cost: Decimal
    window_booking_cost: Decimal
    reagent_cost: Decimal
    consumable_cost: Decimal
    analysis_cost: Decimal
    setup_cost: Decimal
    line_items_cost: Decimal
    tier_discount: Decimal
    total_cost: Decimal
    budget_limit: Decimal | None
    schedule_limit_hours: Decimal | None
    max_booking_windows: int | None
    budget_utilization_pct: Decimal | None
    line_item_breakdown: tuple[dict[str, str], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "currency": self.currency,
            "sample_count": self.sample_count,
            "booking_windows": self.booking_windows,
            "total_hours": fmt_dec(self.total_hours),
            "instrument_cost": fmt_dec(self.instrument_cost),
            "window_booking_cost": fmt_dec(self.window_booking_cost),
            "reagent_cost": fmt_dec(self.reagent_cost),
            "consumable_cost": fmt_dec(self.consumable_cost),
            "analysis_cost": fmt_dec(self.analysis_cost),
            "setup_cost": fmt_dec(self.setup_cost),
            "line_items_cost": fmt_dec(self.line_items_cost),
            "tier_discount": fmt_dec(self.tier_discount),
            "total_cost": fmt_dec(self.total_cost),
            "budget_limit": fmt_dec(self.budget_limit),
            "schedule_limit_hours": fmt_dec(self.schedule_limit_hours),
            "max_booking_windows": self.max_booking_windows,
            "budget_utilization_pct": fmt_dec(self.budget_utilization_pct),
            "line_item_breakdown": list(self.line_item_breakdown),
        }


@dataclass(frozen=True)
class PlanRemediationRoute:
    version_id: str
    remediated_parameters: dict[str, Any]
    parameter_adjustments: tuple[str, ...]
    equipment_actions: tuple[str, ...]
    projected_sample_count: int
    projected_windows: int
    projected_hours: Decimal
    projected_cost: Decimal
    cost_delta: Decimal
    hours_delta: Decimal
    windows_delta: int
    resolves_all_hard_faults: bool
    confirmation_owner: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "version_id": self.version_id,
            "remediated_parameters": dict(self.remediated_parameters),
            "parameter_adjustments": list(self.parameter_adjustments),
            "equipment_actions": list(self.equipment_actions),
            "projected_sample_count": self.projected_sample_count,
            "projected_windows": self.projected_windows,
            "projected_hours": fmt_dec(self.projected_hours),
            "projected_cost": fmt_dec(self.projected_cost),
            "cost_delta": fmt_dec(self.cost_delta),
            "hours_delta": fmt_dec(self.hours_delta),
            "windows_delta": self.windows_delta,
            "resolves_all_hard_faults": self.resolves_all_hard_faults,
            "confirmation_owner": self.confirmation_owner,
        }


@dataclass(frozen=True)
class PlanVerdict:
    version_id: str
    label: str
    feasible: bool
    hard_faults: tuple[ConstraintFault, ...]
    distinct_violated_parameters: tuple[str, ...]
    advisory_notes: tuple[str, ...]
    ledger: ResourceLedger
    parameters: dict[str, Any]
    source_prior_score: Decimal | None
    cost_per_prior_unit: Decimal | None
    min_ceiling_headroom: Decimal | None
    axis_margins: dict[str, str]
    pareto_tier: str
    controls_count: int
    safety_prerequisites_count: int
    blocked_equipment: tuple[str, ...]
    remediation_route: PlanRemediationRoute | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "version_id": self.version_id,
            "label": self.label,
            "feasible": self.feasible,
            "hard_violation_count": len(self.hard_faults),
            "distinct_violated_parameter_count": len(self.distinct_violated_parameters),
            "distinct_violated_parameters": list(self.distinct_violated_parameters),
            "hard_violations": [f.to_dict() for f in self.hard_faults],
            "advisory_notes": list(self.advisory_notes),
            "parameters": dict(self.parameters),
            "resource_ledger": self.ledger.to_dict(),
            "pareto_tier": self.pareto_tier,
            "min_ceiling_headroom": fmt_dec(self.min_ceiling_headroom),
            "axis_headroom_ratios": dict(self.axis_margins),
            "controls_count": self.controls_count,
            "safety_prerequisites_count": self.safety_prerequisites_count,
            "blocked_equipment": list(self.blocked_equipment),
        }
        if self.source_prior_score is not None:
            out["input_prior_response_score"] = fmt_dec(self.source_prior_score)
            out["score_provenance"] = "input_case_prior_estimate_not_wet_lab_measurement"
            out["cost_per_prior_unit"] = fmt_dec(self.cost_per_prior_unit)
        if self.remediation_route is not None:
            out["remediation_route"] = self.remediation_route.to_dict()
        return out


@dataclass(frozen=True)
class RevisionDelta:
    from_version: str
    to_version: str
    parameter_changes: dict[str, dict[str, Any]]
    sample_count_delta: int
    booking_windows_delta: int
    hours_delta: Decimal
    cost_delta: Decimal
    resolved_fault_codes: tuple[str, ...]
    introduced_fault_codes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "from_version": self.from_version,
            "to_version": self.to_version,
            "parameter_changes": self.parameter_changes,
            "sample_count_delta": self.sample_count_delta,
            "booking_windows_delta": self.booking_windows_delta,
            "hours_delta": fmt_dec(self.hours_delta),
            "cost_delta": fmt_dec(self.cost_delta),
            "resolved_fault_codes": list(self.resolved_fault_codes),
            "introduced_fault_codes": list(self.introduced_fault_codes),
        }


@dataclass(frozen=True)
class SolverOutcome:
    recommended_version_id: str
    case_status: str
    feasible_version_ids: tuple[str, ...]
    verdicts: tuple[PlanVerdict, ...]
    revision_diffs: tuple[RevisionDelta, ...]
    pareto_frontier_ids: tuple[str, ...]
    grid_cardinality: GridCardinality
    remediation_routes: tuple[PlanRemediationRoute, ...]
    sensitivity_profiles: tuple[dict[str, Any], ...]
    sequential_search_plan: dict[str, Any]
    downgrade_projection: dict[str, Any] | None

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "recommended_version_id": self.recommended_version_id,
            "case_status": self.case_status,
            "feasible_version_ids": list(self.feasible_version_ids),
            "pareto_frontier_ids": list(self.pareto_frontier_ids),
            "grid_cardinality": self.grid_cardinality.to_dict(),
            "verdicts": [v.to_dict() for v in self.verdicts],
            "revision_diffs": [d.to_dict() for d in self.revision_diffs],
            "remediation_routes": [r.to_dict() for r in self.remediation_routes],
            "sensitivity_profiles": list(self.sensitivity_profiles),
            "sequential_search_plan": self.sequential_search_plan,
            "downgrade_projection": self.downgrade_projection,
        }


class BoundedGridSolver:
    """Evaluates versioned candidate plans over finite discrete grids & resource contracts."""

    def __init__(self, bundle: IngestedBundle) -> None:
        self.bundle = bundle
        self.axes_by_name: dict[str, ParameterAxis] = {ax.name: ax for ax in bundle.axes}

    @staticmethod
    def _axis_discrete_points(ax: ParameterAxis, apply_ceilings: bool = True) -> list[Any]:
        if ax.allowed_values:
            return list(ax.allowed_values)
        lo = ax.effective_floor()[0] if apply_ceilings else ax.min_val
        hi = ax.effective_ceiling()[0] if apply_ceilings else ax.max_val
        if lo is None or hi is None or hi < lo:
            return []
        step = ax.step_size
        if step is None or step <= Decimal("0"):
            return [lo] if lo == hi else [lo, hi]
        base = ax.min_val if ax.min_val is not None else lo
        pts: list[Decimal] = []
        # Find first grid-aligned point >= lo
        diff = lo - base
        if diff <= Decimal("0"):
            start = base
        else:
            k_start = int((diff / step).to_integral_value(rounding="ROUND_CEILING"))
            start = base + Decimal(k_start) * step
        cur = start
        guard = 0
        while cur <= hi and guard < 10000:
            pts.append(cur)
            cur += step
            guard += 1
        return pts

    def _eval_predicate(self, pred: ExclusionPredicate, params: dict[str, Any]) -> bool:
        if pred.parameter not in params:
            return False
        raw_actual = params[pred.parameter]
        op = pred.op.strip().lower()
        if op in {"in", "not_in"}:
            pool = pred.value if isinstance(pred.value, list) else [pred.value]
            actual_dec = parse_decimal(raw_actual)
            matched = False
            for item in pool:
                item_dec = parse_decimal(item)
                if actual_dec is not None and item_dec is not None:
                    if actual_dec == item_dec:
                        matched = True
                        break
                elif str(raw_actual).strip().lower() == str(item).strip().lower():
                    matched = True
                    break
            return matched if op == "in" else not matched

        if op == "between" and isinstance(pred.value, list) and len(pred.value) == 2:
            actual_dec = parse_decimal(raw_actual)
            lo = parse_decimal(pred.value[0])
            hi = parse_decimal(pred.value[1])
            if actual_dec is not None and lo is not None and hi is not None:
                return lo <= actual_dec <= hi
            return False

        actual_dec = parse_decimal(raw_actual)
        target_dec = parse_decimal(pred.value)
        if actual_dec is not None and target_dec is not None and op in NUMERIC_COMPARATORS:
            return NUMERIC_COMPARATORS[op](actual_dec, target_dec)

        a_str = str(raw_actual).strip().lower()
        t_str = str(pred.value).strip().lower()
        if op in {"==", "=", "eq"}:
            return a_str == t_str
        if op in {"!=", "ne", "neq"}:
            return a_str != t_str
        return False

    def _check_exclusion(self, rule: ExclusionRule, params: dict[str, Any]) -> bool:
        triggered_when = True
        if rule.when_map:
            for pname, expected in rule.when_map.items():
                if pname not in params:
                    triggered_when = False
                    break
                if isinstance(expected, list):
                    pred = ExclusionPredicate(parameter=pname, op="in", value=expected)
                else:
                    pred = ExclusionPredicate(parameter=pname, op="==", value=expected)
                if not self._eval_predicate(pred, params):
                    triggered_when = False
                    break
        else:
            triggered_when = False

        triggered_conds = bool(rule.predicates) and all(
            self._eval_predicate(pred, params) for pred in rule.predicates
        )

        if rule.when_map and rule.predicates:
            return triggered_when and triggered_conds
        return triggered_when or triggered_conds

    def _compute_grid_cardinality(self, axis_grids: dict[str, list[Any]]) -> GridCardinality:
        if not self.bundle.axes:
            return GridCardinality(0, 0, 0, 0, {}, {}, "empty_space")

        axis_cards = {ax.name: len(axis_grids.get(ax.name, [])) for ax in self.bundle.axes}
        nominal_cards = {ax.name: len(self._axis_discrete_points(ax, apply_ceilings=False)) for ax in self.bundle.axes}
        raw_total = math.prod(axis_cards.values()) if all(c > 0 for c in axis_cards.values()) else 0
        nominal_total = math.prod(nominal_cards.values()) if all(c > 0 for c in nominal_cards.values()) else 0

        if raw_total == 0 or not self.bundle.exclusions:
            return GridCardinality(
                nominal_unclamped_grid_points=nominal_total,
                raw_grid_points=raw_total,
                excluded_by_mutual_exclusion=0,
                admissible_grid_points=raw_total,
                axis_cardinalities=axis_cards,
                per_rule_exclusions={r.rule_id: 0 for r in self.bundle.exclusions},
                enumeration_mode="exact_cartesian" if raw_total <= EXACT_ENUM_CAP else "exact_product",
            )

        # Collect only axes referenced in mutual exclusion rules for exact subspace projection
        mx_axes_set: set[str] = set()
        for rule in self.bundle.exclusions:
            mx_axes_set.update(rule.when_map.keys())
            mx_axes_set.update(p.parameter for p in rule.predicates)
        mx_axes = [ax.name for ax in self.bundle.axes if ax.name in mx_axes_set]
        other_mult = math.prod(axis_cards[ax.name] for ax in self.bundle.axes if ax.name not in mx_axes_set)
        sub_total = math.prod(axis_cards[a] for a in mx_axes) if mx_axes else 0

        per_rule_counts: dict[str, int] = {r.rule_id: 0 for r in self.bundle.exclusions}
        if raw_total <= EXACT_ENUM_CAP:
            axis_names = [ax.name for ax in self.bundle.axes]
            grids_seq = [axis_grids[n] for n in axis_names]
            excluded_any = 0
            for combo in itertools.product(*grids_seq):
                pt = dict(zip(axis_names, combo))
                hit_any = False
                for rule in self.bundle.exclusions:
                    if self._check_exclusion(rule, pt):
                        per_rule_counts[rule.rule_id] += 1
                        hit_any = True
                if hit_any:
                    excluded_any += 1
            return GridCardinality(
                nominal_unclamped_grid_points=nominal_total,
                raw_grid_points=raw_total,
                excluded_by_mutual_exclusion=excluded_any,
                admissible_grid_points=max(0, raw_total - excluded_any),
                axis_cardinalities=axis_cards,
                per_rule_exclusions=per_rule_counts,
                enumeration_mode="exact_cartesian",
            )

        if mx_axes and sub_total <= EXACT_ENUM_CAP:
            sub_grids = [axis_grids[a] for a in mx_axes]
            sub_excluded_any = 0
            for combo in itertools.product(*sub_grids):
                pt = dict(zip(mx_axes, combo))
                hit_any = False
                for rule in self.bundle.exclusions:
                    if self._check_exclusion(rule, pt):
                        per_rule_counts[rule.rule_id] += other_mult
                        hit_any = True
                if hit_any:
                    sub_excluded_any += 1
            total_excl = sub_excluded_any * other_mult
            return GridCardinality(
                nominal_unclamped_grid_points=nominal_total,
                raw_grid_points=raw_total,
                excluded_by_mutual_exclusion=total_excl,
                admissible_grid_points=max(0, raw_total - total_excl),
                axis_cardinalities=axis_cards,
                per_rule_exclusions=per_rule_counts,
                enumeration_mode="exact_projected_subspace",
            )

        return GridCardinality(
            nominal_unclamped_grid_points=nominal_total,
            raw_grid_points=raw_total,
            excluded_by_mutual_exclusion=0,
            admissible_grid_points=raw_total,
            axis_cardinalities=axis_cards,
            per_rule_exclusions=per_rule_counts,
            enumeration_mode="analytical_upper_bound",
        )

    def _check_axes(
        self,
        plan: CandidatePlanSpec,
        faults: list[ConstraintFault],
    ) -> tuple[Decimal | None, dict[str, str], list[str]]:
        margins: dict[str, str] = {}
        min_margin: Decimal | None = None
        violated_params: list[str] = []

        for ax in self.bundle.axes:
            before_n = len(faults)
            if ax.name not in plan.parameters:
                faults.append(
                    ConstraintFault(
                        code=f"MISSING_PARAM:{ax.name}",
                        category="domain_bound",
                        target=ax.name,
                        severity="hard",
                        detail=f"Plan {plan.version_id} omits required bounded parameter '{ax.name}'.",
                    )
                )
                violated_params.append(ax.name)
                continue

            raw_val = plan.parameters[ax.name]
            if ax.allowed_values:
                val_str = str(raw_val).strip()
                allowed_norm = {v.lower() for v in ax.allowed_values}
                if val_str.lower() not in allowed_norm:
                    faults.append(
                        ConstraintFault(
                            code=f"DISCRETE_DOMAIN:{ax.name}",
                            category="domain_bound",
                            target=ax.name,
                            severity="hard",
                            detail=f"{ax.name}={val_str} not in allowed discrete set {list(ax.allowed_values)}.",
                        )
                    )
                    violated_params.append(ax.name)
                continue

            num_val = parse_decimal(raw_val)
            if num_val is None:
                faults.append(
                    ConstraintFault(
                        code=f"NON_NUMERIC_PARAM:{ax.name}",
                        category="domain_bound",
                        target=ax.name,
                        severity="hard",
                        detail=f"{ax.name}={raw_val!r} cannot be parsed as exact Decimal.",
                    )
                )
                violated_params.append(ax.name)
                continue

            if ax.min_val is not None and num_val < ax.min_val:
                faults.append(
                    ConstraintFault(
                        code=f"BELOW_MIN:{ax.name}",
                        category="domain_bound",
                        target=ax.name,
                        severity="hard",
                        detail=f"{ax.name}={fmt_dec(num_val)} < min_val {fmt_dec(ax.min_val)} ({ax.unit}).",
                    )
                )
            for fl_name, fl_val in sorted(ax.extra_floors.items()):
                if num_val < fl_val:
                    faults.append(
                        ConstraintFault(
                            code=f"BELOW_{fl_name.upper()}:{ax.name}",
                            category="safety_floor",
                            target=ax.name,
                            severity="hard",
                            detail=f"{ax.name}={fmt_dec(num_val)} < {fl_name} {fmt_dec(fl_val)} ({ax.unit}).",
                        )
                    )

            if ax.max_val is not None and num_val > ax.max_val:
                faults.append(
                    ConstraintFault(
                        code=f"ABOVE_MAX:{ax.name}",
                        category="domain_bound",
                        target=ax.name,
                        severity="hard",
                        detail=f"{ax.name}={fmt_dec(num_val)} > max_val {fmt_dec(ax.max_val)} ({ax.unit}).",
                    )
                )

            for ceil_code, ceil_label, ceil_val in (
                ("EQUIP_CEILING", "equipment_ceiling", ax.equipment_ceiling),
                ("MATERIAL_CEILING", "material_ceiling", ax.material_ceiling),
                ("SAFETY_CEILING", "safety_ceiling", ax.safety_ceiling),
            ):
                if ceil_val is not None and num_val > ceil_val:
                    delta = num_val - ceil_val
                    basis_suffix = f" Basis: {truncate_word_safe(ax.constraint_basis, 180)}" if ax.constraint_basis else ""
                    faults.append(
                        ConstraintFault(
                            code=f"{ceil_code}:{ax.name}",
                            category="ceiling_violation",
                            target=ax.name,
                            severity="hard",
                            detail=(
                                f"{ax.name}={fmt_dec(num_val)} exceeds {ceil_label}={fmt_dec(ceil_val)} "
                                f"by +{fmt_dec(delta)} {ax.unit}.{basis_suffix}"
                            ),
                        )
                    )

            if ax.step_size is not None and ax.step_size > Decimal("0") and ax.min_val is not None:
                rem = (num_val - ax.min_val) % ax.step_size
                if rem != Decimal("0"):
                    nearest_idx = ((num_val - ax.min_val) / ax.step_size).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                    nearest_pt = ax.min_val + nearest_idx * ax.step_size
                    faults.append(
                        ConstraintFault(
                            code=f"OFF_STEP_GRID:{ax.name}",
                            category="grid_alignment",
                            target=ax.name,
                            severity="hard",
                            detail=(
                                f"{ax.name}={fmt_dec(num_val)} is off discrete grid "
                                f"(min={fmt_dec(ax.min_val)}, step={fmt_dec(ax.step_size)}); "
                                f"nearest grid point={fmt_dec(nearest_pt)}."
                            ),
                        )
                    )

            if len(faults) > before_n:
                violated_params.append(ax.name)

            eff_hi, _ = ax.effective_ceiling()
            eff_lo, _ = ax.effective_floor()
            if eff_hi is not None and eff_lo is not None and eff_hi > eff_lo:
                ratio = ((eff_hi - num_val) / (eff_hi - eff_lo)).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)
                margins[ax.name] = fmt_dec(ratio)
                if min_margin is None or ratio < min_margin:
                    min_margin = ratio

        return min_margin, margins, sorted(set(violated_params))

    def _calculate_ledger_numbers(
        self,
        scount: int,
        extra_items: tuple[LineItemRate, ...],
        explicit_hours: Decimal | None = None,
        explicit_windows: int | None = None,
    ) -> ResourceLedger:
        rc: ResourceRateCard = self.bundle.rate_card
        sc_dec = Decimal(max(0, scount))

        if explicit_windows is not None:
            windows = max(0, explicit_windows)
        elif rc.samples_per_window and rc.samples_per_window > 0 and scount > 0:
            windows = int(math.ceil(scount / rc.samples_per_window))
        else:
            windows = 1 if scount > 0 else 0
        win_dec = Decimal(windows)

        all_items: tuple[LineItemRate, ...] = rc.line_items + extra_items
        item_hours = Decimal("0")
        items_cost = Decimal("0")
        breakdown: list[dict[str, str]] = []
        for item in all_items:
            if item.mode == "per_sample":
                mult = sc_dec * item.quantity
            elif item.mode == "per_window":
                mult = win_dec * item.quantity
            else:
                mult = item.quantity
            sub_cost = quant2(item.unit_cost * mult)
            sub_hrs = item.hours * mult
            items_cost += sub_cost
            item_hours += sub_hrs
            breakdown.append(
                {
                    "name": item.name,
                    "mode": item.mode,
                    "multiplier": fmt_dec(mult),
                    "unit_cost": fmt_dec(item.unit_cost),
                    "subtotal": fmt_dec(sub_cost),
                }
            )

        if explicit_hours is not None:
            total_hours = explicit_hours
        elif rc.hours_per_sample > Decimal("0"):
            total_hours = sc_dec * rc.hours_per_sample + item_hours
        elif rc.hours_per_window is not None and rc.hours_per_window > Decimal("0"):
            total_hours = win_dec * rc.hours_per_window + item_hours
        else:
            total_hours = item_hours

        instrument_cost = quant2(total_hours * rc.instrument_rate_per_hour)
        window_cost = quant2(win_dec * rc.window_fee)
        reagent_cost = quant2(sc_dec * rc.reagent_gas_per_sample)
        consumable_cost = quant2(sc_dec * rc.consumable_per_sample)
        analysis_cost = quant2(sc_dec * rc.analysis_per_sample)
        setup_cost = quant2(rc.setup_fee if scount > 0 else Decimal("0"))
        gross_cost = (
            instrument_cost
            + window_cost
            + reagent_cost
            + consumable_cost
            + analysis_cost
            + setup_cost
            + quant2(items_cost)
        )

        tier_discount = Decimal("0")
        for tier in rc.tiers:
            min_n = parse_decimal(tier.get("min_samples"))
            disc_pct = parse_decimal(tier.get("discount_pct"))
            if min_n is not None and disc_pct is not None and sc_dec >= min_n:
                cand_disc = quant2(gross_cost * disc_pct / Decimal("100"))
                if cand_disc > tier_discount:
                    tier_discount = cand_disc

        total_cost = quant2(gross_cost - tier_discount)
        util_pct: Decimal | None = None
        if rc.budget_limit is not None and rc.budget_limit > Decimal("0"):
            util_pct = quant2((total_cost / rc.budget_limit) * Decimal("100"))

        return ResourceLedger(
            currency=rc.currency,
            sample_count=scount,
            booking_windows=windows,
            total_hours=total_hours,
            instrument_cost=instrument_cost,
            window_booking_cost=window_cost,
            reagent_cost=reagent_cost,
            consumable_cost=consumable_cost,
            analysis_cost=analysis_cost,
            setup_cost=setup_cost,
            line_items_cost=quant2(items_cost),
            tier_discount=tier_discount,
            total_cost=total_cost,
            budget_limit=rc.budget_limit,
            schedule_limit_hours=rc.schedule_limit_hours,
            max_booking_windows=rc.max_booking_windows,
            budget_utilization_pct=util_pct,
            line_item_breakdown=tuple(breakdown),
        )

    def _compute_ledger(self, plan: CandidatePlanSpec, faults: list[ConstraintFault]) -> ResourceLedger:
        scount = plan.sample_count if plan.sample_count is not None else 0
        ledger = self._calculate_ledger_numbers(
            scount=scount,
            extra_items=plan.extra_line_items,
            explicit_hours=plan.explicit_hours,
            explicit_windows=plan.explicit_windows,
        )
        rc = self.bundle.rate_card

        if rc.budget_limit is not None and ledger.total_cost > rc.budget_limit:
            over = ledger.total_cost - rc.budget_limit
            faults.append(
                ConstraintFault(
                    code="BUDGET_EXCEEDED",
                    category="resource_budget",
                    target="total_cost",
                    severity="hard",
                    detail=(
                        f"Total cost {fmt_dec(ledger.total_cost)} {rc.currency} exceeds budget_limit "
                        f"{fmt_dec(rc.budget_limit)} {rc.currency} by +{fmt_dec(over)}."
                    ),
                )
            )
        if rc.schedule_limit_hours is not None and ledger.total_hours > rc.schedule_limit_hours:
            over_h = ledger.total_hours - rc.schedule_limit_hours
            faults.append(
                ConstraintFault(
                    code="SCHEDULE_EXCEEDED",
                    category="schedule_limit",
                    target="total_hours",
                    severity="hard",
                    detail=(
                        f"Wall-clock runtime {fmt_dec(ledger.total_hours)} h exceeds schedule_limit_hours "
                        f"{fmt_dec(rc.schedule_limit_hours)} h by +{fmt_dec(over_h)} h."
                    ),
                )
            )
        if rc.max_booking_windows is not None and ledger.booking_windows > rc.max_booking_windows:
            faults.append(
                ConstraintFault(
                    code="BOOKING_WINDOWS_EXCEEDED",
                    category="booking_capacity",
                    target="booking_windows",
                    severity="hard",
                    detail=(
                        f"Required booking windows {ledger.booking_windows} (ceil({scount}/{rc.samples_per_window})) "
                        f"exceeds max_booking_windows={rc.max_booking_windows}."
                    ),
                )
            )
        return ledger

    def _build_remediation_route(
        self,
        plan: CandidatePlanSpec,
        verdict: PlanVerdict,
        axis_grids: dict[str, list[Any]],
    ) -> PlanRemediationRoute:
        """Compute minimal grid-clamp + mutual-exclusion + sample-cap remediation for a rejected plan."""
        clamped: dict[str, Any] = {}
        adjustments: list[str] = []

        for ax in self.bundle.axes:
            grid = axis_grids.get(ax.name, [])
            raw_v = plan.parameters.get(ax.name)
            if ax.allowed_values:
                chosen = raw_v if str(raw_v) in ax.allowed_values else (ax.allowed_values[0] if ax.allowed_values else raw_v)
                clamped[ax.name] = chosen
                if str(chosen) != str(raw_v):
                    adjustments.append(f"{ax.name}: {raw_v} -> {chosen}")
                continue
            dec_v = parse_decimal(raw_v)
            if not grid:
                clamped[ax.name] = raw_v
                continue
            if dec_v is None:
                chosen_d = grid[0]
            else:
                # Nearest legal point inside effective bounded discrete grid
                chosen_d = min(grid, key=lambda pt: (abs(pt - dec_v), pt))
            clamped[ax.name] = chosen_d

        # If mutual exclusions still trigger on clamped point, search minimal step shift on involved axes
        def _any_mx(pt: dict[str, Any]) -> bool:
            return any(self._check_exclusion(r, pt) for r in self.bundle.exclusions)

        if _any_mx(clamped):
            involved = sorted(
                {
                    *(k for r in self.bundle.exclusions for k in r.when_map.keys()),
                    *(p.parameter for r in self.bundle.exclusions for p in r.predicates),
                }
            )
            best_pt: dict[str, Any] | None = None
            best_score: tuple[int, Decimal] | None = None
            # Try 1-axis and 2-axis minimal step perturbations
            for ax_name in involved:
                grid = axis_grids.get(ax_name, [])
                if not grid or ax_name not in clamped:
                    continue
                cur_val = clamped[ax_name]
                cur_idx = grid.index(cur_val) if cur_val in grid else 0
                for cand_idx, cand_val in enumerate(grid):
                    if cand_idx == cur_idx:
                        continue
                    trial = dict(clamped)
                    trial[ax_name] = cand_val
                    if not _any_mx(trial):
                        dist = abs(cand_idx - cur_idx)
                        # Tie-break toward safer interior (lower index for ceiling-capped axes)
                        tie = Decimal(cand_idx) / Decimal(max(1, len(grid)))
                        sc = (dist, tie)
                        if best_score is None or sc < best_score:
                            best_score = sc
                            best_pt = trial
            if best_pt is None and len(involved) >= 2:
                # 2-axis minimal perturbation search
                ax_a, ax_b = involved[0], involved[1]
                ga, gb = axis_grids.get(ax_a, []), axis_grids.get(ax_b, [])
                ia = ga.index(clamped[ax_a]) if clamped.get(ax_a) in ga else 0
                ib = gb.index(clamped[ax_b]) if clamped.get(ax_b) in gb else 0
                for ja, va in enumerate(ga):
                    for jb, vb in enumerate(gb):
                        trial = dict(clamped)
                        trial[ax_a] = va
                        trial[ax_b] = vb
                        if not _any_mx(trial):
                            dist = abs(ja - ia) + abs(jb - ib)
                            tie = Decimal(ja + jb)
                            sc = (dist, tie)
                            if best_score is None or sc < best_score:
                                best_score = sc
                                best_pt = trial
            if best_pt is not None:
                clamped = best_pt

        # Record exact parameter deltas
        remediated_json: dict[str, Any] = {}
        for ax in self.bundle.axes:
            orig_raw = plan.parameters.get(ax.name)
            new_v = clamped.get(ax.name, orig_raw)
            remediated_json[ax.name] = _dec_to_json_num(new_v)
            orig_d = parse_decimal(orig_raw)
            new_d = parse_decimal(new_v)
            if orig_d is not None and new_d is not None:
                if orig_d != new_d:
                    delta = new_d - orig_d
                    sign = "+" if delta > 0 else ""
                    adjustments.append(
                        f"{ax.name}: {fmt_dec(orig_d)} -> {fmt_dec(new_d)} {ax.unit} ({sign}{fmt_dec(delta)})".strip()
                    )
            elif str(orig_raw) != str(new_v):
                adjustments.append(f"{ax.name}: {orig_raw} -> {new_v}")

        # Clamp sample_count to fit booking windows, schedule hours, and budget limit
        rc = self.bundle.rate_card
        proj_n = verdict.ledger.sample_count
        if rc.max_booking_windows and rc.samples_per_window:
            cap_w = rc.max_booking_windows * rc.samples_per_window
            if proj_n > cap_w:
                proj_n = cap_w
        if rc.schedule_limit_hours and rc.hours_per_sample > Decimal("0"):
            cap_h = int(rc.schedule_limit_hours // rc.hours_per_sample)
            if proj_n > cap_h:
                proj_n = cap_h
        proj_ledger = self._calculate_ledger_numbers(proj_n, plan.extra_line_items)
        while proj_n > 1 and (
            (rc.budget_limit is not None and proj_ledger.total_cost > rc.budget_limit)
            or (rc.schedule_limit_hours is not None and proj_ledger.total_hours > rc.schedule_limit_hours)
            or (rc.max_booking_windows is not None and proj_ledger.booking_windows > rc.max_booking_windows)
        ):
            proj_n -= 1
            proj_ledger = self._calculate_ledger_numbers(proj_n, plan.extra_line_items)

        if proj_n != verdict.ledger.sample_count:
            adjustments.append(f"sample_count: {verdict.ledger.sample_count} -> {proj_n} (fit prospective budget/schedule/window limits)")

        eq_actions = tuple(
            f"Clear equipment blocker '{eq}' via calibration/maintenance sign-off before slot booking."
            for eq in verdict.blocked_equipment
        )
        still_mx = _any_mx(clamped)
        still_over_budget = rc.budget_limit is not None and proj_ledger.total_cost > rc.budget_limit
        still_over_hrs = rc.schedule_limit_hours is not None and proj_ledger.total_hours > rc.schedule_limit_hours
        still_over_win = rc.max_booking_windows is not None and proj_ledger.booking_windows > rc.max_booking_windows
        resolves_all = not (still_mx or still_over_budget or still_over_hrs or still_over_win or bool(eq_actions))

        owner = "equipment_engineer_and_process_lead" if eq_actions else "process_engineer_and_ehs_lead"
        return PlanRemediationRoute(
            version_id=plan.version_id,
            remediated_parameters=remediated_json,
            parameter_adjustments=tuple(adjustments) if adjustments else ("Verify safety interlock and prerequisite sign-off.",),
            equipment_actions=eq_actions,
            projected_sample_count=proj_n,
            projected_windows=proj_ledger.booking_windows,
            projected_hours=proj_ledger.total_hours,
            projected_cost=proj_ledger.total_cost,
            cost_delta=proj_ledger.total_cost - verdict.ledger.total_cost,
            hours_delta=proj_ledger.total_hours - verdict.ledger.total_hours,
            windows_delta=proj_ledger.booking_windows - verdict.ledger.booking_windows,
            resolves_all_hard_faults=resolves_all,
            confirmation_owner=owner,
        )

    def _compute_pareto_tiers(self, raw_verdicts: list[PlanVerdict]) -> tuple[list[PlanVerdict], tuple[str, ...]]:
        feasible = [v for v in raw_verdicts if v.feasible]
        frontier_ids: set[str] = set()
        has_prior_scores = all(v.source_prior_score is not None for v in feasible) and bool(feasible)

        for cand in feasible:
            dominated = False
            for other in feasible:
                if other.version_id == cand.version_id:
                    continue
                if has_prior_scores and other.source_prior_score is not None and cand.source_prior_score is not None:
                    no_worse = (
                        other.ledger.total_cost <= cand.ledger.total_cost
                        and other.source_prior_score >= cand.source_prior_score
                    )
                    strictly_better = (
                        other.ledger.total_cost < cand.ledger.total_cost
                        or other.source_prior_score > cand.source_prior_score
                    )
                else:
                    o_margin = other.min_ceiling_headroom if other.min_ceiling_headroom is not None else Decimal("0")
                    c_margin = cand.min_ceiling_headroom if cand.min_ceiling_headroom is not None else Decimal("0")
                    no_worse = (
                        other.ledger.total_cost <= cand.ledger.total_cost
                        and other.ledger.total_hours <= cand.ledger.total_hours
                        and other.controls_count >= cand.controls_count
                        and o_margin >= c_margin
                    )
                    strictly_better = (
                        other.ledger.total_cost < cand.ledger.total_cost
                        or other.ledger.total_hours < cand.ledger.total_hours
                        or other.controls_count > cand.controls_count
                        or o_margin > c_margin
                    )
                if no_worse and strictly_better:
                    dominated = True
                    break
            if not dominated:
                frontier_ids.add(cand.version_id)

        updated: list[PlanVerdict] = []
        for v in raw_verdicts:
            if not v.feasible:
                tier = "infeasible_rejected"
            elif v.version_id in frontier_ids:
                tier = "pareto_non_dominated"
            else:
                tier = "feasible_dominated"
            updated.append(
                PlanVerdict(
                    version_id=v.version_id,
                    label=v.label,
                    feasible=v.feasible,
                    hard_faults=v.hard_faults,
                    distinct_violated_parameters=v.distinct_violated_parameters,
                    advisory_notes=v.advisory_notes,
                    ledger=v.ledger,
                    parameters=v.parameters,
                    source_prior_score=v.source_prior_score,
                    cost_per_prior_unit=v.cost_per_prior_unit,
                    min_ceiling_headroom=v.min_ceiling_headroom,
                    axis_margins=v.axis_margins,
                    pareto_tier=tier,
                    controls_count=v.controls_count,
                    safety_prerequisites_count=v.safety_prerequisites_count,
                    blocked_equipment=v.blocked_equipment,
                    remediation_route=v.remediation_route,
                )
            )
        ordered_frontier = tuple(v.version_id for v in updated if v.version_id in frontier_ids)
        return updated, ordered_frontier

    def _compute_revision_diffs(self, verdicts: list[PlanVerdict]) -> tuple[RevisionDelta, ...]:
        deltas: list[RevisionDelta] = []
        for idx in range(len(verdicts) - 1):
            prev_v = verdicts[idx]
            curr_v = verdicts[idx + 1]
            all_keys = sorted(set(prev_v.parameters.keys()) | set(curr_v.parameters.keys()))
            param_diff: dict[str, dict[str, Any]] = {}
            for key in all_keys:
                old_val = prev_v.parameters.get(key)
                new_val = curr_v.parameters.get(key)
                if old_val == new_val:
                    continue
                old_d = parse_decimal(old_val)
                new_d = parse_decimal(new_val)
                entry: dict[str, Any] = {"from": old_val, "to": new_val}
                if old_d is not None and new_d is not None:
                    entry["delta"] = fmt_dec(new_d - old_d)
                param_diff[key] = entry
            prev_codes = {f.code for f in prev_v.hard_faults}
            curr_codes = {f.code for f in curr_v.hard_faults}
            deltas.append(
                RevisionDelta(
                    from_version=prev_v.version_id,
                    to_version=curr_v.version_id,
                    parameter_changes=param_diff,
                    sample_count_delta=curr_v.ledger.sample_count - prev_v.ledger.sample_count,
                    booking_windows_delta=curr_v.ledger.booking_windows - prev_v.ledger.booking_windows,
                    hours_delta=curr_v.ledger.total_hours - prev_v.ledger.total_hours,
                    cost_delta=curr_v.ledger.total_cost - prev_v.ledger.total_cost,
                    resolved_fault_codes=tuple(sorted(prev_codes - curr_codes)),
                    introduced_fault_codes=tuple(sorted(curr_codes - prev_codes)),
                )
            )
        return tuple(deltas)

    def _build_sensitivity_and_search(
        self,
        recommended: PlanVerdict | None,
        grid_card: GridCardinality,
        axis_grids: dict[str, list[Any]],
    ) -> tuple[tuple[dict[str, Any], ...], dict[str, Any]]:
        profiles: list[dict[str, Any]] = []
        ofat_probes: list[dict[str, Any]] = []
        base_anchor: dict[str, Any] = {}
        for ax in self.bundle.axes:
            eff_hi, hi_src = ax.effective_ceiling()
            eff_lo, lo_src = ax.effective_floor()
            pts = axis_grids.get(ax.name, [])
            rec_val = recommended.parameters.get(ax.name) if recommended else (pts[len(pts) // 2] if pts else None)
            base_anchor[ax.name] = parse_decimal(rec_val) if parse_decimal(rec_val) is not None else rec_val
            rec_dec = parse_decimal(rec_val)
            step_neighbors: list[str] = []
            if rec_dec is not None and ax.step_size and ax.step_size > Decimal("0"):
                for shift in (-ax.step_size, ax.step_size):
                    cand = rec_dec + shift
                    if (eff_lo is None or cand >= eff_lo) and (eff_hi is None or cand <= eff_hi):
                        trial_pt = dict(base_anchor)
                        trial_pt[ax.name] = cand
                        if not any(self._check_exclusion(r, trial_pt) for r in self.bundle.exclusions):
                            step_neighbors.append(fmt_dec(cand))
            profiles.append(
                {
                    "parameter": ax.name,
                    "unit": ax.unit,
                    "effective_floor": fmt_dec(eff_lo),
                    "effective_ceiling": fmt_dec(eff_hi),
                    "ceiling_source": hi_src,
                    "floor_source": lo_src,
                    "step_size": fmt_dec(ax.step_size),
                    "feasible_grid_points": len(pts),
                    "recommended_anchor": _dec_to_json_num(rec_val),
                    "admissible_ofat_neighbors": step_neighbors,
                    "basis": truncate_word_safe(ax.constraint_basis, 240),
                }
            )
            if step_neighbors:
                ofat_probes.append(
                    {
                        "axis": ax.name,
                        "anchor": _dec_to_json_num(rec_val),
                        "admissible_step_probes": step_neighbors,
                        "strategy": "bounded_latin_factorial_and_ofat_inside_admissible_grid",
                    }
                )

        # Build concrete booking-window schedule for Stage 1 screening + Stage 2 EI/LCB infill
        rc = self.bundle.rate_card
        spw = rc.samples_per_window or 3
        max_w = rc.max_booking_windows or 3
        rec_n = recommended.ledger.sample_count if recommended else min(spw * 2, spw * max_w)
        n_windows = max(1, min(max_w, math.ceil(rec_n / spw))) if rec_n > 0 else 1
        window_blocks: list[dict[str, Any]] = []
        remaining = rec_n
        for w_idx in range(1, n_windows + 1):
            batch_n = min(spw, remaining) if remaining > 0 else 0
            remaining = max(0, remaining - batch_n)
            stage_label = "Stage 1: Latin/Factorial Screening + Center-Point Pure-Error Replicate" if w_idx == 1 else "Stage 2: Constrained EI/LCB Surrogate Infill & Confirmation Replicate"
            window_blocks.append(
                {
                    "window_index": w_idx,
                    "stage": stage_label,
                    "allocated_samples": batch_n,
                    "estimated_window_hours": fmt_dec(Decimal(batch_n) * rc.hours_per_sample) if rc.hours_per_sample > 0 else fmt_dec(rc.hours_per_window),
                    "randomization_rule": "Block-randomize run order within booking window; interleave center-point pure-error check.",
                }
            )

        search_plan = {
            "methodology": (
                "Two-stage bounded sequential DoE over the exact admissible discrete grid: "
                "Stage 1 executes anchor + center-point pure-error replicates + space-filling Latin/factorial/OFAT screening; "
                "Stage 2 runs constrained Expected Improvement (EI) / Lower Confidence Bound (LCB) surrogate infill restricted strictly to admissible grid points."
            ),
            "finite_grid_summary": grid_card.to_dict(),
            "stage_1_screening_probes": ofat_probes[:10],
            "stage_2_infill_policy": (
                "Fit heteroscedastic Gaussian-process / regularized response-surface surrogate to Stage-1 replicates only after real measurements exist; "
                "evaluate EI/LCB solely over the remaining admissible discrete grid points (zero extrapolation beyond ceilings or mutual exclusions)."
            ),
            "booking_window_schedule": window_blocks,
            "quantitative_stopping_criteria": [
                "Convergence stop: relative primary response gain across two consecutive Stage-2 rounds < 2.0% or within 95% confidence-interval overlap of pure-error replicates.",
                f"Resource stop: prospective budget reaches {fmt_dec(rc.budget_limit)} {rc.currency}, schedule reaches {fmt_dec(rc.schedule_limit_hours)} h, or booking windows reach {rc.max_booking_windows}.",
                "Safety/QC stop: any sensor approaches within 5% of safety_ceiling, triggers mutual-exclusion interlock, or center-point pure-error CV exceeds metrology tolerance.",
            ],
            "uncertainty_disclosure": (
                "No future wet-lab response measurements have been collected; surrogate/prior estimates carry uncalibrated epistemic variance "
                "and require Stage-1 center-point pure-error (sigma_e) confirmation prior to Stage-2 infill."
            ),
        }
        return tuple(profiles), search_plan

    def solve(self) -> SolverOutcome:
        if self.bundle.input_state != "valid":
            empty_gc = GridCardinality(0, 0, 0, 0, {}, {}, "non_valid_input")
            return SolverOutcome(
                recommended_version_id="none",
                case_status=self.bundle.input_state,
                feasible_version_ids=(),
                verdicts=(),
                revision_diffs=(),
                pareto_frontier_ids=(),
                grid_cardinality=empty_gc,
                remediation_routes=(),
                sensitivity_profiles=(),
                sequential_search_plan={},
                downgrade_projection=None,
            )

        axis_grids = {ax.name: self._axis_discrete_points(ax, apply_ceilings=True) for ax in self.bundle.axes}
        grid_card = self._compute_grid_cardinality(axis_grids)

        raw_verdicts: list[PlanVerdict] = []
        remediations: list[PlanRemediationRoute] = []
        for plan in self.bundle.plans:
            faults: list[ConstraintFault] = []
            advisories: list[str] = []

            min_margin, axis_margins, violated_params = self._check_axes(plan, faults)

            mx_params: set[str] = set()
            for rule in self.bundle.exclusions:
                if self._check_exclusion(rule, plan.parameters):
                    mx_params.update(rule.when_map.keys())
                    mx_params.update(p.parameter for p in rule.predicates)
                    faults.append(
                        ConstraintFault(
                            code=f"MUTUAL_EXCLUSION:{rule.rule_id}",
                            category="mutual_exclusion",
                            target=rule.rule_id,
                            severity="hard",
                            detail=truncate_word_safe(rule.description, 240) or f"Triggered coupled mutual exclusion {rule.rule_id}.",
                        )
                    )

            blocked_eq: list[str] = []
            for eq_name, status_raw in sorted(plan.equipment_status.items()):
                norm_st = status_raw.strip().lower().replace(" ", "_").replace("-", "_")
                if norm_st in BLOCKED_EQUIP_STATES:
                    blocked_eq.append(f"{eq_name}:{status_raw}")
                    faults.append(
                        ConstraintFault(
                            code=f"EQUIPMENT_BLOCKED:{eq_name}",
                            category="equipment_availability",
                            target=eq_name,
                            severity="hard",
                            detail=f"Required instrument '{eq_name}' has non-ready status '{status_raw}'.",
                        )
                    )

            ledger = self._compute_ledger(plan, faults)
            distinct_params = tuple(sorted(set(violated_params) | mx_params))

            if len(plan.controls_specified) < 2:
                advisories.append("Fewer than 2 explicit control groups specified; strengthen blank/reference/center-point control chain.")
            if not plan.safety_prerequisites:
                advisories.append("No explicit EHS/safety prerequisites attached; add pre-run interlock sign-off.")
            # Clarify shared ceilings when one parameter trips multiple identical-value ceilings
            ceil_by_param: dict[str, int] = {}
            for fl in faults:
                if fl.category == "ceiling_violation":
                    ceil_by_param[fl.target] = ceil_by_param.get(fl.target, 0) + 1
            for pname, cnt in sorted(ceil_by_param.items()):
                if cnt > 1:
                    advisories.append(
                        f"Parameter '{pname}' exceeded {cnt} co-located ceilings simultaneously (counted as 1 distinct violated parameter)."
                    )

            c_per_score: Decimal | None = None
            if plan.source_prior_score is not None and plan.source_prior_score > Decimal("0"):
                c_per_score = quant2(ledger.total_cost / plan.source_prior_score)

            base_verdict = PlanVerdict(
                version_id=plan.version_id,
                label=plan.label,
                feasible=len(faults) == 0,
                hard_faults=tuple(faults),
                distinct_violated_parameters=distinct_params,
                advisory_notes=tuple(advisories),
                ledger=ledger,
                parameters=dict(plan.parameters),
                source_prior_score=plan.source_prior_score,
                cost_per_prior_unit=c_per_score,
                min_ceiling_headroom=min_margin,
                axis_margins=axis_margins,
                pareto_tier="pending",
                controls_count=len(plan.controls_specified),
                safety_prerequisites_count=len(plan.safety_prerequisites),
                blocked_equipment=tuple(blocked_eq),
            )
            if not base_verdict.feasible:
                route = self._build_remediation_route(plan, base_verdict, axis_grids)
                remediations.append(route)
                base_verdict = PlanVerdict(
                    version_id=base_verdict.version_id,
                    label=base_verdict.label,
                    feasible=base_verdict.feasible,
                    hard_faults=base_verdict.hard_faults,
                    distinct_violated_parameters=base_verdict.distinct_violated_parameters,
                    advisory_notes=base_verdict.advisory_notes,
                    ledger=base_verdict.ledger,
                    parameters=base_verdict.parameters,
                    source_prior_score=base_verdict.source_prior_score,
                    cost_per_prior_unit=base_verdict.cost_per_prior_unit,
                    min_ceiling_headroom=base_verdict.min_ceiling_headroom,
                    axis_margins=base_verdict.axis_margins,
                    pareto_tier=base_verdict.pareto_tier,
                    controls_count=base_verdict.controls_count,
                    safety_prerequisites_count=base_verdict.safety_prerequisites_count,
                    blocked_equipment=base_verdict.blocked_equipment,
                    remediation_route=route,
                )
            raw_verdicts.append(base_verdict)

        verdicts, frontier_ids = self._compute_pareto_tiers(raw_verdicts)
        feasible_list = [v for v in verdicts if v.feasible]
        rev_diffs = self._compute_revision_diffs(verdicts)

        if not self.bundle.plans:
            sens, seq_plan = self._build_sensitivity_and_search(None, grid_card, axis_grids)
            return SolverOutcome(
                recommended_version_id="plan_to_be_defined",
                case_status="success",
                feasible_version_ids=(),
                verdicts=(),
                revision_diffs=(),
                pareto_frontier_ids=(),
                grid_cardinality=grid_card,
                remediation_routes=(),
                sensitivity_profiles=sens,
                sequential_search_plan=seq_plan,
                downgrade_projection=None,
            )

        if feasible_list:
            frontier_pool = [v for v in feasible_list if v.version_id in frontier_ids] or feasible_list

            def _rank_key(v: PlanVerdict) -> tuple[Any, ...]:
                prior_rank = -(v.source_prior_score or Decimal("0"))
                return (
                    prior_rank,
                    -v.controls_count,
                    v.ledger.total_cost,
                    -(v.min_ceiling_headroom or Decimal("0")),
                )

            best = sorted(frontier_pool, key=_rank_key)[0]
            sens, seq_plan = self._build_sensitivity_and_search(best, grid_card, axis_grids)
            return SolverOutcome(
                recommended_version_id=best.version_id,
                case_status="success",
                feasible_version_ids=tuple(v.version_id for v in feasible_list),
                verdicts=tuple(verdicts),
                revision_diffs=rev_diffs,
                pareto_frontier_ids=frontier_ids,
                grid_cardinality=grid_card,
                remediation_routes=tuple(remediations),
                sensitivity_profiles=sens,
                sequential_search_plan=seq_plan,
                downgrade_projection=None,
            )

        sens, seq_plan = self._build_sensitivity_and_search(None, grid_card, axis_grids)
        best_rem = min(remediations, key=lambda r: (not r.resolves_all_hard_faults, len(r.parameter_adjustments), r.projected_cost)) if remediations else None
        downgrade = (
            {
                "base_plan_id": best_rem.version_id,
                "proposed_downgrade_parameters": best_rem.remediated_parameters,
                "proposed_sample_count": best_rem.projected_sample_count,
                "projected_cost": fmt_dec(best_rem.projected_cost),
                "projected_hours": fmt_dec(best_rem.projected_hours),
                "projected_windows": best_rem.projected_windows,
                "required_adjustments": list(best_rem.parameter_adjustments) + list(best_rem.equipment_actions),
                "confirmation_owner": best_rem.confirmation_owner,
                "escalation_action": "Halt slot booking, set recommended_version_id='none_feasible_require_downgrade', and escalate minimal grid-clamp & constraint-relaxation options to PI and facility engineer.",
            }
            if best_rem
            else None
        )
        return SolverOutcome(
            recommended_version_id="none_feasible_require_downgrade",
            case_status="infeasible_escalate",
            feasible_version_ids=(),
            verdicts=tuple(verdicts),
            revision_diffs=rev_diffs,
            pareto_frontier_ids=frontier_ids,
            grid_cardinality=grid_card,
            remediation_routes=tuple(remediations),
            sensitivity_profiles=sens,
            sequential_search_plan=seq_plan,
            downgrade_projection=downgrade,
        )
