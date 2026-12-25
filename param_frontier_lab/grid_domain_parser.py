"""Source ingestion and finite-domain normalization for ParamFrontierLab."""
from __future__ import annotations

import contextlib
import csv
import io
import json
import math
import re
import sys
import warnings
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

sys.dont_write_bytecode = True

_NUMBER_TOKEN = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_BUDGET_HINT = re.compile(
    r"(?:budget|cost\s+cap|预算)[^0-9]{0,24}(?:<=|≤|cap|limit|上限)?\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(USD|EUR|CNY|RMB|元|\$)?",
    re.IGNORECASE,
)
_QUOTE_SALIENT = re.compile(
    r"(?:ceiling|threshold|limit|infeasible|mutual|exclusion|coking|leach|relief|pressure|window|slot|booking|budget|"
    r"usd|eur|cny|ehs|irb|control|replicate|safety|downgrade|escalat|prospective|sop|surrogate|pareto|"
    r"耐温|阈值|不可行|互斥|预约|预算|审批|对照|降级)",
    re.IGNORECASE,
)
_IGNORED_NAMES = frozenset({"desktop.ini", "thumbs.db", ".ds_store"})


class IntakeHealth(str, Enum):
    HEALTHY = "ok"
    MISSING_INPUT = "missing_input"
    EMPTY_INPUT = "empty_input"


class ObjectiveGoal(str, Enum):
    MAXIMIZE = "maximize"
    MINIMIZE = "minimize"


@dataclass(frozen=True, slots=True)
class FactorAxis:
    name: str
    unit: str
    min_val: float | None
    max_val: float | None
    step_size: float | None
    explicit_levels: tuple[float, ...]
    effective_min: float | None
    effective_max: float | None
    safety_ceiling: float | None
    basis: str


@dataclass(frozen=True, slots=True)
class CoupledInequality:
    rule_id: str
    expression: str
    description: str


@dataclass(frozen=True, slots=True)
class MutexClause:
    parameter: str
    operator: str
    threshold: float


@dataclass(frozen=True, slots=True)
class MutexRule:
    rule_id: str
    description: str
    clauses: tuple[MutexClause, ...]


@dataclass(frozen=True, slots=True)
class CostTariff:
    currency: str
    budget_limit: float | None
    schedule_limit_hours: float | None
    max_booking_windows: int | None
    max_runs: int | None
    samples_per_window: int
    instrument_rate_per_hour: float
    hours_per_sample: float
    reagent_gas_per_sample: float
    consumable_per_sample: float
    setup_fee: float
    flat_cost_per_run: float | None


@dataclass(frozen=True, slots=True)
class ObjectiveAxis:
    name: str
    unit: str
    goal: ObjectiveGoal
    inferred: bool = False


@dataclass(frozen=True, slots=True)
class HistoricalTrial:
    trial_id: str
    factors: dict[str, float]
    responses: dict[str, float]
    origin: str


@dataclass(frozen=True, slots=True)
class VersionProposal:
    version_id: str
    label: str
    sample_count: int
    expected_response: float | None
    parameters: dict[str, Any]
    controls: tuple[str, ...]
    safety_gates: tuple[str, ...]
    equipment_status: dict[str, str]


@dataclass(frozen=True, slots=True)
class EvidenceQuote:
    source: str
    location: str
    quote: str


