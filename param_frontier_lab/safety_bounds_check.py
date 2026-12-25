"""Safe AST linear-inequality evaluation, finite lattice pruning, and exact Decimal candidate auditing."""
from __future__ import annotations

import ast
import itertools
import math
import sys
from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Any, Mapping, Sequence

from .grid_domain_parser import (
    CaseIntakeBundle,
    CoupledInequality,
    FactorAxis,
    MutexRule,
    parse_float,
)

sys.dont_write_bytecode = True

MAX_LATTICE_POINTS = 4096


class FeasibilityTier(str, Enum):
    FEASIBLE = "feasible"
    CONDITIONAL = "conditionally_feasible_pending_signoff"
    INFEASIBLE = "infeasible_hard_violation"


@dataclass(frozen=True, slots=True)
class LatticeAudit:
    total_cartesian_size: int
    evaluated_size: int
    feasible_count: int
    truncated: bool
    inferred_step_axes: tuple[str, ...]
    unbounded_axes: tuple[str, ...]
    pruned_by_rule: dict[str, int]
    feasible_points: tuple[dict[str, float], ...]
    conflict_witness: list[str]

    def summary_dict(self) -> dict[str, Any]:
        return {
            "total_cartesian_size": self.total_cartesian_size,
            "evaluated_size": self.evaluated_size,
            "feasible_count": self.feasible_count,
            "truncated": self.truncated,
            "inferred_step_axes": list(self.inferred_step_axes),
            "unbounded_axes": list(self.unbounded_axes),
            "pruned_by_rule": dict(self.pruned_by_rule),
            "conflict_witness": list(self.conflict_witness),
        }


@dataclass(slots=True)
class ProposalAudit:
    version_id: str
    label: str
    sample_count: int
    expected_response: float | None
    parameters: dict[str, Any]
    controls: list[str]
    safety_gates: list[str]
    equipment_status: dict[str, str]
    hard_violations: list[str]
    pending_gates: list[str]
    verdict: FeasibilityTier
    machine_hours: float
    instrument_cost: float
    reagent_cost: float
    consumable_cost: float
    setup_fee: float
    total_cost: float
    booking_windows: int
    schedule_hours: float
    marginal_cost_per_response: float | None
    pareto_layer: int = -1
    pareto_status: str = "infeasible_excluded"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["verdict"] = self.verdict.value
        return data


