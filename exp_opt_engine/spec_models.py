"""Immutable domain value objects, Decimal grid arithmetic, and safe expression checks."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
import operator
import re
from typing import Any, Mapping, Sequence


DEC_ZERO = Decimal("0")
DEC_TOL = Decimal("1e-9")
NUM_TOKEN_RE = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
SLUG_RE = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")


def canonical_key(label: Any) -> str:
    """Normalize parameter or metric identifiers for tolerant matching."""
    raw = str(label or "").strip().lower()
    return SLUG_RE.sub("_", raw).strip("_")


def to_decimal(raw: Any) -> Decimal | None:
    """Parse numeric scalars or numeric-leading strings into exact Decimal."""
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, Decimal):
        return raw if raw.is_finite() else None
    if isinstance(raw, int):
        return Decimal(raw)
    if isinstance(raw, float):
        if not math.isfinite(raw):
            return None
        try:
            return Decimal(str(raw))
        except InvalidOperation:
            return None
    if isinstance(raw, str):
        cleaned = raw.replace(",", "").strip()
        if not cleaned:
            return None
        try:
            val = Decimal(cleaned)
            return val if val.is_finite() else None
        except InvalidOperation:
            hit = NUM_TOKEN_RE.search(cleaned)
            if not hit:
                return None
            try:
                val = Decimal(hit.group(0))
                return val if val.is_finite() else None
            except InvalidOperation:
                return None
    return None


def quantize_money(val: Decimal, places: str = "0.01") -> Decimal:
    """Round Decimal half-up for deterministic accounting."""
    return val.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def dec_to_json(val: Decimal | None, digits: int = 6) -> float | int | None:
    """Convert Decimal to compact JSON-friendly scalar."""
    if val is None:
        return None
    norm = val.normalize()
    if norm == norm.to_integral_value():
        try:
            return int(norm)
        except (ValueError, OverflowError):
            pass
    return round(float(val), digits)


@dataclass(frozen=True, slots=True)
class StatusPalette:
    """Contract-aware status enum mapping preserving native schema semantics."""

    ok: str = "answered"
    partial: str = "partial"
    insufficient: str = "insufficient_evidence"
    infeasible: str = "partial"
    allowed: tuple[str, ...] = ("answered", "partial", "insufficient_evidence")


def resolve_status_palette(case_obj: Mapping[str, Any]) -> StatusPalette:
    """Inspect case output_contract to honor native status enumerations."""
    contract = case_obj.get("output_contract")
    if not isinstance(contract, Mapping):
        return StatusPalette()
    spec = contract.get("status")
    tokens: list[str] = []
    if isinstance(spec, str):
        if "|" in spec or "/" in spec or "," in spec:
            parts = re.split(r"[|/,]", spec)
            tokens = [p.strip().strip("'\"") for p in parts if p.strip()]
    elif isinstance(spec, Mapping):
        for k in ("enum", "allowed", "values", "options"):
            v = spec.get(k)
            if isinstance(v, Sequence) and not isinstance(v, (str, bytes)):
                tokens = [str(x).strip() for x in v if str(x).strip()]
                break
    elif isinstance(spec, Sequence) and not isinstance(spec, (str, bytes)):
        tokens = [str(x).strip() for x in spec if str(x).strip()]

    if not tokens:
        return StatusPalette()

    low_map = {t.lower(): t for t in tokens}
    ok_tok = next(
        (low_map[k] for k in ("answered", "success", "completed", "ok", "complete") if k in low_map),
        tokens[0],
    )
    partial_tok = next(
        (low_map[k] for k in ("partial", "degraded", "incomplete", "infeasible_escalate") if k in low_map),
        ok_tok,
    )
    insuff_tok = next(
        (
            low_map[k]
            for k in ("insufficient_evidence", "insufficient_input", "missing_input", "empty_input", "failed", "partial")
            if k in low_map
        ),
        partial_tok,
    )
    infeas_tok = next(
        (low_map[k] for k in ("infeasible_escalate", "infeasible", "partial") if k in low_map),
        partial_tok,
    )
    return StatusPalette(
        ok=ok_tok,
        partial=partial_tok,
        insufficient=insuff_tok,
        infeasible=infeas_tok,
        allowed=tuple(tokens),
    )


@dataclass(frozen=True, slots=True)
class AxisGrid:
    """Finite experimental factor domain with equipment/material/safety ceilings."""

    name: str
    unit: str | None
    low: Decimal | None
    high: Decimal | None
    step: Decimal | None
    enumerated: tuple[Decimal, ...] = ()
    hardware_floor: Decimal | None = None
    hardware_ceiling: Decimal | None = None
    material_floor: Decimal | None = None
    material_ceiling: Decimal | None = None
    safety_floor: Decimal | None = None
    safety_ceiling: Decimal | None = None
    basis: str = ""
    origin: str = "case.json"

    def effective_bounds(self) -> tuple[Decimal | None, Decimal | None, list[str]]:
        """Intersect nominal domain bounds with hardware, material, and safety limits."""
        floors = [
            (self.low, "domain_min"),
            (self.hardware_floor, "hardware_floor"),
            (self.material_floor, "material_floor"),
            (self.safety_floor, "safety_floor"),
        ]
        ceilings = [
            (self.high, "domain_max"),
            (self.hardware_ceiling, "hardware_ceiling"),
            (self.material_ceiling, "material_ceiling"),
            (self.safety_ceiling, "safety_ceiling"),
        ]
        valid_floors = [(v, tag) for v, tag in floors if v is not None]
        valid_ceilings = [(v, tag) for v, tag in ceilings if v is not None]
        eff_lo = max((v for v, _ in valid_floors), default=None)
        eff_hi = min((v for v, _ in valid_ceilings), default=None)
        binding: list[str] = []
        if eff_lo is not None:
            binding.extend(tag for v, tag in valid_floors if v == eff_lo and tag != "domain_min")
        if eff_hi is not None:
            binding.extend(tag for v, tag in valid_ceilings if v == eff_hi and tag != "domain_max")
        return eff_lo, eff_hi, binding

    def discrete_levels(self, max_points: int = 400) -> tuple[tuple[Decimal, ...], str]:
        """Generate sorted finite grid levels inside the safe effective intersection."""
        eff_lo, eff_hi, _ = self.effective_bounds()
        if self.enumerated:
            kept = tuple(
                v
                for v in sorted(set(self.enumerated))
                if (eff_lo is None or v >= eff_lo - DEC_TOL) and (eff_hi is None or v <= eff_hi + DEC_TOL)
            )
            return kept, "enumerated"
        if eff_lo is None or eff_hi is None:
            return (), "unbounded"
        if eff_lo > eff_hi + DEC_TOL:
            return (), "empty_intersection"
        step = self.step
        origin_mode = "step_grid"
        if step is None or step <= DEC_ZERO:
            span = eff_hi - eff_lo
            step = (span / Decimal(4)) if span > DEC_ZERO else DEC_ZERO
            origin_mode = "auto_5point_grid"
        pts: list[Decimal] = []
        anchor = self.low if self.low is not None else eff_lo
        if step <= DEC_ZERO:
            pts.append(eff_lo)
        else:
            # Align grid to domain anchor + k * step
            k_start = math.ceil(float((eff_lo - anchor - DEC_TOL) / step))
            cur = anchor + step * Decimal(max(k_start, 0))
            while cur < eff_lo - DEC_TOL:
                cur += step
            steps_taken = 0
            while cur <= eff_hi + DEC_TOL and steps_taken < max_points:
                pts.append(cur.normalize())
                cur += step
                steps_taken += 1
            if not pts and eff_lo <= eff_hi + DEC_TOL:
                pts.append(eff_lo.normalize())
        return tuple(sorted(set(pts))), origin_mode

    def check_value(self, raw_val: Decimal) -> list[str]:
        """Audit a single proposed parameter value against domain, ceilings, and step lattice."""
        issues: list[str] = []
        if self.low is not None and raw_val < self.low - DEC_TOL:
            issues.append(f"{self.name}={raw_val} < domain_min({self.low})")
        if self.high is not None and raw_val > self.high + DEC_TOL:
            issues.append(f"{self.name}={raw_val} > domain_max({self.high})")
        limit_pairs = (
            (self.hardware_floor, True, "hardware_floor"),
            (self.material_floor, True, "material_floor"),
            (self.safety_floor, True, "safety_floor"),
            (self.hardware_ceiling, False, "hardware_ceiling"),
            (self.material_ceiling, False, "material_ceiling"),
            (self.safety_ceiling, False, "safety_ceiling"),
        )
        for bound, is_floor, tag in limit_pairs:
            if bound is None:
                continue
            if is_floor and raw_val < bound - DEC_TOL:
                issues.append(f"{self.name}={raw_val} < {tag}({bound})")
            if not is_floor and raw_val > bound + DEC_TOL:
                issues.append(f"{self.name}={raw_val} > {tag}({bound})")
        if self.enumerated:
            if not any(abs(raw_val - lv) <= DEC_TOL for lv in self.enumerated):
                issues.append(f"{self.name}={raw_val} not in enumerated levels")
        elif self.step is not None and self.step > DEC_ZERO and self.low is not None:
            offset = raw_val - self.low
            rem = abs(offset % self.step)
            dist = min(rem, abs(self.step - rem))
            if dist > Decimal("1e-6"):
                issues.append(f"{self.name}={raw_val} off step grid (anchor={self.low}, step={self.step})")
        return issues


@dataclass(frozen=True, slots=True)
class BoundClause:
    """Single-factor constraint clause extracted from constraints/limits."""

    parameter: str
    op: str | None
    threshold: Decimal | None
    low: Decimal | None = None
    high: Decimal | None = None
    label: str = ""
    origin: str = "case.json"

    def satisfied_by(self, val: Decimal) -> bool:
        if self.low is not None and val < self.low - DEC_TOL:
            return False
        if self.high is not None and val > self.high + DEC_TOL:
            return False
        if self.op and self.threshold is not None:
            return compare_decimal(val, self.op, self.threshold)
        return True


def compare_decimal(lhs: Decimal, op: str, rhs: Decimal) -> bool:
    """Compare two Decimals with tolerance under canonical comparison symbols."""
    norm = op.strip().lower()
    match norm:
        case "<" | "lt":
            return lhs < rhs - DEC_TOL
        case "<=" | "le" | "lte":
            return lhs <= rhs + DEC_TOL
        case ">" | "gt":
            return lhs > rhs + DEC_TOL
        case ">=" | "ge" | "gte":
            return lhs >= rhs - DEC_TOL
        case "=" | "==" | "eq":
            return abs(lhs - rhs) <= DEC_TOL
        case "!=" | "<>" | "ne" | "neq":
            return abs(lhs - rhs) > DEC_TOL
        case _:
            return True


@dataclass(frozen=True, slots=True)
class ExclusionCondition:
    parameter: str
    op: str
    value: Decimal


@dataclass(frozen=True, slots=True)
class ExclusionRule:
    """Multi-factor mutual exclusion rule: triggers when ALL conditions hold simultaneously."""

    rule_id: str
    description: str
    conditions: tuple[ExclusionCondition, ...]
    downgrade_hint: str = ""

    def triggered_by(self, assignment: Mapping[str, Decimal]) -> bool:
        if not self.conditions:
            return False
        key_lookup = {canonical_key(k): v for k, v in assignment.items()}
        for cond in self.conditions:
            val = key_lookup.get(canonical_key(cond.parameter))
            if val is None:
                return False
            if not compare_decimal(val, cond.op, cond.value):
                return False
        return True


class _SafeAlgebraVisitor(ast.NodeVisitor):
    """AST-whitelisted arithmetic/comparison evaluator (strictly forbids eval/calls/attrs)."""

    _BIN_OPS = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Pow: operator.pow,
    }
    _UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
    _CMP_OPS = {
        ast.Lt: "<",
        ast.LtE: "<=",
        ast.Gt: ">",
        ast.GtE: ">=",
        ast.Eq: "==",
        ast.NotEq: "!=",
    }

    def __init__(self, env: Mapping[str, Decimal]) -> None:
        self._env = {canonical_key(k): v for k, v in env.items()}

    def eval_bool(self, expr: str) -> bool | None:
        try:
            tree = ast.parse(expr.strip(), mode="eval")
            out = self.visit(tree.body)
            return bool(out) if isinstance(out, bool) else None
        except Exception:
            return None

    def visit_Constant(self, node: ast.Constant) -> Decimal:
        dec = to_decimal(node.value)
        if dec is None:
            raise ValueError("non-numeric constant")
        return dec

    def visit_Name(self, node: ast.Name) -> Decimal:
        key = canonical_key(node.id)
        if key not in self._env:
            raise KeyError(node.id)
        return self._env[key]

    def visit_UnaryOp(self, node: ast.UnaryOp) -> Decimal:
        fn = self._UNARY_OPS.get(type(node.op))
        if fn is None:
            raise ValueError("unsupported unary op")
        return fn(self.visit(node.operand))

    def visit_BinOp(self, node: ast.BinOp) -> Decimal:
        fn = self._BIN_OPS.get(type(node.op))
        if fn is None:
            raise ValueError("unsupported binop")
        left = self.visit(node.left)
        right = self.visit(node.right)
        if isinstance(node.op, ast.Div) and abs(right) <= DEC_TOL:
            raise ZeroDivisionError("division by zero in coupled constraint")
        if isinstance(node.op, ast.Pow):
            return Decimal(str(float(left) ** float(right)))
        return fn(left, right)

    def visit_Compare(self, node: ast.Compare) -> bool:
        left = self.visit(node.left)
        for op_node, comp_node in zip(node.ops, node.comparators):
            sym = self._CMP_OPS.get(type(op_node))
            if sym is None:
                raise ValueError("unsupported comparator")
            right = self.visit(comp_node)
            if not compare_decimal(left, sym, right):
                return False
            left = right
        return True

    def generic_visit(self, node: ast.AST) -> Any:
        raise ValueError(f"disallowed AST node: {type(node).__name__}")


@dataclass(frozen=True, slots=True)
class CoupledInequality:
    """Coupled multi-factor algebraic inequality (e.g., temp * time <= 3400)."""

    rule_id: str
    expression: str
    description: str = ""

    def satisfied_by(self, assignment: Mapping[str, Decimal]) -> bool | None:
        return _SafeAlgebraVisitor(assignment).eval_bool(self.expression)


@dataclass(frozen=True, slots=True)
class ObjectiveSpec:
    name: str
    direction: str = "maximize"
    unit: str | None = None
    target: Decimal | None = None
    inferred: bool = False
    origin: str = "case.json"


@dataclass(frozen=True, slots=True)
class ObservationPoint:
    row_index: int
    parameters: dict[str, Decimal]
    responses: dict[str, Decimal]
    origin: str = "case.json"


@dataclass(frozen=True, slots=True)
class ResourceSchedule:
    """Unified prospective resource/price/booking contract & per-run budget parameters."""

    currency: str | None = None
    budget_limit: Decimal | None = None
    schedule_limit_hours: Decimal | None = None
    max_booking_windows: int | None = None
    samples_per_window: int | None = None
    instrument_rate_per_hour: Decimal | None = None
    hours_per_sample: Decimal | None = None
    reagent_gas_per_sample: Decimal | None = None
    consumable_per_sample: Decimal | None = None
    setup_fee: Decimal | None = None
    cost_per_run: Decimal | None = None
    max_runs: int | None = None
    disclaimer: str = ""
    origin: str = "case.json"

    def variable_cost_per_sample(self) -> Decimal | None:
        if self.cost_per_run is not None:
            return self.cost_per_run
        components: list[Decimal] = []
        if self.instrument_rate_per_hour is not None and self.hours_per_sample is not None:
            components.append(self.instrument_rate_per_hour * self.hours_per_sample)
        if self.reagent_gas_per_sample is not None:
            components.append(self.reagent_gas_per_sample)
        if self.consumable_per_sample is not None:
            components.append(self.consumable_per_sample)
        if not components:
            return None
        return sum(components, DEC_ZERO)

    def price_plan(self, sample_count: int) -> dict[str, Any]:
        """Exact Decimal breakdown of cost, instrument hours, and booking windows."""
        n = max(int(sample_count), 0)
        n_dec = Decimal(n)
        inst_cost = (
            quantize_money(self.instrument_rate_per_hour * self.hours_per_sample * n_dec)
            if (self.instrument_rate_per_hour is not None and self.hours_per_sample is not None)
            else None
        )
        reagent_cost = (
            quantize_money(self.reagent_gas_per_sample * n_dec)
            if self.reagent_gas_per_sample is not None
            else None
        )
        consumable_cost = (
            quantize_money(self.consumable_per_sample * n_dec)
            if self.consumable_per_sample is not None
            else None
        )
        setup = quantize_money(self.setup_fee) if self.setup_fee is not None else DEC_ZERO
        if self.cost_per_run is not None and inst_cost is None and reagent_cost is None and consumable_cost is None:
            total_cost: Decimal | None = quantize_money(self.cost_per_run * n_dec + setup)
            formula = f"{n} * {self.cost_per_run} + {setup} = {total_cost}"
        elif any(x is not None for x in (inst_cost, reagent_cost, consumable_cost)):
            parts = [x for x in (inst_cost, reagent_cost, consumable_cost) if x is not None]
            total_cost = quantize_money(sum(parts, DEC_ZERO) + setup)
            formula = (
                f"instrument({inst_cost or 0}) + reagent({reagent_cost or 0}) + "
                f"consumable({consumable_cost or 0}) + setup({setup}) = {total_cost}"
            )
        else:
            total_cost = None
            formula = "unit_cost_missing"

        total_hours = (
            quantize_money(self.hours_per_sample * n_dec)
            if self.hours_per_sample is not None
            else None
        )
        windows = (
            math.ceil(n / self.samples_per_window)
            if (self.samples_per_window and self.samples_per_window > 0 and n > 0)
            else (0 if n == 0 else None)
        )
        within_budget = (
            (total_cost <= self.budget_limit + DEC_TOL)
            if (total_cost is not None and self.budget_limit is not None)
            else None
        )
        within_hours = (
            (total_hours <= self.schedule_limit_hours + DEC_TOL)
            if (total_hours is not None and self.schedule_limit_hours is not None)
            else None
        )
        within_windows = (
            (windows <= self.max_booking_windows)
            if (windows is not None and self.max_booking_windows is not None)
            else None
        )
        within_runs = (n <= self.max_runs) if self.max_runs is not None else None

        return {
            "sample_count": n,
            "currency": self.currency,
            "instrument_cost": dec_to_json(inst_cost, 2),
            "reagent_gas_cost": dec_to_json(reagent_cost, 2),
            "consumable_cost": dec_to_json(consumable_cost, 2),
            "setup_fee": dec_to_json(setup, 2) if self.setup_fee is not None else 0,
            "total_cost": dec_to_json(total_cost, 2),
            "budget_limit": dec_to_json(self.budget_limit, 2),
            "budget_margin": dec_to_json(self.budget_limit - total_cost, 2)
            if (total_cost is not None and self.budget_limit is not None)
            else None,
            "within_budget": within_budget,
            "total_hours": dec_to_json(total_hours, 2),
            "schedule_limit_hours": dec_to_json(self.schedule_limit_hours, 2),
            "within_hours": within_hours,
            "booking_windows": windows,
            "max_booking_windows": self.max_booking_windows,
            "samples_per_window": self.samples_per_window,
            "within_windows": within_windows,
            "max_runs": self.max_runs,
            "within_runs": within_runs,
            "arithmetic_formula": formula,
        }


@dataclass(frozen=True, slots=True)
class PlanProposal:
    """Versioned candidate plan in a prospective parameter optimization case."""

    version_id: str
    label: str
    sample_count: int
    parameters: dict[str, Decimal]
    expected_response: Decimal | None = None
    response_map: dict[str, Decimal] = field(default_factory=dict)
    controls: tuple[str, ...] = ()
    safety_prerequisites: tuple[str, ...] = ()
    equipment_status: dict[str, str] = field(default_factory=dict)
    notes: str = ""