@dataclass(slots=True)
class CaseIntakeBundle:
    case_id: str
    health: IntakeHealth
    task_summary: str
    source_files: list[str]
    output_contract: dict[str, Any]
    tariff: CostTariff
    axes: list[FactorAxis]
    coupled_rules: list[CoupledInequality]
    mutex_rules: list[MutexRule]
    objectives: list[ObjectiveAxis]
    trials: list[HistoricalTrial]
    proposals: list[VersionProposal]
    quote_bank: list[EvidenceQuote]
    file_texts: dict[str, str]
    notes: list[str] = field(default_factory=list)

    def to_serializable(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "health": self.health.value,
            "task_summary": self.task_summary,
            "source_files": list(self.source_files),
            "output_contract": dict(self.output_contract),
            "tariff": asdict(self.tariff),
            "axes": [asdict(a) for a in self.axes],
            "coupled_rules": [asdict(c) for c in self.coupled_rules],
            "mutex_rules": [
                {
                    "rule_id": m.rule_id,
                    "description": m.description,
                    "clauses": [asdict(cl) for cl in m.clauses],
                }
                for m in self.mutex_rules
            ],
            "objectives": [
                {"name": o.name, "unit": o.unit, "goal": o.goal.value, "inferred": o.inferred}
                for o in self.objectives
            ],
            "trials": [asdict(t) for t in self.trials],
            "proposals": [
                {
                    "version_id": p.version_id,
                    "label": p.label,
                    "sample_count": p.sample_count,
                    "expected_response": p.expected_response,
                    "parameters": dict(p.parameters),
                    "controls": list(p.controls),
                    "safety_gates": list(p.safety_gates),
                    "equipment_status": dict(p.equipment_status),
                }
                for p in self.proposals
            ],
            "quote_bank": [asdict(q) for q in self.quote_bank],
            "file_texts": dict(self.file_texts),
            "notes": list(self.notes),
        }


def parse_float(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) else None
    found = _NUMBER_TOKEN.search(str(raw).replace(",", ""))
    if not found:
        return None
    try:
        val = float(found.group(0))
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def pick_key(record: Mapping[str, Any], aliases: Sequence[str]) -> Any:
    lowered = {str(k).strip().lower(): v for k, v in record.items() if v is not None}
    for alias in aliases:
        target = alias.lower()
        if target in lowered:
            return lowered[target]
    return None


def _extract_pdf_segments(path: Path) -> tuple[str, list[tuple[str, str]]]:
    pages: list[tuple[str, str]] = []
    err_sink = io.StringIO()
    with warnings.catch_warnings(), contextlib.redirect_stderr(err_sink):
        warnings.simplefilter("ignore")
        try:
            import fitz  # type: ignore[import-not-found]
        except ImportError:
            fitz = None
        if fitz is not None:
            try:
                with contextlib.suppress(Exception):
                    fitz.TOOLS.mupdf_display_errors(False)
                with fitz.open(str(path)) as handle:
                    for page_num, page in enumerate(handle, start=1):
                        text = (page.get_text("text") or "").strip()
                        if text:
                            pages.append((f"p.{page_num}", text))
            except Exception:
                pages = []

        if not pages:
            try:
                from pypdf import PdfReader  # type: ignore[import-not-found]
            except ImportError:
                PdfReader = None
            if PdfReader is not None:
                try:
                    reader = PdfReader(str(path))
                    for page_num, page in enumerate(reader.pages, start=1):
                        text = (page.extract_text() or "").strip()
                        if text:
                            pages.append((f"p.{page_num}", text))
                except Exception:
                    pages = []
    return "\n\n".join(body for _, body in pages), pages


def _extract_xlsx_segments(path: Path) -> tuple[str, list[tuple[str, str]]]:
    try:
        import openpyxl  # type: ignore[import-not-found]
    except ImportError:
        return "", []
    lines: list[tuple[str, str]] = []
    try:
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        try:
            for sheet in wb.worksheets:
                for r_idx, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                    vals = [str(cell).strip() for cell in row if cell is not None and str(cell).strip()]
                    if vals:
                        lines.append((f"{sheet.title}!R{r_idx}", ", ".join(vals)))
                    if r_idx >= 120:
                        break
        finally:
            wb.close()
    except Exception:
        return "", []
    return "\n".join(body for _, body in lines), lines


