"""Source corpus & case contract ingestion for bounded parameter optimization."""
from __future__ import annotations

import contextlib
import csv
import io
import json
import logging
import re
import warnings
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

# Every optional third-party dependency is strictly guarded with stdlib fallbacks.
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    try:
        import fitz  # type: ignore
    except ImportError:
        fitz = None

    try:
        import pdfplumber  # type: ignore
    except ImportError:
        pdfplumber = None

    try:
        import pypdf  # type: ignore
    except ImportError:
        pypdf = None

    try:
        import openpyxl  # type: ignore
    except ImportError:
        openpyxl = None

    try:
        import docx  # type: ignore
    except ImportError:
        docx = None

    try:
        import yaml  # type: ignore
    except ImportError:
        yaml = None


SUPPORTED_TEXT_EXTS = {".md", ".txt", ".rst", ".log"}
SUPPORTED_TABLE_EXTS = {".csv", ".tsv"}
SUPPORTED_STRUCT_EXTS = {".json", ".yaml", ".yml"}
SUPPORTED_RICH_EXTS = {".pdf", ".xlsx", ".docx"}
DELIVERABLE_EXTS = (".md", ".csv", ".json", ".txt")

SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？.!?;；])\s+|\n+")
WHITESPACE_RE = re.compile(r"\s+")

DOMAIN_LIST_KEYS = (
    "finite_domains",
    "parameter_domains",
    "parameters",
    "variables",
    "design_space",
    "parameter_space",
)
EXCLUSION_LIST_KEYS = (
    "mutual_exclusions",
    "exclusions",
    "incompatibilities",
    "coupled_constraints",
    "forbidden_combinations",
    "hard_constraints",
)
CONTRACT_DICT_KEYS = (
    "prospective_resource_contract",
    "resource_contract",
    "booking_contract",
    "budget_contract",
    "cost_contract",
    "pricing_contract",
    "resources",
)
PLAN_LIST_KEYS = (
    "candidate_plans",
    "plans",
    "versions",
    "candidate_versions",
    "protocol_versions",
    "design_candidates",
)