def _round2(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _eval_arith_node(node: ast.AST, env: Mapping[str, float]) -> float:
    match node:
        case ast.Constant(value=val) if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
        case ast.Name(id=ident):
            if ident not in env:
                raise KeyError(ident)
            return float(env[ident])
        case ast.UnaryOp(op=ast.UAdd(), operand=sub):
            return +_eval_arith_node(sub, env)
        case ast.UnaryOp(op=ast.USub(), operand=sub):
            return -_eval_arith_node(sub, env)
        case ast.BinOp(left=lhs, op=op, right=rhs):
            lv = _eval_arith_node(lhs, env)
            rv = _eval_arith_node(rhs, env)
            match op:
                case ast.Add():
                    return lv + rv
                case ast.Sub():
                    return lv - rv
                case ast.Mult():
                    return lv * rv
                case ast.Div():
                    if abs(rv) <= 1e-12:
                        raise ZeroDivisionError("division by zero")
                    return lv / rv
                case _:
                    raise ValueError(f"Unsupported arithmetic operator {type(op).__name__}")
        case _:
            raise ValueError(f"Unsupported AST node {type(node).__name__}")


def evaluate_linear_rule(expression: str, point: Mapping[str, float]) -> tuple[bool | None, str]:
    """Safely evaluate a coupled algebraic inequality against a parameter dictionary."""
    try:
        parsed = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        return None, f"unparseable_rule:{expression}"

    body = parsed.body
    if not isinstance(body, ast.Compare) or len(body.ops) != len(body.comparators):
        return None, f"non_comparison_rule:{expression}"

    try:
        current = _eval_arith_node(body.left, point)
        for cmp_op, rhs_node in zip(body.ops, body.comparators):
            rhs_val = _eval_arith_node(rhs_node, point)
            passed = match_cmp(cmp_op, current, rhs_val)
            if not passed:
                return False, f"{expression} failed (lhs={round(current, 4)}, rhs={round(rhs_val, 4)})"
            current = rhs_val
        return True, "ok"
    except KeyError as missing:
        return None, f"missing_var:{missing}"
    except (ValueError, ZeroDivisionError) as exc:
        return None, str(exc)


def match_cmp(cmp_op: ast.cmpop, lhs: float, rhs: float) -> bool:
    eps = 1e-9
    match cmp_op:
        case ast.LtE():
            return lhs <= rhs + eps
        case ast.Lt():
            return lhs < rhs - eps
        case ast.GtE():
            return lhs >= rhs - eps
        case ast.Gt():
            return lhs > rhs + eps
        case ast.Eq():
            return abs(lhs - rhs) <= 1e-6
        case ast.NotEq():
            return abs(lhs - rhs) > 1e-6
        case _:
            return False


def _clause_triggered(op: str, actual: float, threshold: float) -> bool:
    eps = 1e-9
    match op.strip():
        case ">=":
            return actual >= threshold - eps
        case ">":
            return actual > threshold + eps
        case "<=":
            return actual <= threshold + eps
        case "<":
            return actual < threshold - eps
        case "==" | "=":
            return abs(actual - threshold) <= 1e-6
        case _:
            return False


def check_mutex_violation(rule: MutexRule, point: Mapping[str, float]) -> bool:
    if not rule.clauses:
        return False
    for clause in rule.clauses:
        if clause.parameter not in point:
            return False
        if not _clause_triggered(clause.operator, point[clause.parameter], clause.threshold):
            return False
    return True


def expand_axis_levels(axis: FactorAxis) -> tuple[tuple[float, ...], bool, bool]:
    """Return (discrete_levels, step_was_inferred, axis_is_unbounded)."""
    if axis.explicit_levels:
        filtered = tuple(
            v
            for v in axis.explicit_levels
            if (axis.effective_min is None or v >= axis.effective_min - 1e-9)
            and (axis.effective_max is None or v <= axis.effective_max + 1e-9)
        )
        return filtered, False, False

    if axis.effective_min is None or axis.effective_max is None:
        return (), False, True

    if axis.effective_min > axis.effective_max + 1e-9:
        return (), False, False

    lo_d = Decimal(str(axis.effective_min))
    hi_d = Decimal(str(axis.effective_max))
    if axis.step_size is not None and axis.step_size > 0:
        step_d = Decimal(str(axis.step_size))
        levels: list[float] = []
        cursor = lo_d
        guard = 0
        while cursor <= hi_d + Decimal("1e-9") and guard < 500:
            levels.append(float(cursor))
            cursor += step_d
            guard += 1
        return tuple(levels), False, False

    if abs(axis.effective_max - axis.effective_min) <= 1e-9:
        return (axis.effective_min,), False, False

    # Deterministic 5-point discretization when step size is absent
    span = axis.effective_max - axis.effective_min
    five = tuple(round(axis.effective_min + span * idx / 4.0, 6) for idx in range(5))
    return five, True, False


def build_feasible_lattice(bundle: CaseIntakeBundle, max_points: int = MAX_LATTICE_POINTS) -> LatticeAudit:
    if not bundle.axes:
        return LatticeAudit(
            total_cartesian_size=0,
            evaluated_size=0,
            feasible_count=0,
            truncated=False,
            inferred_step_axes=(),
            unbounded_axes=(),
            pruned_by_rule={},
            feasible_points=(),
            conflict_witness=["No finite parameter domains supplied."],
        )

    axis_grids: list[tuple[str, tuple[float, ...]]] = []
    inferred_steps: list[str] = []
    unbounded: list[str] = []
    witness: list[str] = []

    for axis in bundle.axes:
        levels, step_inf, is_unb = expand_axis_levels(axis)
        if step_inf:
            inferred_steps.append(axis.name)
        if is_unb:
            unbounded.append(axis.name)
            witness.append(f"Axis '{axis.name}' lacks finite lower/upper bounds.")
            continue
        if not levels:
            witness.append(
                f"Axis '{axis.name}' has empty intersection: effective_min={axis.effective_min} > effective_max={axis.effective_max}."
            )
        axis_grids.append((axis.name, levels))

    if any(not lvls for _, lvls in axis_grids) or not axis_grids:
        return LatticeAudit(
            total_cartesian_size=0,
            evaluated_size=0,
            feasible_count=0,
            truncated=False,
            inferred_step_axes=tuple(inferred_steps),
            unbounded_axes=tuple(unbounded),
            pruned_by_rule={},
            feasible_points=(),
            conflict_witness=witness or ["Empty finite parameter lattice."],
        )

    total_size = 1
    for _, lvls in axis_grids:
        total_size *= len(lvls)

    truncated = total_size > max_points
    stride = max(1, total_size // max_points) if truncated else 1
    names = [nm for nm, _ in axis_grids]
    grid_lists = [lvls for _, lvls in axis_grids]

    pruned_counts: dict[str, int] = {}
    feasible: list[dict[str, float]] = []
    evaluated = 0

    for idx, combo in enumerate(itertools.product(*grid_lists)):
        if truncated and (idx % stride != 0):
            continue
        if evaluated >= max_points:
            break
        evaluated += 1
        point = dict(zip(names, combo))
        rejected = False

        for rule in bundle.coupled_rules:
            ok, _ = evaluate_linear_rule(rule.expression, point)
            if ok is False:
                pruned_counts[rule.rule_id] = pruned_counts.get(rule.rule_id, 0) + 1
                rejected = True
                break
        if rejected:
            continue

        for mx in bundle.mutex_rules:
            if check_mutex_violation(mx, point):
                pruned_counts[mx.rule_id] = pruned_counts.get(mx.rule_id, 0) + 1
                rejected = True
                break
        if not rejected:
            feasible.append(point)

    if not feasible and not witness:
        for rule_id, count in sorted(pruned_counts.items()):
            witness.append(f"Rule '{rule_id}' pruned {count}/{evaluated} grid points.")
        witness.append("No feasible lattice point survives all coupled and mutual-exclusion constraints.")

    return LatticeAudit(
        total_cartesian_size=total_size,
        evaluated_size=evaluated,
        feasible_count=len(feasible),
        truncated=truncated,
        inferred_step_axes=tuple(inferred_steps),
        unbounded_axes=tuple(unbounded),
        pruned_by_rule=pruned_counts,
        feasible_points=tuple(feasible),
        conflict_witness=witness,
    )


def audit_candidate_plans(bundle: CaseIntakeBundle) -> list[ProposalAudit]:
    tariff = bundle.tariff
    axis_map = {a.name: a for a in bundle.axes}
    audits: list[ProposalAudit] = []

    for prop in bundle.proposals:
        n_dec = Decimal(max(0, prop.sample_count))
        hrs_dec = Decimal(str(tariff.hours_per_sample))
        mach_hrs_d = n_dec * hrs_dec

        if (
            tariff.flat_cost_per_run is not None
            and tariff.instrument_rate_per_hour == 0.0
            and tariff.reagent_gas_per_sample == 0.0
            and tariff.consumable_per_sample == 0.0
        ):
            instr_d = n_dec * Decimal(str(tariff.flat_cost_per_run))
            reag_d = Decimal("0")
            cons_d = Decimal("0")
            setup_d = Decimal(str(tariff.setup_fee)) if prop.sample_count > 0 else Decimal("0")
        else:
            instr_d = mach_hrs_d * Decimal(str(tariff.instrument_rate_per_hour))
            reag_d = n_dec * Decimal(str(tariff.reagent_gas_per_sample))
            cons_d = n_dec * Decimal(str(tariff.consumable_per_sample))
            setup_d = Decimal(str(tariff.setup_fee)) if prop.sample_count > 0 else Decimal("0")

        total_d = instr_d + reag_d + cons_d + setup_d
        spw = max(1, tariff.samples_per_window)
        windows = int(math.ceil(prop.sample_count / spw)) if prop.sample_count > 0 else 0
        sched_d = mach_hrs_d

        total_f = _round2(total_d)
        mach_f = _round2(mach_hrs_d)
        sched_f = _round2(sched_d)

        hard: list[str] = []
        pending: list[str] = []

        if tariff.budget_limit is not None and total_f > tariff.budget_limit + 1e-6:
            hard.append(f"total_cost {total_f} {tariff.currency} > budget_limit {tariff.budget_limit}")
        if tariff.max_booking_windows is not None and windows > tariff.max_booking_windows:
            hard.append(f"booking_windows {windows} > max_booking_windows {tariff.max_booking_windows}")
        if tariff.max_runs is not None and prop.sample_count > tariff.max_runs:
            hard.append(f"sample_count {prop.sample_count} > max_runs {tariff.max_runs}")
        if tariff.schedule_limit_hours is not None and sched_f > tariff.schedule_limit_hours + 1e-6:
            hard.append(f"machine_hours {sched_f} h > schedule_limit_hours {tariff.schedule_limit_hours} h")

        numeric_params: dict[str, float] = {}
        for pname, raw_val in prop.parameters.items():
            fval = parse_float(raw_val)
            if fval is None:
                continue
            numeric_params[pname] = fval
            axis = axis_map.get(pname)
            if axis is None:
                continue
            if axis.effective_min is not None and fval < axis.effective_min - 1e-6:
                hard.append(f"{pname}={fval} < effective_min {axis.effective_min} {axis.unit}".strip())
            if axis.effective_max is not None and fval > axis.effective_max + 1e-6:
                hard.append(
                    f"{pname}={fval} > effective_max {axis.effective_max} {axis.unit} ({axis.basis or 'ceiling exceeded'})".strip()
                )
            if axis.explicit_levels and not any(abs(fval - lvl) <= 1e-5 for lvl in axis.explicit_levels):
                hard.append(f"{pname}={fval} not in allowed discrete levels {list(axis.explicit_levels)}")
            elif axis.step_size and axis.step_size > 0:
                anchors = [a for a in (axis.effective_min, axis.min_val) if a is not None]
                if anchors and not any(
                    abs(((fval - anc) / axis.step_size) - round((fval - anc) / axis.step_size)) <= 1e-4 for anc in anchors
                ):
                    hard.append(f"{pname}={fval} misaligned with step_size {axis.step_size}")
            if axis.safety_ceiling is not None and abs(fval - axis.safety_ceiling) <= 1e-6:
                pending.append(f"{pname}={fval} sits directly on safety_ceiling {axis.safety_ceiling}; EHS sign-off required")

        for rule in bundle.coupled_rules:
            ok, msg = evaluate_linear_rule(rule.expression, numeric_params)
            if ok is False:
                hard.append(f"coupled_constraint {rule.rule_id}: {msg}")

        for mx in bundle.mutex_rules:
            if check_mutex_violation(mx, numeric_params):
                hard.append(f"mutual_exclusion {mx.rule_id}: {mx.description}")

        for eq_name, eq_state in prop.equipment_status.items():
            low_state = eq_state.strip().lower()
            if low_state in {"unavailable", "missing", "broken", "offline", "不具备"}:
                hard.append(f"equipment '{eq_name}' status is '{eq_state}'")
            elif low_state in {"needs_procurement", "outsourceable", "procurement", "pending", "需采购", "可外协"}:
                pending.append(f"equipment '{eq_name}' ({eq_state}) requires lead-time verification")

        for gate in prop.safety_gates:
            if any(tok in gate.lower() for tok in ("pending", "review", "sign-off", "approval", "ehs", "irb", "iacuc", "待审", "审批")):
                pending.append(f"pending safety/ethics clearance: {gate}")

        if len(prop.controls) < 2:
            pending.append(f"controls count is {len(prop.controls)} (< 2); require blank + reference/replicate controls")

        if hard:
            verdict = FeasibilityTier.INFEASIBLE
        elif pending:
            verdict = FeasibilityTier.CONDITIONAL
        else:
            verdict = FeasibilityTier.FEASIBLE

        mcpr = round(total_f / prop.expected_response, 3) if (prop.expected_response is not None and prop.expected_response > 1e-6) else None

        audits.append(
            ProposalAudit(
                version_id=prop.version_id,
                label=prop.label,
                sample_count=prop.sample_count,
                expected_response=prop.expected_response,
                parameters=dict(prop.parameters),
                controls=list(prop.controls),
                safety_gates=list(prop.safety_gates),
                equipment_status=dict(prop.equipment_status),
                hard_violations=hard,
                pending_gates=pending,
                verdict=verdict,
                machine_hours=mach_f,
                instrument_cost=_round2(instr_d),
                reagent_cost=_round2(reag_d),
                consumable_cost=_round2(cons_d),
                setup_fee=_round2(setup_d),
                total_cost=total_f,
                booking_windows=windows,
                schedule_hours=sched_f,
                marginal_cost_per_response=mcpr,
            )
        )
    return audits