def _extract_docx_segments(path: Path) -> tuple[str, list[tuple[str, str]]]:
    try:
        import docx  # type: ignore[import-not-found]
    except ImportError:
        return "", []
    lines: list[tuple[str, str]] = []
    try:
        document = docx.Document(str(path))
        for idx, para in enumerate(document.paragraphs, start=1):
            text = (para.text or "").strip()
            if text:
                lines.append((f"para{idx}", text))
    except Exception:
        return "", []
    return "\n".join(body for _, body in lines), lines


def read_material_file(path: Path) -> tuple[str, list[tuple[str, str]]]:
    suffix = path.suffix.lower()
    match suffix:
        case ".pdf":
            return _extract_pdf_segments(path)
        case ".xlsx":
            return _extract_xlsx_segments(path)
        case ".docx":
            return _extract_docx_segments(path)
        case ".csv" | ".tsv":
            raw = path.read_text(encoding="utf-8-sig", errors="replace")
            segs = [
                (f"row{idx}", line.strip())
                for idx, line in enumerate(raw.splitlines()[:80], start=1)
                if len(line.strip()) >= 3
            ]
            return raw, segs
        case ".json":
            raw = path.read_text(encoding="utf-8-sig", errors="replace")
            segs = [
                (f"L{idx}", line.strip())
                for idx, line in enumerate(raw.splitlines()[:100], start=1)
                if len(line.strip()) >= 10
            ]
            return raw, segs
        case ".md" | ".txt" | ".yaml" | ".yml" | ".tex" | ".bib" | ".rst" | "":
            raw = path.read_text(encoding="utf-8-sig", errors="replace")
            segs = [
                (f"L{idx}", line.strip())
                for idx, line in enumerate(raw.splitlines()[:500], start=1)
                if len(line.strip()) >= 4
            ]
            return raw, segs
        case _:
            return "", []


def _iter_input_files(root: Path) -> Iterator[Path]:
    for candidate in sorted(root.rglob("*")):
        if not candidate.is_file():
            continue
        if candidate.name.startswith(".") or candidate.name.lower() in _IGNORED_NAMES:
            continue
        yield candidate


def _extract_tariff(docs: Sequence[dict[str, Any]], full_corpus: str) -> CostTariff:
    merged: dict[str, Any] = {}
    nested_keys = (
        "prospective_resource_contract",
        "prospective_contract",
        "resource_contract",
        "pricing_contract",
        "booking_contract",
        "budget",
        "pricing",
        "resources",
        "schedule",
    )
    direct_keys = (
        "currency",
        "budget_limit",
        "max_budget",
        "budget_cap",
        "limit",
        "schedule_limit_hours",
        "max_duration_hours",
        "max_hours",
        "max_booking_windows",
        "max_booking_slots",
        "max_runs",
        "samples_per_window",
        "samples_per_slot",
        "instrument_rate_per_hour",
        "machine_hourly_rate",
        "hourly_rate",
        "hours_per_sample",
        "hours_per_run",
        "reagent_gas_per_sample",
        "reagent_cost_per_run",
        "consumable_per_sample",
        "consumable_cost_per_run",
        "setup_fee",
        "fixed_setup_cost",
        "cost_per_run",
    )
    for doc in docs:
        for sec in nested_keys:
            block = doc.get(sec)
            if isinstance(block, dict):
                for key, val in block.items():
                    if val is not None and key not in merged:
                        merged[key] = val
        for dkey in direct_keys:
            if doc.get(dkey) is not None and dkey not in merged:
                merged[dkey] = doc[dkey]

    currency = str(pick_key(merged, ("currency", "price_currency")) or "USD").strip()
    budget_cap = parse_float(pick_key(merged, ("budget_limit", "max_budget", "budget_cap", "limit", "budget")))
    if budget_cap is None:
        hint = _BUDGET_HINT.search(full_corpus)
        if hint:
            budget_cap = parse_float(hint.group(1))
            sym = (hint.group(2) or "").strip()
            match sym:
                case "$":
                    currency = "USD"
                case "元" | "RMB" | "rmb":
                    currency = "CNY"
                case s if s:
                    currency = s.upper()

    slots_val = parse_float(pick_key(merged, ("max_booking_windows", "max_booking_slots", "booking_slots", "max_slots")))
    runs_val = parse_float(pick_key(merged, ("max_runs", "max_trials", "max_samples")))
    spw_val = parse_float(pick_key(merged, ("samples_per_window", "samples_per_slot", "throughput_per_slot")))

    return CostTariff(
        currency=currency,
        budget_limit=budget_cap,
        schedule_limit_hours=parse_float(
            pick_key(merged, ("schedule_limit_hours", "max_duration_hours", "max_hours", "time_limit_hours"))
        ),
        max_booking_windows=int(slots_val) if slots_val is not None else None,
        max_runs=int(runs_val) if runs_val is not None else None,
        samples_per_window=max(1, int(spw_val)) if spw_val is not None else 1,
        instrument_rate_per_hour=parse_float(
            pick_key(merged, ("instrument_rate_per_hour", "machine_hourly_rate", "hourly_rate", "equipment_rate"))
        )
        or 0.0,
        hours_per_sample=parse_float(
            pick_key(merged, ("hours_per_sample", "machine_hours_per_run", "hours_per_run", "run_hours"))
        )
        or 1.0,
        reagent_gas_per_sample=parse_float(
            pick_key(merged, ("reagent_gas_per_sample", "reagent_cost_per_run", "reagent_unit_cost"))
        )
        or 0.0,
        consumable_per_sample=parse_float(
            pick_key(merged, ("consumable_per_sample", "consumable_cost_per_run", "consumable_unit_cost"))
        )
        or 0.0,
        setup_fee=parse_float(pick_key(merged, ("setup_fee", "fixed_setup_cost", "calibration_fee"))) or 0.0,
        flat_cost_per_run=parse_float(pick_key(merged, ("cost_per_run", "unit_run_cost"))),
    )