def parse_decimal(value: Any) -> Decimal | None:
    """Safely convert scalars or numeric strings into exact Decimal values."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        try:
            d = Decimal(str(value))
            return d if d.is_finite() else None
        except InvalidOperation:
            return None
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if not cleaned:
            return None
        match = re.match(r"^[-+]?\d+(?:\.\d+)?$", cleaned)
        if not match:
            return None
        try:
            return Decimal(cleaned)
        except InvalidOperation:
            return None
    return None


def parse_int(value: Any) -> int | None:
    dec = parse_decimal(value)
    if dec is None:
        return None
    try:
        return int(dec)
    except (ValueError, OverflowError):
        return None


def first_present(mapping: dict[str, Any], aliases: tuple[str, ...], default: Any = None) -> Any:
    for key in aliases:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return default


def truncate_word_safe(text: str, max_chars: int = 260) -> str:
    """Truncate text without splitting ASCII words mid-token."""
    clean = WHITESPACE_RE.sub(" ", text).strip()
    if len(clean) <= max_chars:
        return clean
    limit = max(24, max_chars - 3)
    head = clean[:limit]
    if limit < len(clean) and re.match(r"[A-Za-z0-9_-]", clean[limit]) and re.search(r"[A-Za-z0-9_-]$", head):
        cut = max(head.rfind(" "), head.rfind(","), head.rfind(";"), head.rfind("."), head.rfind("/"))
        if cut >= int(limit * 0.55):
            head = head[:cut]
    return head.rstrip(" ,;:-/") + "..."


@dataclass(frozen=True)
class SourceSegment:
    source: str
    locator: str
    text: str
    kind: str


@dataclass(frozen=True)
class ParameterAxis:
    name: str
    unit: str
    min_val: Decimal | None
    max_val: Decimal | None
    step_size: Decimal | None
    allowed_values: tuple[str, ...]
    equipment_ceiling: Decimal | None
    material_ceiling: Decimal | None
    safety_ceiling: Decimal | None
    extra_floors: dict[str, Decimal] = field(default_factory=dict)
    constraint_basis: str = ""

    def effective_ceiling(self) -> tuple[Decimal | None, str]:
        candidates: list[tuple[Decimal, str]] = []
        for label, val in (
            ("max_val", self.max_val),
            ("equipment_ceiling", self.equipment_ceiling),
            ("material_ceiling", self.material_ceiling),
            ("safety_ceiling", self.safety_ceiling),
        ):
            if val is not None:
                candidates.append((val, label))
        if not candidates:
            return None, "unbounded"
        candidates.sort(key=lambda item: item[0])
        return candidates[0][0], candidates[0][1]

    def effective_floor(self) -> tuple[Decimal | None, str]:
        candidates: list[tuple[Decimal, str]] = []
        if self.min_val is not None:
            candidates.append((self.min_val, "min_val"))
        for label, val in sorted(self.extra_floors.items()):
            candidates.append((val, label))
        if not candidates:
            return None, "unbounded"
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][0], candidates[0][1]

    def to_summary_dict(self) -> dict[str, Any]:
        eff_hi, hi_src = self.effective_ceiling()
        eff_lo, lo_src = self.effective_floor()
        return {
            "name": self.name,
            "unit": self.unit,
            "min_val": str(self.min_val) if self.min_val is not None else None,
            "max_val": str(self.max_val) if self.max_val is not None else None,
            "step_size": str(self.step_size) if self.step_size is not None else None,
            "allowed_values": list(self.allowed_values),
            "equipment_ceiling": str(self.equipment_ceiling) if self.equipment_ceiling is not None else None,
            "material_ceiling": str(self.material_ceiling) if self.material_ceiling is not None else None,
            "safety_ceiling": str(self.safety_ceiling) if self.safety_ceiling is not None else None,
            "effective_floor": str(eff_lo) if eff_lo is not None else None,
            "effective_floor_source": lo_src,
            "effective_ceiling": str(eff_hi) if eff_hi is not None else None,
            "effective_ceiling_source": hi_src,
            "constraint_basis": self.constraint_basis,
        }


@dataclass(frozen=True)
class ExclusionPredicate:
    parameter: str
    op: str
    value: Any


@dataclass(frozen=True)
class ExclusionRule:
    rule_id: str
    description: str
    when_map: dict[str, Any]
    predicates: tuple[ExclusionPredicate, ...]

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "id": self.rule_id,
            "description": self.description,
            "when": dict(self.when_map),
            "conditions": [
                {"parameter": p.parameter, "op": p.op, "value": p.value}
                for p in self.predicates
            ],
        }


@dataclass(frozen=True)
class LineItemRate:
    name: str
    mode: str
    unit_cost: Decimal
    quantity: Decimal
    hours: Decimal = Decimal("0")


@dataclass(frozen=True)
class ResourceRateCard:
    currency: str = "USD"
    budget_limit: Decimal | None = None
    schedule_limit_hours: Decimal | None = None
    max_booking_windows: int | None = None
    samples_per_window: int | None = None
    hours_per_window: Decimal | None = None
    window_fee: Decimal = Decimal("0")
    instrument_rate_per_hour: Decimal = Decimal("0")
    hours_per_sample: Decimal = Decimal("0")
    reagent_gas_per_sample: Decimal = Decimal("0")
    consumable_per_sample: Decimal = Decimal("0")
    analysis_per_sample: Decimal = Decimal("0")
    setup_fee: Decimal = Decimal("0")
    line_items: tuple[LineItemRate, ...] = ()
    tiers: tuple[dict[str, Any], ...] = ()
    disclaimer: str = ""
    raw_contract: dict[str, Any] = field(default_factory=dict)

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "currency": self.currency,
            "budget_limit": str(self.budget_limit) if self.budget_limit is not None else None,
            "schedule_limit_hours": str(self.schedule_limit_hours) if self.schedule_limit_hours is not None else None,
            "max_booking_windows": self.max_booking_windows,
            "samples_per_window": self.samples_per_window,
            "hours_per_window": str(self.hours_per_window) if self.hours_per_window is not None else None,
            "window_fee": str(self.window_fee),
            "instrument_rate_per_hour": str(self.instrument_rate_per_hour),
            "hours_per_sample": str(self.hours_per_sample),
            "reagent_gas_per_sample": str(self.reagent_gas_per_sample),
            "consumable_per_sample": str(self.consumable_per_sample),
            "analysis_per_sample": str(self.analysis_per_sample),
            "setup_fee": str(self.setup_fee),
            "line_items_count": len(self.line_items),
            "disclaimer": self.disclaimer,
        }


@dataclass(frozen=True)
class CandidatePlanSpec:
    version_id: str
    label: str
    sample_count: int | None
    parameters: dict[str, Any]
    source_prior_score: Decimal | None
    controls_specified: tuple[str, ...]
    safety_prerequisites: tuple[str, ...]
    equipment_status: dict[str, str]
    replicates: Any
    randomization: str
    blinding: str
    power_basis: dict[str, Any]
    extra_line_items: tuple[LineItemRate, ...]
    explicit_hours: Decimal | None
    explicit_windows: int | None
    raw_plan: dict[str, Any]


@dataclass
class IngestedBundle:
    case_id: str
    input_state: str
    title: str
    objective: str
    case_raw: dict[str, Any]
    output_contract: dict[str, Any]
    declared_paths: dict[str, str]
    axes: list[ParameterAxis]
    exclusions: list[ExclusionRule]
    rate_card: ResourceRateCard
    plans: list[CandidatePlanSpec]
    sources_manifest: list[dict[str, Any]]
    segments: list[SourceSegment]
    corpus_by_source: dict[str, str]
    parse_notes: list[str]


def _parse_simple_yaml_fallback(raw_text: str) -> dict[str, Any]:
    """Minimal stdlib YAML mapping fallback when PyYAML is unavailable."""
    result: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, result)]
    for raw_line in raw_text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        key, val = stripped.split(":", 1)
        key = key.strip().strip("'\"")
        val = val.strip().strip("'\"")
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if not val:
            child: dict[str, Any] = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = val
    return result


def _read_pdf_pages(pdf_path: Path, notes: list[str]) -> list[tuple[str, str]]:
    """Extract PDF page text silently with guarded optional libraries + raw fallback."""
    pages: list[tuple[str, str]] = []
    if fitz is not None:
        try:
            with fitz.open(str(pdf_path)) as doc:
                for idx, page in enumerate(doc, start=1):
                    txt = (page.get_text("text") or "").strip()
                    if txt:
                        pages.append((f"p.{idx}", txt))
            if pages:
                return pages
        except Exception as exc:  # noqa: BLE001
            notes.append(f"fitz fallback on {pdf_path.name}: {type(exc).__name__}")

    if pdfplumber is not None:
        try:
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                with pdfplumber.open(str(pdf_path)) as pdf:
                    for idx, page in enumerate(pdf.pages, start=1):
                        txt = (page.extract_text() or "").strip()
                        if txt:
                            pages.append((f"p.{idx}", txt))
            if pages:
                return pages
        except Exception as exc:  # noqa: BLE001
            notes.append(f"pdfplumber fallback on {pdf_path.name}: {type(exc).__name__}")

    if pypdf is not None:
        try:
            logging.getLogger("pypdf").setLevel(logging.CRITICAL)
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                reader = pypdf.PdfReader(str(pdf_path))
                for idx, page in enumerate(reader.pages, start=1):
                    txt = (page.extract_text() or "").strip()
                    if txt:
                        pages.append((f"p.{idx}", txt))
            if pages:
                return pages
        except Exception as exc:  # noqa: BLE001
            notes.append(f"pypdf fallback on {pdf_path.name}: {type(exc).__name__}")

    # Pure stdlib text-token extraction fallback for uncompressed PDF literals
    try:
        raw = pdf_path.read_bytes()
        chunks = re.findall(rb"\(([^()]{4,240})\)", raw)
        decoded = [
            c.decode("latin-1", errors="ignore").strip()
            for c in chunks
            if sum(32 <= b <= 126 for b in c) >= max(4, int(len(c) * 0.7))
        ]
        if decoded:
            pages.append(("p.1", "\n".join(decoded[:400])))
    except Exception as exc:  # noqa: BLE001
        notes.append(f"raw pdf fallback failed on {pdf_path.name}: {type(exc).__name__}")
    return pages


def _read_xlsx_rows(xlsx_path: Path, notes: list[str]) -> list[tuple[str, str]]:
    """Read Excel sheet rows via openpyxl or stdlib zipfile XML fallback."""
    rows_out: list[tuple[str, str]] = []
    if openpyxl is not None:
        try:
            wb = openpyxl.load_workbook(str(xlsx_path), data_only=True, read_only=True)
            try:
                for sheet_name in wb.sheetnames:
                    ws = wb[sheet_name]
                    headers: list[str] = []
                    for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                        vals = ["" if v is None else str(v).strip() for v in row]
                        if not any(vals):
                            continue
                        if r_idx == 1 and not headers:
                            headers = vals
                        if headers and r_idx > 1:
                            pairs = [
                                f"{headers[i] if i < len(headers) and headers[i] else f'col{i+1}'}={vals[i]}"
                                for i in range(len(vals))
                                if vals[i] != ""
                            ]
                            row_str = "; ".join(pairs)
                        else:
                            row_str = " | ".join(v for v in vals if v != "")
                        if row_str:
                            rows_out.append((f"{sheet_name}!R{r_idx}", row_str))
            finally:
                wb.close()
            if rows_out:
                return rows_out
        except Exception as exc:  # noqa: BLE001
            notes.append(f"openpyxl fallback on {xlsx_path.name}: {type(exc).__name__}")

    # Pure stdlib OOXML spreadsheet parser
    try:
        with zipfile.ZipFile(xlsx_path, "r") as zf:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in root.iter():
                    if si.tag.endswith("}si") or si.tag == "si":
                        txt_parts = [t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"]
                        shared.append("".join(txt_parts))
            sheet_names = sorted(
                n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
            )
            for s_idx, sname in enumerate(sheet_names, start=1):
                root = ET.fromstring(zf.read(sname))
                headers = []
                r_num = 0
                for row_el in root.iter():
                    if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
                        continue
                    r_num += 1
                    vals: list[str] = []
                    for c_el in row_el:
                        if not (c_el.tag.endswith("}c") or c_el.tag == "c"):
                            continue
                        ctype = c_el.attrib.get("t", "")
                        v_text = ""
                        for child in c_el:
                            if child.tag.endswith("}v") or child.tag == "v":
                                v_text = child.text or ""
                            elif child.tag.endswith("}is") or child.tag == "is":
                                v_text = "".join(
                                    t.text or "" for t in child.iter() if t.tag.endswith("}t") or t.tag == "t"
                                )
                        if ctype == "s" and v_text.isdigit():
                            idx = int(v_text)
                            v_text = shared[idx] if 0 <= idx < len(shared) else v_text
                        vals.append(v_text.strip())
                    if not any(vals):
                        continue
                    if r_num == 1 and not headers:
                        headers = vals
                    if headers and r_num > 1:
                        pairs = [
                            f"{headers[i] if i < len(headers) and headers[i] else f'col{i+1}'}={vals[i]}"
                            for i in range(len(vals))
                            if vals[i] != ""
                        ]
                        row_str = "; ".join(pairs)
                    else:
                        row_str = " | ".join(v for v in vals if v != "")
                    if row_str:
                        rows_out.append((f"Sheet{s_idx}!R{r_num}", row_str))
    except Exception as exc:  # noqa: BLE001
        notes.append(f"zip xlsx fallback failed on {xlsx_path.name}: {type(exc).__name__}")
    return rows_out


def _read_docx_blocks(docx_path: Path, notes: list[str]) -> list[tuple[str, str]]:
    """Read Word paragraphs and table rows via python-docx or stdlib zipfile fallback."""
    blocks: list[tuple[str, str]] = []
    if docx is not None:
        try:
            doc = docx.Document(str(docx_path))
            for idx, para in enumerate(doc.paragraphs, start=1):
                txt = para.text.strip()
                if txt:
                    blocks.append((f"para {idx}", txt))
            for t_idx, tbl in enumerate(doc.tables, start=1):
                for r_idx, row in enumerate(tbl.rows, start=1):
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        blocks.append((f"table {t_idx} row {r_idx}", " | ".join(cells)))
            if blocks:
                return blocks
        except Exception as exc:  # noqa: BLE001
            notes.append(f"python-docx fallback on {docx_path.name}: {type(exc).__name__}")

    try:
        with zipfile.ZipFile(docx_path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return blocks
            root = ET.fromstring(zf.read("word/document.xml"))
            p_num = 0
            for p_el in root.iter():
                if p_el.tag.endswith("}p") or p_el.tag == "p":
                    texts = [t.text or "" for t in p_el.iter() if t.tag.endswith("}t") or t.tag == "t"]
                    line = "".join(texts).strip()
                    if line:
                        p_num += 1
                        blocks.append((f"para {p_num}", line))
    except Exception as exc:  # noqa: BLE001
        notes.append(f"zip docx fallback failed on {docx_path.name}: {type(exc).__name__}")
    return blocks


def extract_declared_paths(contract: Any, prefix: str = "") -> dict[str, str]:
    """Recursively discover every path-typed artifact declared in output_contract."""
    found: dict[str, str] = {}
    if not isinstance(contract, dict):
        return found
    for key, spec in contract.items():
        dotted = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(spec, dict):
            spec_type = str(spec.get("type") or "").strip().lower()
            raw_val = spec.get("value") or spec.get("path") or spec.get("filename") or spec.get("default")
            if spec_type in {"path", "file", "artifact", "filepath"} and isinstance(raw_val, str) and raw_val.strip():
                found[dotted] = raw_val.strip().lstrip("/")
                continue
            if spec_type in {"path", "file", "artifact", "filepath"} and not raw_val:
                ext = ".csv" if any(t in key.lower() for t in ("csv", "matrix", "table")) else (
                    ".json" if "json" in key.lower() or "schedule" in key.lower() else ".md"
                )
                found[dotted] = f"{key.replace('_', '-')}{ext}"
                continue
            found.update(extract_declared_paths(spec, dotted))
        elif isinstance(spec, str):
            val = spec.strip()
            low = val.lower()
            if low.startswith("path:"):
                rel = val.split(":", 1)[1].strip().lstrip("/")
                if rel:
                    found[dotted] = rel
            elif any(low.endswith(ext) for ext in DELIVERABLE_EXTS) and " " not in val:
                found[dotted] = val.lstrip("/")
    return found


class BundleReader:
    """Ingests case.json, task.md, and all attached scientific/contract sources."""

    def __init__(self, input_dir: Path | None, case_file: Path | None = None) -> None:
        self.input_dir = input_dir
        self.case_file = case_file

    def _resolve_case_and_dir(self) -> tuple[Path | None, Path | None]:
        if self.case_file is not None:
            if self.case_file.is_file():
                return self.case_file, self.case_file.parent
            return self.case_file, self.case_file.parent if self.case_file.parent.is_dir() else None
        if self.input_dir is not None and self.input_dir.is_dir():
            cand = self.input_dir / "case.json"
            if cand.is_file():
                return cand, self.input_dir
            json_files = sorted(self.input_dir.glob("*.json"))
            return (json_files[0] if json_files else None), self.input_dir
        return None, None

    def _parse_axes(self, case_raw: dict[str, Any]) -> list[ParameterAxis]:
        raw_domains = first_present(case_raw, DOMAIN_LIST_KEYS, default=[])
        items: list[dict[str, Any]] = []
        if isinstance(raw_domains, list):
            items = [it for it in raw_domains if isinstance(it, dict)]
        elif isinstance(raw_domains, dict):
            for k, v in raw_domains.items():
                if isinstance(v, dict):
                    merged = dict(v)
                    merged.setdefault("name", str(k))
                    items.append(merged)
        axes: list[ParameterAxis] = []
        for idx, it in enumerate(items, start=1):
            name = str(first_present(it, ("name", "parameter", "param", "id", "key"), f"param_{idx}")).strip()
            unit = str(first_present(it, ("unit", "units"), "")).strip()
            min_v = parse_decimal(first_present(it, ("min_val", "min", "lower", "lower_bound", "range_min")))
            max_v = parse_decimal(first_present(it, ("max_val", "max", "upper", "upper_bound", "range_max")))
            step_v = parse_decimal(first_present(it, ("step_size", "step", "increment", "grid_step")))
            raw_allowed = first_present(it, ("allowed_values", "discrete_values", "levels", "choices"), [])
            allowed = tuple(str(x).strip() for x in raw_allowed) if isinstance(raw_allowed, list) else ()
            eq_ceil = parse_decimal(
                first_present(it, ("equipment_ceiling", "hardware_ceiling", "instrument_ceiling", "equipment_limit"))
            )
            mat_ceil = parse_decimal(first_present(it, ("material_ceiling", "material_limit", "thermal_ceiling")))
            saf_ceil = parse_decimal(first_present(it, ("safety_ceiling", "safety_limit", "ehs_ceiling")))
            extra_floors: dict[str, Decimal] = {}
            for fl_key in ("equipment_floor", "hardware_floor", "material_floor", "safety_floor"):
                fv = parse_decimal(it.get(fl_key))
                if fv is not None:
                    extra_floors[fl_key] = fv
            basis = str(first_present(it, ("constraint_basis", "rationale", "basis", "source", "note"), "")).strip()
            axes.append(
                ParameterAxis(
                    name=name,
                    unit=unit,
                    min_val=min_v,
                    max_val=max_v,
                    step_size=step_v,
                    allowed_values=allowed,
                    equipment_ceiling=eq_ceil,
                    material_ceiling=mat_ceil,
                    safety_ceiling=saf_ceil,
                    extra_floors=extra_floors,
                    constraint_basis=basis,
                )
            )
        return axes

    def _parse_exclusions(self, case_raw: dict[str, Any]) -> list[ExclusionRule]:
        raw_mx = first_present(case_raw, EXCLUSION_LIST_KEYS, default=[])
        if not isinstance(raw_mx, list):
            return []
        rules: list[ExclusionRule] = []
        for idx, item in enumerate(raw_mx, start=1):
            if not isinstance(item, dict):
                continue
            rid = str(first_present(item, ("id", "rule_id", "code", "name"), f"MX-{idx}")).strip()
            desc = str(first_present(item, ("description", "reason", "rationale", "message"), "")).strip()
            when_raw = item.get("when")
            when_map = dict(when_raw) if isinstance(when_raw, dict) else {}
            cond_raw = first_present(item, ("conditions", "predicates", "clauses", "rules"), [])
            preds: list[ExclusionPredicate] = []
            if isinstance(cond_raw, list):
                for cond in cond_raw:
                    if not isinstance(cond, dict):
                        continue
                    pname = str(first_present(cond, ("parameter", "param", "name", "field"), "")).strip()
                    op = str(first_present(cond, ("op", "operator", "cmp"), "==")).strip().lower()
                    val = first_present(cond, ("value", "threshold", "target", "val"))
                    if pname and val is not None:
                        preds.append(ExclusionPredicate(parameter=pname, op=op, value=val))
            if when_map or preds:
                rules.append(ExclusionRule(rule_id=rid, description=desc, when_map=when_map, predicates=tuple(preds)))
        return rules

    def _parse_line_items(self, raw_items: Any) -> tuple[LineItemRate, ...]:
        if not isinstance(raw_items, list):
            return ()
        out: list[LineItemRate] = []
        for idx, it in enumerate(raw_items, start=1):
            if not isinstance(it, dict):
                continue
            name = str(first_present(it, ("name", "item", "label", "id"), f"item_{idx}")).strip()
            mode = str(first_present(it, ("mode", "billing_mode", "basis", "scope"), "")).strip().lower()
            if not mode:
                if it.get("per_sample") is True:
                    mode = "per_sample"
                elif it.get("per_window") is True:
                    mode = "per_window"
                elif it.get("fixed") is True:
                    mode = "fixed"
                else:
                    mode = "fixed"
            unit_cost = parse_decimal(first_present(it, ("unit_cost", "cost", "rate", "price", "fee"), 0)) or Decimal("0")
            qty = parse_decimal(first_present(it, ("quantity", "qty", "count", "units"), 1)) or Decimal("1")
            hrs = parse_decimal(first_present(it, ("hours", "duration_hours"), 0)) or Decimal("0")
            out.append(LineItemRate(name=name, mode=mode, unit_cost=unit_cost, quantity=qty, hours=hrs))
        return tuple(out)

    def _parse_rate_card(self, case_raw: dict[str, Any]) -> ResourceRateCard:
        rc = first_present(case_raw, CONTRACT_DICT_KEYS, default={})
        if not isinstance(rc, dict):
            rc = {}
        tiers_raw = first_present(rc, ("tiers", "pricing_tiers", "volume_discounts"), [])
        tiers = tuple(t for t in tiers_raw if isinstance(t, dict)) if isinstance(tiers_raw, list) else ()
        return ResourceRateCard(
            currency=str(first_present(rc, ("currency", "cost_unit"), "USD")).strip() or "USD",
            budget_limit=parse_decimal(first_present(rc, ("budget_limit", "max_budget", "cost_limit", "total_budget"))),
            schedule_limit_hours=parse_decimal(
                first_present(rc, ("schedule_limit_hours", "max_hours", "time_limit_hours", "wall_clock_limit_hours", "max_duration_hours"))
            ),
            max_booking_windows=parse_int(first_present(rc, ("max_booking_windows", "booking_window_limit", "max_slots", "slot_limit"))),
            samples_per_window=parse_int(first_present(rc, ("samples_per_window", "capacity_per_window", "samples_per_slot", "throughput_per_window"))),
            hours_per_window=parse_decimal(first_present(rc, ("hours_per_window", "window_duration_hours", "slot_hours"))),
            window_fee=parse_decimal(first_present(rc, ("window_fee", "slot_fee", "booking_fee_per_window"), 0)) or Decimal("0"),
            instrument_rate_per_hour=parse_decimal(
                first_present(rc, ("instrument_rate_per_hour", "hourly_rate", "machine_rate_per_hour", "equipment_rate_per_hour"), 0)
            ) or Decimal("0"),
            hours_per_sample=parse_decimal(
                first_present(rc, ("hours_per_sample", "run_hours_per_sample", "instrument_hours_per_sample"), 0)
            ) or Decimal("0"),
            reagent_gas_per_sample=parse_decimal(
                first_present(rc, ("reagent_gas_per_sample", "reagent_per_sample", "material_cost_per_sample", "gas_per_sample"), 0)
            ) or Decimal("0"),
            consumable_per_sample=parse_decimal(
                first_present(rc, ("consumable_per_sample", "consumables_per_sample", "supplies_per_sample"), 0)
            ) or Decimal("0"),
            analysis_per_sample=parse_decimal(
                first_present(rc, ("analysis_cost_per_sample", "analysis_per_sample", "assay_cost_per_sample", "characterization_per_sample"), 0)
            ) or Decimal("0"),
            setup_fee=parse_decimal(
                first_present(rc, ("setup_fee", "fixed_fee", "overhead_fee", "calibration_fee"), 0)
            ) or Decimal("0"),
            line_items=self._parse_line_items(first_present(rc, ("line_items", "cost_items", "fee_schedule", "rate_card"), [])),
            tiers=tiers,
            disclaimer=str(first_present(rc, ("disclaimer", "note", "prospective_notice"), "")).strip(),
            raw_contract=rc,
        )

    def _parse_plans(self, case_raw: dict[str, Any]) -> list[CandidatePlanSpec]:
        raw_plans = first_present(case_raw, PLAN_LIST_KEYS, default=[])
        if not isinstance(raw_plans, list):
            return []
        plans: list[CandidatePlanSpec] = []
        for idx, it in enumerate(raw_plans, start=1):
            if not isinstance(it, dict):
                continue
            vid = str(first_present(it, ("version_id", "id", "version", "plan_id"), f"plan_v{idx}")).strip()
            label = str(first_present(it, ("label", "name", "title"), vid)).strip()
            scount = parse_int(first_present(it, ("sample_count", "n_samples", "runs", "total_runs", "replicates_total")))
            params_raw = first_present(it, ("parameters", "settings", "param_values", "values"), {})
            params = dict(params_raw) if isinstance(params_raw, dict) else {}
            prior_score = parse_decimal(
                first_present(it, ("expected_response_score", "prior_response_score", "response_score", "target_score"))
            )
            ctrls_raw = first_present(it, ("controls_specified", "controls", "control_groups"), [])
            controls = tuple(str(c).strip() for c in ctrls_raw if str(c).strip()) if isinstance(ctrls_raw, list) else ()
            saf_raw = first_present(it, ("safety_prerequisites", "safety_checks", "ehs_prerequisites", "safety"), [])
            safety = tuple(str(s).strip() for s in saf_raw if str(s).strip()) if isinstance(saf_raw, list) else ()
            eq_raw = first_present(it, ("equipment_status", "instrument_status", "hardware_status"), {})
            eq_status: dict[str, str] = {}
            if isinstance(eq_raw, dict):
                eq_status = {str(k).strip(): str(v).strip() for k, v in eq_raw.items()}
            elif isinstance(eq_raw, list):
                for entry in eq_raw:
                    if isinstance(entry, dict) and entry.get("name"):
                        eq_status[str(entry["name"]).strip()] = str(entry.get("status", "unknown")).strip()
            pow_raw = first_present(it, ("power_analysis", "power_calculation", "sample_size_justification"), {})
            pow_basis = dict(pow_raw) if isinstance(pow_raw, dict) else ({"note": str(pow_raw)} if pow_raw else {})
            plans.append(
                CandidatePlanSpec(
                    version_id=vid,
                    label=label,
                    sample_count=scount,
                    parameters=params,
                    source_prior_score=prior_score,
                    controls_specified=controls,
                    safety_prerequisites=safety,
                    equipment_status=eq_status,
                    replicates=first_present(it, ("replicates", "replicate_count", "n_replicates")),
                    randomization=str(first_present(it, ("randomization", "run_order_randomization"), "")).strip(),
                    blinding=str(first_present(it, ("blinding", "masking"), "")).strip(),
                    power_basis=pow_basis,
                    extra_line_items=self._parse_line_items(first_present(it, ("line_items", "extra_costs"), [])),
                    explicit_hours=parse_decimal(first_present(it, ("estimated_hours", "custom_hours", "total_hours"))),
                    explicit_windows=parse_int(first_present(it, ("booking_windows", "custom_windows"))),
                    raw_plan=it,
                )
            )
        return plans

    def _discover_source_files(self, base_dir: Path | None, case_raw: dict[str, Any]) -> list[tuple[str, Path, str]]:
        discovered: dict[str, tuple[str, Path, str]] = {}
        if base_dir is None or not base_dir.is_dir():
            return []
        listed = first_present(case_raw, ("input_files", "materials", "sources", "files"), [])
        if isinstance(listed, list):
            for entry in listed:
                if isinstance(entry, dict):
                    rel = str(first_present(entry, ("path", "file", "filename"), "")).strip()
                    role = str(entry.get("role", "source")).strip() or "source"
                elif isinstance(entry, str):
                    rel = entry.strip()
                    role = "source"
                else:
                    continue
                if not rel:
                    continue
                fp = (base_dir / rel).resolve()
                if fp.is_file():
                    discovered[rel] = (rel, fp, role)
        for fp in sorted(base_dir.rglob("*")):
            if not fp.is_file() or fp.name.startswith("."):
                continue
            rel = fp.relative_to(base_dir).as_posix()
            if rel in discovered:
                continue
            role = "case_spec" if fp.name == "case.json" else ("task_brief" if fp.name == "task.md" else "material")
            discovered[rel] = (rel, fp, role)
        return list(discovered.values())

    def _index_file(
        self,
        rel_name: str,
        file_path: Path,
        role: str,
        segments: list[SourceSegment],
        corpus_map: dict[str, str],
        notes: list[str],
    ) -> dict[str, Any]:
        ext = file_path.suffix.lower()
        seg_start = len(segments)
        chunks_for_corpus: list[str] = []

        if ext in SUPPORTED_TEXT_EXTS:
            text = file_path.read_text(encoding="utf-8", errors="replace")
            chunks_for_corpus.append(text)
            for lno, raw_ln in enumerate(text.splitlines(), start=1):
                clean = raw_ln.strip()
                if len(clean) >= 6:
                    segments.append(SourceSegment(source=rel_name, locator=f"L{lno}", text=clean, kind="text_line"))
                    for s_idx, sent in enumerate(SENTENCE_SPLIT_RE.split(clean), start=1):
                        sc = sent.strip().lstrip("-*# ").strip()
                        if len(sc) >= 12 and sc != clean:
                            segments.append(
                                SourceSegment(source=rel_name, locator=f"L{lno}.S{s_idx}", text=sc, kind="sentence")
                            )
        elif ext in SUPPORTED_TABLE_EXTS:
            text = file_path.read_text(encoding="utf-8", errors="replace")
            chunks_for_corpus.append(text)
            delim = "\t" if ext == ".tsv" else ","
            rows = list(csv.reader(io.StringIO(text), delimiter=delim))
            headers = [h.strip() for h in rows[0]] if rows else []
            for r_idx, row in enumerate(rows, start=1):
                cells = [c.strip() for c in row]
                if not any(cells):
                    continue
                raw_row = delim.join(cells)
                segments.append(SourceSegment(source=rel_name, locator=f"row {r_idx}", text=raw_row, kind="csv_row"))
                if r_idx > 1 and headers:
                    kv = "; ".join(
                        f"{headers[i] if i < len(headers) and headers[i] else f'col{i+1}'}={cells[i]}"
                        for i in range(len(cells))
                        if cells[i] != ""
                    )
                    if kv:
                        segments.append(
                            SourceSegment(source=rel_name, locator=f"row {r_idx}", text=kv, kind="csv_row")
                        )
        elif ext in SUPPORTED_STRUCT_EXTS:
            text = file_path.read_text(encoding="utf-8", errors="replace")
            chunks_for_corpus.append(text)
            parsed: Any = None
            if ext == ".json":
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError:
                    notes.append(f"invalid JSON in {rel_name}")
            else:
                if yaml is not None:
                    try:
                        parsed = yaml.safe_load(text)
                    except Exception:  # noqa: BLE001
                        parsed = _parse_simple_yaml_fallback(text)
                else:
                    parsed = _parse_simple_yaml_fallback(text)
            self._walk_structured_notes(rel_name, parsed, "", segments)
        elif ext == ".pdf":
            pages = _read_pdf_pages(file_path, notes)
            for loc, ptxt in pages:
                chunks_for_corpus.append(f"[{loc}]\n{ptxt}")
                for l_idx, ln in enumerate(ptxt.splitlines(), start=1):
                    clean = WHITESPACE_RE.sub(" ", ln).strip()
                    if len(clean) >= 8:
                        segments.append(SourceSegment(source=rel_name, locator=f"{loc}:L{l_idx}", text=clean, kind="pdf_page"))
        elif ext == ".xlsx":
            rows = _read_xlsx_rows(file_path, notes)
            for loc, rtxt in rows:
                chunks_for_corpus.append(f"[{loc}] {rtxt}")
                segments.append(SourceSegment(source=rel_name, locator=loc, text=rtxt, kind="xlsx_row"))
        elif ext == ".docx":
            blocks = _read_docx_blocks(file_path, notes)
            for loc, btxt in blocks:
                chunks_for_corpus.append(f"[{loc}] {btxt}")
                segments.append(SourceSegment(source=rel_name, locator=loc, text=btxt, kind="text_line"))
        else:
            notes.append(f"skipped unsupported extension: {rel_name}")

        corpus_map[rel_name] = "\n".join(chunks_for_corpus)
        return {
            "path": rel_name,
            "role": role,
            "extension": ext or "(none)",
            "bytes": file_path.stat().st_size,
            "indexed_segments": len(segments) - seg_start,
        }

    def _walk_structured_notes(
        self,
        source: str,
        node: Any,
        path_key: str,
        segments: list[SourceSegment],
    ) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                nxt = f"{path_key}.{k}" if path_key else str(k)
                self._walk_structured_notes(source, v, nxt, segments)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                self._walk_structured_notes(source, item, f"{path_key}[{idx}]", segments)
        elif isinstance(node, str):
            clean = node.strip()
            if len(clean) >= 10:
                segments.append(SourceSegment(source=source, locator=path_key or "root", text=clean, kind="json_note"))

    def read(self) -> IngestedBundle:
        notes: list[str] = []
        case_path, base_dir = self._resolve_case_and_dir()
        if base_dir is None or (self.case_file is not None and not self.case_file.is_file()):
            return IngestedBundle(
                case_id="missing_case",
                input_state="missing_input",
                title="",
                objective="",
                case_raw={},
                output_contract={},
                declared_paths={},
                axes=[],
                exclusions=[],
                rate_card=ResourceRateCard(),
                plans=[],
                sources_manifest=[],
                segments=[],
                corpus_by_source={},
                parse_notes=["Input directory or case.json was not found."],
            )

        case_raw: dict[str, Any] = {}
        if case_path is not None and case_path.is_file():
            raw_txt = case_path.read_text(encoding="utf-8", errors="replace").strip()
            if raw_txt:
                try:
                    loaded = json.loads(raw_txt)
                    if isinstance(loaded, dict):
                        case_raw = loaded
                    else:
                        notes.append("case.json root is not a JSON object.")
                except json.JSONDecodeError as exc:
                    notes.append(f"case.json JSON parse error: {exc.msg}")

        discovered = self._discover_source_files(base_dir, case_raw)
        non_case_files = [rel for rel, _, _ in discovered if rel != "case.json"]
        if not case_raw and not non_case_files:
            return IngestedBundle(
                case_id="empty_case",
                input_state="empty_input",
                title="",
                objective="",
                case_raw={},
                output_contract={},
                declared_paths={},
                axes=[],
                exclusions=[],
                rate_card=ResourceRateCard(),
                plans=[],
                sources_manifest=[],
                segments=[],
                corpus_by_source={},
                parse_notes=["Input case.json is empty and no source materials were provided."],
            )

        segments: list[SourceSegment] = []
        corpus_map: dict[str, str] = {}
        manifest: list[dict[str, Any]] = []
        for rel, fp, role in discovered:
            manifest.append(self._index_file(rel, fp, role, segments, corpus_map, notes))

        output_contract = case_raw.get("output_contract")
        if not isinstance(output_contract, dict):
            output_contract = {}
        declared_paths = extract_declared_paths(output_contract)

        case_id = str(first_present(case_raw, ("case_id", "id"), "")).strip()
        if not case_id:
            case_id = base_dir.name if base_dir else "unnamed_case"

        title = str(first_present(case_raw, ("title", "name"), "")).strip()
        objective = str(
            first_present(case_raw, ("objective", "goal", "research_goal", "task_instruction", "task_brief"), "")
        ).strip()
        if not objective and "task.md" in corpus_map:
            first_lines = [ln.strip() for ln in corpus_map["task.md"].splitlines() if ln.strip() and not ln.startswith("#")]
            objective = " ".join(first_lines[:2])[:400]

        return IngestedBundle(
            case_id=case_id,
            input_state="valid",
            title=title,
            objective=objective,
            case_raw=case_raw,
            output_contract=output_contract,
            declared_paths=declared_paths,
            axes=self._parse_axes(case_raw),
            exclusions=self._parse_exclusions(case_raw),
            rate_card=self._parse_rate_card(case_raw),
            plans=self._parse_plans(case_raw),
            sources_manifest=manifest,
            segments=segments,
            corpus_by_source=corpus_map,
            parse_notes=notes,
        )


def write_intake_work_files(
    bundle: IngestedBundle,
    work_dir: Path,
    solver_summary: dict[str, Any] | None = None,
    honesty_summary: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Emit /app/work/opt_facts.json, /app/work/opt_intake_brief.md, and /app/work/source_extracts.md."""
    work_dir.mkdir(parents=True, exist_ok=True)
    facts_path = work_dir / "opt_facts.json"
    brief_path = work_dir / "opt_intake_brief.md"
    extracts_path = work_dir / "source_extracts.md"

    facts_payload: dict[str, Any] = {
        "case_id": bundle.case_id,
        "input_state": bundle.input_state,
        "title": bundle.title,
        "objective": bundle.objective,
        "declared_paths": bundle.declared_paths,
        "output_contract": bundle.output_contract,
        "axes": [ax.to_summary_dict() for ax in bundle.axes],
        "exclusions": [ex.to_summary_dict() for ex in bundle.exclusions],
        "rate_card": bundle.rate_card.to_summary_dict(),
        "plans": [
            {
                "version_id": p.version_id,
                "label": p.label,
                "sample_count": p.sample_count,
                "parameters": p.parameters,
                "source_prior_score": str(p.source_prior_score) if p.source_prior_score is not None else None,
                "controls_specified": list(p.controls_specified),
                "safety_prerequisites": list(p.safety_prerequisites),
                "equipment_status": dict(p.equipment_status),
            }
            for p in bundle.plans
        ],
        "sources_manifest": bundle.sources_manifest,
        "segment_count": len(bundle.segments),
        "parse_notes": bundle.parse_notes,
    }
    if solver_summary:
        facts_payload["solver_precompute"] = solver_summary
    if honesty_summary:
        facts_payload["rigor_precompute"] = honesty_summary
    facts_path.write_text(json.dumps(facts_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Compact agent brief (<= 8.5 KB) with grid cardinality, Decimal audit, remediation routes & Quote Bank
    brief_lines: list[str] = [
        f"# Optimization Intake Brief — {bundle.case_id}",
        f"- **State**: `{bundle.input_state}` | **Title**: {bundle.title or '(untitled)'}",
        f"- **Objective**: {truncate_word_safe(bundle.objective or '(see task.md)', 300)}",
        f"- **Sources Indexed**: {len(bundle.sources_manifest)} files ({len(bundle.segments)} verbatim segments)",
    ]
    if honesty_summary:
        brief_lines.append(
            f"- **Domain Rigor Profile**: `{honesty_summary.get('domain_rigor_profile', 'engineering_doe')}` "
            f"({honesty_summary.get('rigor_framework_label', 'Engineering DoE / ISO-17025 / Metrology Rigor')})"
        )

    brief_lines.append("\n## Declared Deliverable Paths")
    if bundle.declared_paths:
        for k, rel in sorted(bundle.declared_paths.items()):
            brief_lines.append(f"- `{k}` -> `/app/output/{rel}`")
    else:
        brief_lines.append("- None explicitly declared; materialize standard protocol report & tradeoff matrix.")

    if solver_summary and solver_summary.get("grid_cardinality"):
        gc = solver_summary["grid_cardinality"]
        brief_lines.extend(
            [
                "\n## Exact Admissible Finite-Grid Cardinality",
                f"- **Bounded Raw Grid Points**: `{gc.get('raw_grid_points')}` (per-axis: `{gc.get('axis_cardinalities')}`)",
                f"- **Excluded by Mutual Exclusions**: `{gc.get('excluded_by_mutual_exclusion')}` (per-rule: `{gc.get('per_rule_exclusions')}`)",
                f"- **Admissible Discrete Grid Points**: `{gc.get('admissible_grid_points')}` (mode: `{gc.get('enumeration_mode')}`)",
            ]
        )

    brief_lines.append("\n## Finite Parameter Domains")
    for ax in bundle.axes[:16]:
        eff_hi, hi_src = ax.effective_ceiling()
        brief_lines.append(
            f"- `{ax.name}` ({ax.unit or 'unitless'}): [{ax.min_val}, {ax.max_val}], step={ax.step_size}, "
            f"eff_ceiling={eff_hi} ({hi_src}) | {truncate_word_safe(ax.constraint_basis, 140)}"
        )

    brief_lines.append("\n## Mutual Exclusions")
    for ex in bundle.exclusions[:12]:
        brief_lines.append(f"- `{ex.rule_id}`: {truncate_word_safe(ex.description, 180)}")

    brief_lines.append("\n## Prospective Resource Contract")
    rc = bundle.rate_card
    brief_lines.append(
        f"- Budget `{rc.budget_limit} {rc.currency}`, Schedule `{rc.schedule_limit_hours} h`, "
        f"Windows `{rc.max_booking_windows}` (cap `{rc.samples_per_window}`/window), "
        f"Rate `{rc.instrument_rate_per_hour}/h` x `{rc.hours_per_sample} h/sample`, "
        f"Reagent `{rc.reagent_gas_per_sample}`, Consumable `{rc.consumable_per_sample}`, "
        f"Analysis `{rc.analysis_per_sample}`, Setup `{rc.setup_fee}`, ExtraItems `{len(rc.line_items)}`"
    )

    if solver_summary and solver_summary.get("verdicts"):
        brief_lines.append("\n## Pre-Computed Decimal Candidate Audit")
        brief_lines.append(
            f"- **Recommended**: `{solver_summary.get('recommended_version_id')}` | "
            f"**Status**: `{solver_summary.get('case_status')}` | "
            f"**Pareto Frontier**: `{solver_summary.get('pareto_frontier_ids')}`"
        )
        for v in solver_summary["verdicts"]:
            lg = v.get("resource_ledger", {})
            v_codes = [f.get("code") for f in v.get("hard_violations", [])]
            brief_lines.append(
                f"- `{v['version_id']}`: feasible=`{v['feasible']}`, clauses=`{v['hard_violation_count']}` "
                f"(distinct_params=`{v.get('distinct_violated_parameter_count', 0)}`: {v.get('distinct_violated_parameters', [])}), "
                f"n=`{lg.get('sample_count')}`, win=`{lg.get('booking_windows')}`, hrs=`{lg.get('total_hours')} h`, "
                f"cost=`{lg.get('total_cost')} {lg.get('currency')}`, tier=`{v.get('pareto_tier')}`, faults=`{v_codes}`"
            )

    if solver_summary and solver_summary.get("remediation_routes"):
        brief_lines.append("\n## Per-Plan Remediation Routes")
        for rr in solver_summary["remediation_routes"][:6]:
            brief_lines.append(
                f"- `{rr['version_id']}` -> params `{rr['remediated_parameters']}`, n=`{rr['projected_sample_count']}`, "
                f"cost=`{rr['projected_cost']} {rc.currency}`, hrs=`{rr['projected_hours']} h`, "
                f"win=`{rr['projected_windows']}`, owner=`{rr['confirmation_owner']}` | "
                f"adjustments: {'; '.join(rr.get('parameter_adjustments', [])[:4])}"
            )

    brief_lines.append("\n## Verbatim Source Quote Bank")
    shown = 0
    for seg in bundle.segments:
        if seg.source == "case.json" and seg.kind == "json_note" and shown >= 4:
            continue
        if len(seg.text) >= 24 and not seg.text.startswith("#"):
            brief_lines.append(f"- `[{seg.source} @ {seg.locator}]` {truncate_word_safe(seg.text, 220)}")
            shown += 1
            if shown >= 12:
                break

    contract_dump = json.dumps(bundle.output_contract, ensure_ascii=False, separators=(",", ":"))
    brief_lines.append("\n## Exact `output_contract`")
    brief_lines.append("```json")
    brief_lines.append(contract_dump[:2000])
    brief_lines.append("```")

    brief_text = "\n".join(brief_lines) + "\n"
    if len(brief_text.encode("utf-8")) > 9200:
        brief_text = truncate_word_safe(brief_text, 8600) + "\n(see /app/work/opt_facts.json for full details)\n"
    brief_path.write_text(brief_text, encoding="utf-8")

    # Full non-json extracted source texts for deep agent inspection
    ext_blocks: list[str] = [f"# Full Extracted Source Corpus — {bundle.case_id}\n"]
    for src_name, full_txt in bundle.corpus_by_source.items():
        if src_name == "case.json":
            continue
        ext_blocks.append(f"## Source: `{src_name}`\n")
        ext_blocks.append(full_txt[:24000])
        ext_blocks.append("")
    extracts_path.write_text("\n".join(ext_blocks), encoding="utf-8")

    return {
        "facts_json": str(facts_path),
        "intake_brief_md": str(brief_path),
        "source_extracts_md": str(extracts_path),
    }