def _extract_axes_and_rules(
    docs: Sequence[dict[str, Any]],
) -> tuple[list[FactorAxis], list[CoupledInequality], list[MutexRule]]:
    raw_axes: list[dict[str, Any]] = []
    coupled: list[CoupledInequality] = []
    mutexes: list[MutexRule] = []
    axis_extra_caps: dict[str, list[tuple[str, float]]] = {}

    for doc in docs:
        for key in ("finite_domains", "parameter_domains", "parameters", "variables", "factors", "operating_limits", "bounds"):
            block = doc.get(key)
            if isinstance(block, list):
                raw_axes.extend(item for item in block if isinstance(item, dict))
            elif isinstance(block, dict):
                raw_axes.extend({"name": str(k), **v} for k, v in block.items() if isinstance(v, dict))

        for key in ("coupled_constraints", "constraints", "safety_rules", "rules", "limits"):
            block = doc.get(key)
            if not isinstance(block, list):
                continue
            for idx, item in enumerate(block, start=1):
                if isinstance(item, str) and any(op in item for op in ("<=", ">=", "<", ">")):
                    coupled.append(CoupledInequality(f"RULE-{idx}", item.strip(), item.strip()))
                    continue
                if not isinstance(item, dict):
                    continue
                expr = pick_key(item, ("expression", "expr", "formula", "inequality"))
                if isinstance(expr, str) and expr.strip():
                    rid = str(pick_key(item, ("id", "rule_id", "name")) or f"RULE-{idx}")
                    desc = str(pick_key(item, ("description", "note", "reason")) or expr.strip())
                    coupled.append(CoupledInequality(rid, expr.strip(), desc))
                    continue
                pname = pick_key(item, ("parameter", "variable", "factor", "name"))
                op = str(pick_key(item, ("op", "operator")) or "").strip()
                thresh = parse_float(pick_key(item, ("value", "threshold", "limit", "bound")))
                if isinstance(pname, str) and op in {"<=", "<", ">=", ">"} and thresh is not None:
                    axis_extra_caps.setdefault(pname.strip(), []).append((op, thresh))

        for key in ("mutual_exclusions", "forbidden_combinations", "exclusions", "incompatibilities"):
            block = doc.get(key)
            if not isinstance(block, list):
                continue
            for idx, item in enumerate(block, start=1):
                if not isinstance(item, dict):
                    continue
                raw_clauses = item.get("conditions")
                if not isinstance(raw_clauses, list) or not raw_clauses:
                    continue
                parsed_clauses: list[MutexClause] = []
                for clause in raw_clauses:
                    if not isinstance(clause, dict):
                        continue
                    param = str(pick_key(clause, ("parameter", "name", "variable")) or "").strip()
                    op = str(pick_key(clause, ("op", "operator")) or ">=").strip()
                    val = parse_float(pick_key(clause, ("value", "threshold")))
                    if param and val is not None:
                        parsed_clauses.append(MutexClause(param, op, val))
                if parsed_clauses:
                    rid = str(pick_key(item, ("id", "rule_id", "name")) or f"MX-{idx}")
                    desc = str(pick_key(item, ("description", "note", "reason")) or "Mutual exclusion rule")
                    mutexes.append(MutexRule(rid, desc, tuple(parsed_clauses)))

    axes: list[FactorAxis] = []
    seen_names: set[str] = set()
    for idx, item in enumerate(raw_axes, start=1):
        name = str(pick_key(item, ("name", "parameter", "id", "variable")) or f"factor_{idx}").strip()
        if name in seen_names:
            continue
        seen_names.add(name)

        lo = parse_float(pick_key(item, ("min_val", "lower_bound", "min", "lb")))
        hi = parse_float(pick_key(item, ("max_val", "upper_bound", "max", "ub")))
        span = pick_key(item, ("range", "bounds", "domain"))
        if isinstance(span, (list, tuple)) and len(span) >= 2:
            lo = parse_float(span[0]) if lo is None else lo
            hi = parse_float(span[1]) if hi is None else hi

        raw_levels = pick_key(item, ("values", "levels", "allowed", "grid"))
        levels: tuple[float, ...] = ()
        if isinstance(raw_levels, (list, tuple)):
            extracted = [v for v in (parse_float(x) for x in raw_levels) if v is not None]
            levels = tuple(sorted(set(extracted)))
            if levels:
                lo = levels[0] if lo is None else lo
                hi = levels[-1] if hi is None else hi

        hw_lo = parse_float(pick_key(item, ("hardware_floor", "equipment_min", "safety_floor")))
        hw_hi = parse_float(pick_key(item, ("hardware_ceiling", "equipment_limit", "equipment_max")))
        mat_hi = parse_float(pick_key(item, ("material_ceiling", "material_thermal_limit", "thermal_limit", "material_limit")))
        saf_hi = parse_float(pick_key(item, ("safety_ceiling", "safety_limit", "safety_threshold", "biosafety_limit")))

        lows = [v for v in (lo, hw_lo) if v is not None]
        highs = [v for v in (hi, hw_hi, mat_hi, saf_hi) if v is not None]
        for op, thresh in axis_extra_caps.get(name, ()):
            if op in {">=", ">"}:
                lows.append(thresh)
            elif op in {"<=", "<"}:
                highs.append(thresh)

        eff_lo = max(lows) if lows else lo
        eff_hi = min(highs) if highs else hi
        axes.append(
            FactorAxis(
                name=name,
                unit=str(pick_key(item, ("unit", "units")) or "").strip(),
                min_val=lo,
                max_val=hi,
                step_size=parse_float(pick_key(item, ("step_size", "step", "increment", "grid_step"))),
                explicit_levels=levels,
                effective_min=eff_lo,
                effective_max=eff_hi,
                safety_ceiling=saf_hi,
                basis=str(pick_key(item, ("constraint_basis", "provenance", "safety_note", "note", "basis")) or "").strip(),
            )
        )
    return axes, coupled, mutexes


def _extract_objectives(docs: Sequence[dict[str, Any]]) -> list[ObjectiveAxis]:
    out: list[ObjectiveAxis] = []
    seen: set[str] = set()
    for doc in docs:
        for key in ("objectives", "responses", "metrics", "targets"):
            block = doc.get(key)
            if not isinstance(block, list):
                continue
            for item in block:
                if not isinstance(item, dict):
                    continue
                name = str(pick_key(item, ("name", "metric", "response", "id")) or "").strip()
                if not name or name in seen:
                    continue
                seen.add(name)
                raw_dir = str(pick_key(item, ("direction", "goal", "sense")) or "").strip().lower()
                inferred = False
                if raw_dir in {"min", "minimize", "minimise", "lower"}:
                    goal = ObjectiveGoal.MINIMIZE
                elif raw_dir in {"max", "maximize", "maximise", "higher"}:
                    goal = ObjectiveGoal.MAXIMIZE
                else:
                    goal = ObjectiveGoal.MINIMIZE if any(w in name.lower() for w in ("cost", "energy", "error", "loss", "impurity", "variance")) else ObjectiveGoal.MAXIMIZE
                    inferred = True
                out.append(ObjectiveAxis(name=name, unit=str(pick_key(item, ("unit", "units")) or "").strip(), goal=goal, inferred=inferred))
    return out


def _extract_trials(
    docs: Sequence[dict[str, Any]],
    axes: Sequence[FactorAxis],
    objectives: list[ObjectiveAxis],
    file_texts: Mapping[str, str],
) -> list[HistoricalTrial]:
    axis_names = {a.name for a in axes}
    obj_names = {o.name for o in objectives}
    trials: list[HistoricalTrial] = []
    seen_sig: set[tuple[tuple[str, float], ...]] = set()

    def _consume_row(row: Mapping[str, Any], origin: str, fallback_id: str) -> None:
        factors: dict[str, float] = {}
        responses: dict[str, float] = {}
        tid = str(pick_key(row, ("trial_id", "run_id", "id", "sample_id")) or fallback_id)
        for k, v in row.items():
            ck = str(k).strip()
            fv = parse_float(v)
            if fv is None:
                continue
            if ck in axis_names:
                factors[ck] = fv
            elif ck in obj_names:
                responses[ck] = fv
            elif ck.lower() not in {"trial_id", "run_id", "id", "index", "replicate", "batch"}:
                responses[ck] = fv
        if not factors or not responses:
            return
        sig = tuple(sorted((k, round(v, 6)) for k, v in factors.items())) + tuple(
            sorted((f"R:{k}", round(v, 6)) for k, v in responses.items())
        )
        if sig in seen_sig:
            return
        seen_sig.add(sig)
        trials.append(HistoricalTrial(trial_id=tid, factors=factors, responses=responses, origin=origin))

    for doc in docs:
        for key in ("observations", "historical_observations", "runs", "pilot_runs", "data", "measurements"):
            block = doc.get(key)
            if isinstance(block, list):
                for idx, row in enumerate(block, start=1):
                    if isinstance(row, dict):
                        _consume_row(row, "case.json", f"OBS-{idx:02d}")

    for rel, txt in sorted(file_texts.items()):
        if not rel.lower().endswith((".csv", ".tsv")):
            continue
        delim = "\t" if rel.lower().endswith(".tsv") else ","
        try:
            reader = csv.DictReader(io.StringIO(txt), delimiter=delim)
            for idx, row in enumerate(reader, start=1):
                if row:
                    _consume_row(row, rel, f"CSV-{idx:02d}")
        except Exception:
            continue

    if not objectives and trials:
        first_resp = next(iter(trials[0].responses.keys()), None)
        if first_resp:
            goal = ObjectiveGoal.MINIMIZE if any(w in first_resp.lower() for w in ("cost", "energy", "loss", "error")) else ObjectiveGoal.MAXIMIZE
            objectives.append(ObjectiveAxis(name=first_resp, unit="", goal=goal, inferred=True))
    return trials


def _extract_proposals(docs: Sequence[dict[str, Any]]) -> list[VersionProposal]:
    raw_plans: list[dict[str, Any]] = []
    for doc in docs:
        for key in ("candidate_plans", "plans", "versioned_plans", "plan_versions", "protocols"):
            block = doc.get(key)
            if isinstance(block, list) and block and isinstance(block[0], dict):
                raw_plans = [x for x in block if isinstance(x, dict)]
                break
        if raw_plans:
            break

    proposals: list[VersionProposal] = []
    for idx, item in enumerate(raw_plans, start=1):
        vid = str(pick_key(item, ("version_id", "plan_id", "id", "version", "name")) or f"plan_v{idx}").strip()
        label = str(pick_key(item, ("label", "title", "description", "name")) or vid).strip()
        n_val = parse_float(pick_key(item, ("sample_count", "n_runs", "runs", "samples", "n_samples")))
        sample_count = max(0, int(round(n_val))) if n_val is not None else 4
        exp_resp = parse_float(
            pick_key(item, ("expected_response_score", "predicted_response", "expected_yield", "target_score", "response_estimate"))
        )
        raw_params = pick_key(item, ("parameters", "params", "settings"))
        if isinstance(raw_params, dict):
            params = dict(raw_params)
        elif isinstance(raw_params, list):
            params = {str(p["name"]): p.get("value") for p in raw_params if isinstance(p, dict) and p.get("name")}
        else:
            params = {}
        ctrls = tuple(str(x) for x in (pick_key(item, ("controls_specified", "controls")) or ()))
        gates = tuple(str(x) for x in (pick_key(item, ("safety_prerequisites", "safety", "ethics_safety", "approvals")) or ()))
        eq_raw = pick_key(item, ("equipment_status", "resources_status", "equipment"))
        eq_map = {str(k): str(v) for k, v in eq_raw.items()} if isinstance(eq_raw, dict) else {}
        proposals.append(
            VersionProposal(
                version_id=vid,
                label=label,
                sample_count=sample_count,
                expected_response=exp_resp,
                parameters=params,
                controls=ctrls,
                safety_gates=gates,
                equipment_status=eq_map,
            )
        )
    return proposals


def _harvest_verbatim_quotes(segments: Sequence[tuple[str, str, str]], cap: int = 14) -> list[EvidenceQuote]:
    prefer_non_case = any(fn != "case.json" for fn, _, _ in segments)
    scored: list[tuple[int, str, str, str]] = []
    seen_lower: set[str] = set()

    for rel, loc, text in segments:
        if prefer_non_case and rel == "case.json":
            continue
        collapsed = " ".join((text or "").split())
        chunks = re.split(r"(?<=[.。!?])\s+", collapsed) if len(collapsed) > 205 else [collapsed]
        for chunk in chunks:
            quote = chunk.strip().lstrip("-*• ").strip()
            if not (24 <= len(quote) <= 205) or quote.startswith(("#", "{", "}", "[", "]", '"')):
                continue
            key = quote.lower()
            if key in seen_lower:
                continue
            seen_lower.add(key)
            source_bonus = 3 if rel.lower().endswith(".pdf") else (2 if not rel.endswith(".json") and rel.lower() != "task.md" else 0)
            score = len(_QUOTE_SALIENT.findall(quote)) * 3 + (2 if re.search(r"\d", quote) else 0) + source_bonus
            if score >= 2:
                scored.append((score, rel, loc, quote))

    scored.sort(key=lambda row: (-row[0], row[1], row[2]))
    return [EvidenceQuote(source=fn, location=loc, quote=q) for _, fn, loc, q in scored[:cap]]


def ingest_case_directory(input_target: Path) -> CaseIntakeBundle:
    """Ingest a case directory or single case.json file into a normalized CaseIntakeBundle."""
    empty_tariff = CostTariff(
        currency="USD",
        budget_limit=None,
        schedule_limit_hours=None,
        max_booking_windows=None,
        max_runs=None,
        samples_per_window=1,
        instrument_rate_per_hour=0.0,
        hours_per_sample=1.0,
        reagent_gas_per_sample=0.0,
        consumable_per_sample=0.0,
        setup_fee=0.0,
        flat_cost_per_run=None,
    )
    target = Path(input_target)
    if not target.exists():
        return CaseIntakeBundle(
            case_id="missing-case",
            health=IntakeHealth.MISSING_INPUT,
            task_summary="",
            source_files=[],
            output_contract={},
            tariff=empty_tariff,
            axes=[],
            coupled_rules=[],
            mutex_rules=[],
            objectives=[],
            trials=[],
            proposals=[],
            quote_bank=[],
            file_texts={},
            notes=[f"Input target does not exist: {target.name}"],
        )

    if target.is_file():
        case_file = target
        input_dir = target.parent
    else:
        input_dir = target
        case_file = input_dir / "case.json"
        if not case_file.is_file() and (input_dir / "input.json").is_file():
            case_file = input_dir / "input.json"

    case_doc: dict[str, Any] = {}
    notes: list[str] = []
    if case_file.is_file():
        raw_case = case_file.read_text(encoding="utf-8-sig", errors="replace").strip()
        if raw_case:
            try:
                loaded = json.loads(raw_case)
                if isinstance(loaded, dict):
                    case_doc = loaded
                else:
                    notes.append("Primary case JSON root is not an object.")
            except ValueError as exc:
                notes.append(f"Case JSON parse issue: {exc}")

    discovered = list(_iter_input_files(input_dir)) if target.is_dir() else [case_file]
    is_empty = (not discovered) or (len(discovered) == 1 and discovered[0].resolve() == case_file.resolve() and not case_doc)

    file_texts: dict[str, str] = {}
    all_segments: list[tuple[str, str, str]] = []
    aux_docs: list[dict[str, Any]] = []
    task_summary = ""

    for fp in discovered:
        rel = fp.relative_to(input_dir).as_posix()
        txt, segs = read_material_file(fp)
        if txt:
            file_texts[rel] = txt
            all_segments.extend((rel, loc, body) for loc, body in segs)
        if fp.name.lower() == "task.md" and txt:
            task_summary = " ".join(txt.split())[:850]
        if fp.suffix.lower() == ".json" and fp.resolve() != case_file.resolve() and txt:
            with contextlib.suppress(ValueError):
                parsed = json.loads(txt)
                if isinstance(parsed, dict):
                    aux_docs.append(parsed)

    if not task_summary:
        task_summary = str(case_doc.get("task_instruction") or case_doc.get("title") or "").strip()

    all_docs = [case_doc, *aux_docs]
    tariff = _extract_tariff(all_docs, "\n".join(file_texts.values()))
    axes, coupled_rules, mutex_rules = _extract_axes_and_rules(all_docs)
    objectives = _extract_objectives(all_docs)
    trials = _extract_trials(all_docs, axes, objectives, file_texts)
    proposals = _extract_proposals(all_docs)
    quote_bank = _harvest_verbatim_quotes(all_segments)

    raw_contract = case_doc.get("output_contract")
    output_contract = dict(raw_contract) if isinstance(raw_contract, dict) else {}
    case_id = str(case_doc.get("case_id") or case_doc.get("id") or input_dir.name or "unnamed-case").strip()

    health = IntakeHealth.EMPTY_INPUT if is_empty else IntakeHealth.HEALTHY
    return CaseIntakeBundle(
        case_id=case_id,
        health=health,
        task_summary=task_summary,
        source_files=sorted(file_texts.keys()),
        output_contract=output_contract,
        tariff=tariff,
        axes=axes,
        coupled_rules=coupled_rules,
        mutex_rules=mutex_rules,
        objectives=objectives,
        trials=trials,
        proposals=proposals,
        quote_bank=quote_bank,
        file_texts=file_texts,
        notes=notes,
    )
