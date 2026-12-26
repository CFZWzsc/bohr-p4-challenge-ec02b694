"""Multi-format source corpus reader and tolerant case schema normalizer.

All optional binary/document parsers (fitz/pymupdf, pypdf, pdfplumber, docx, openpyxl, lxml)
are strictly guarded inside try...except ImportError with pure-stdlib fallbacks.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from decimal import Decimal
import io
import json
from pathlib import Path
import re
from typing import Any, Iterator, Mapping
import xml.etree.ElementTree as ET
import zipfile
import zlib

from .spec_models import (
    AxisGrid,
    BoundClause,
    CoupledInequality,
    ExclusionCondition,
    ExclusionRule,
    ObjectiveSpec,
    ObservationPoint,
    PlanProposal,
    ResourceSchedule,
    StatusPalette,
    canonical_key,
    resolve_status_palette,
    to_decimal,
)


TEXT_SUFFIXES = {".md", ".txt", ".yaml", ".yml", ".rst", ".tex", ".ini", ".cfg"}
TABLE_SUFFIXES = {".csv", ".tsv"}
PDF_TEXT_STRING_RE = re.compile(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*(?:Tj|')")
PDF_STREAM_RE = re.compile(rb"stream[\r\n]+(.*?)[\r\n]+endstream", re.S)


@dataclass
class HarvestedDocument:
    rel_name: str
    kind: str
    char_count: int
    pages_or_rows: int
    text: str
    extractor: str
    quotes: list[dict[str, str]] = field(default_factory=list)


@dataclass
class HarvestedCase:
    input_state: str  # "normal" | "missing" | "empty" | "malformed"
    case_id: str | None
    title: str
    case_raw: dict[str, Any]
    contract: dict[str, Any]
    palette: StatusPalette
    axes: list[AxisGrid]
    single_bounds: list[BoundClause]
    unapplied_bounds: list[dict[str, Any]]
    exclusions: list[ExclusionRule]
    coupled_rules: list[CoupledInequality]
    objectives: list[ObjectiveSpec]
    observations: list[ObservationPoint]
    resource_schedule: ResourceSchedule
    candidate_plans: list[PlanProposal]
    documents: list[HarvestedDocument]
    table_rows_count: int
    ingest_warnings: list[str]
    source_files: list[str]


def _safe_read_text(path: Path) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except (OSError, UnicodeError):
            continue
    return ""


def _extract_pdf_text(path: Path) -> tuple[str, int, str]:
    """Extract PDF text with guarded optional parsers and pure-stdlib stream fallback."""
    try:
        import fitz  # type: ignore  # noqa: PLC0415

        doc = fitz.open(str(path))
        chunks = []
        for idx, page in enumerate(doc, 1):
            body = (page.get_text("text") or "").strip()
            chunks.append(f"[Page {idx}]\n{body}")
        n_pages = len(doc)
        doc.close()
        return "\n\n".join(chunks), n_pages, "pymupdf"
    except ImportError:
        pass
    except Exception:
        pass

    try:
        import pypdf  # type: ignore  # noqa: PLC0415

        reader = pypdf.PdfReader(str(path))
        chunks = [f"[Page {i}]\n{(p.extract_text() or '').strip()}" for i, p in enumerate(reader.pages, 1)]
        return "\n\n".join(chunks), len(reader.pages), "pypdf"
    except ImportError:
        pass
    except Exception:
        pass

    try:
        import pdfplumber  # type: ignore  # noqa: PLC0415

        with pdfplumber.open(str(path)) as pdf:
            chunks = [f"[Page {i}]\n{(p.extract_text() or '').strip()}" for i, p in enumerate(pdf.pages, 1)]
            return "\n\n".join(chunks), len(pdf.pages), "pdfplumber"
    except ImportError:
        pass
    except Exception:
        pass

    # Pure-stdlib FlateDecode + literal text operator fallback
    try:
        raw = path.read_bytes()
    except OSError:
        return "", 0, "stdlib_pdf_unreadable"

    pieces: list[str] = []
    for match in PDF_STREAM_RE.finditer(raw):
        block = match.group(1)
        decoded_block = block
        try:
            decoded_block = zlib.decompress(block)
        except zlib.error:
            pass
        for sm in PDF_TEXT_STRING_RE.finditer(decoded_block):
            token = sm.group(1).replace(rb"\(", b"(").replace(rb"\)", b")").replace(rb"\\", b"\\")
            text = token.decode("latin-1", errors="ignore").strip()
            if len(text) >= 2:
                pieces.append(text)
    page_est = max(1, raw.count(b"/Type /Page"))
    return "\n".join(pieces[:4000]), page_est, "stdlib_pdf_stream"


def _extract_docx_text(path: Path) -> tuple[str, int, str]:
    try:
        import docx  # type: ignore  # noqa: PLC0415

        doc = docx.Document(str(path))
        lines = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    lines.append(" | ".join(cells))
        return "\n".join(lines), len(lines), "python-docx"
    except ImportError:
        pass
    except Exception:
        pass

    try:
        with zipfile.ZipFile(path, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        lines: list[str] = []
        for elem in root.iter():
            if elem.tag.endswith("}p"):
                txt = "".join(t.text or "" for t in elem.iter() if t.tag.endswith("}t")).strip()
                if txt:
                    lines.append(txt)
        return "\n".join(lines), len(lines), "stdlib_zip_docx"
    except Exception:
        return "", 0, "stdlib_docx_failed"


def _extract_xlsx_text(path: Path) -> tuple[str, int, str]:
    try:
        import openpyxl  # type: ignore  # noqa: PLC0415

        wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
        out_lines: list[str] = []
        total_rows = 0
        for sname in wb.sheetnames:
            ws = wb[sname]
            out_lines.append(f"[Sheet: {sname}]")
            for row in ws.iter_rows(values_only=True):
                vals = ["" if v is None else str(v).strip() for v in row]
                if any(vals):
                    out_lines.append(" | ".join(vals))
                    total_rows += 1
        wb.close()
        return "\n".join(out_lines), total_rows, "openpyxl"
    except ImportError:
        pass
    except Exception:
        pass

    # Pure-stdlib xlsx XML reader
    try:
        with zipfile.ZipFile(path, "r") as zf:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in sroot.iter():
                    if si.tag.endswith("}si"):
                        shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
            lines: list[str] = []
            row_count = 0
            for name in sorted(zf.namelist()):
                if not (name.startswith("xl/worksheets/sheet") and name.endswith(".xml")):
                    continue
                lines.append(f"[Sheet: {Path(name).stem}]")
                wroot = ET.fromstring(zf.read(name))
                for row_el in wroot.iter():
                    if not row_el.tag.endswith("}row"):
                        continue
                    cells: list[str] = []
                    for c_el in row_el:
                        if not c_el.tag.endswith("}c"):
                            continue
                        ctype = c_el.attrib.get("t", "")
                        val_txt = ""
                        for child in c_el:
                            if child.tag.endswith("}v") and child.text is not None:
                                val_txt = child.text
                        if ctype == "s" and val_txt.isdigit():
                            idx = int(val_txt)
                            val_txt = shared[idx] if 0 <= idx < len(shared) else val_txt
                        cells.append(val_txt.strip())
                    if any(cells):
                        lines.append(" | ".join(cells))
                        row_count += 1
        return "\n".join(lines), row_count, "stdlib_zip_xlsx"
    except Exception:
        return "", 0, "stdlib_xlsx_failed"


def _select_salient_quotes(rel_name: str, text: str, max_quotes: int = 12) -> list[dict[str, str]]:
    """Index high-signal verbatim sentences/lines with exact line numbers for evidence anchoring."""
    signals = (
        "limit", "ceiling", "floor", "budget", "cost", "window", "hour", "step",
        "temp", "safety", "exclus", "prospective", "quote", "ehs", "target",
        "上限", "下限", "预算", "窗口", "步进", "互斥", "安全", "材料", "机时",
        "温度", "前瞻", "报价", "审批", "误差", "重复", "对照", "收敛",
    )
    picked: list[dict[str, str]] = []
    seen: set[str] = set()
    for line_no, raw_ln in enumerate(text.splitlines(), 1):
        clean = raw_ln.strip()
        if len(clean) < 18 or len(clean) > 260:
            continue
        if clean.startswith(("---", "===", "```", "|---")):
            continue
        low = clean.lower()
        has_num = any(ch.isdigit() for ch in clean)
        has_sig = any(tok in low for tok in signals)
        if not (has_num or has_sig):
            continue
        if clean in seen:
            continue
        seen.add(clean)
        picked.append({"source": rel_name, "location": f"L{line_no}", "quote": clean})
        if len(picked) >= max_quotes:
            break
    return picked


def _deep_iter(node: Any, prefix: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(node, Mapping):
        for k, v in node.items():
            nxt = f"{prefix}.{k}" if prefix else str(k)
            yield nxt, v
            yield from _deep_iter(v, nxt)
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            nxt = f"{prefix}[{idx}]"
            yield nxt, item
            yield from _deep_iter(item, nxt)


def _find_sections(case: Mapping[str, Any], aliases: tuple[str, ...]) -> list[tuple[str, Any]]:
    targets = {canonical_key(a) for a in aliases}
    hits: list[tuple[str, Any]] = []
    for path, val in _deep_iter(case):
        tail = path.rsplit(".", 1)[-1]
        if "[" in tail:
            continue
        if canonical_key(tail) in targets and val not in (None, "", [], {}):
            hits.append((path, val))
    return hits


def _dict_records(container: Any) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if isinstance(container, list):
        for elem in container:
            if isinstance(elem, Mapping):
                records.append(dict(elem))
    elif isinstance(container, Mapping):
        if any(isinstance(v, Mapping) for v in container.values()):
            for k, v in container.items():
                if isinstance(v, Mapping):
                    rec = dict(v)
                    rec.setdefault("name", k)
                    records.append(rec)
        else:
            records.append(dict(container))
    return records


def _pick_decimal(rec: Mapping[str, Any], keys: tuple[str, ...]) -> Decimal | None:
    for k in keys:
        if k in rec:
            d = to_decimal(rec[k])
            if d is not None:
                return d
    return None


class CorpusHarvester:
    """Ingests an input case file or directory into a normalized HarvestedCase."""

    def __init__(self, input_target: Path) -> None:
        self.input_target = input_target

    def harvest(self) -> HarvestedCase:
        warnings: list[str] = []
        case_file, base_dir = self._locate_case()
        if case_file is None and (base_dir is None or not base_dir.is_dir()):
            return self._empty_bundle("missing", "input_path_not_found")

        case_raw: dict[str, Any] = {}
        state = "normal"
        if case_file is not None and case_file.is_file():
            raw_txt = _safe_read_text(case_file).strip()
            if not raw_txt:
                state = "empty"
                warnings.append("case_json_empty_file")
            else:
                try:
                    loaded = json.loads(raw_txt)
                    if isinstance(loaded, dict):
                        case_raw = loaded
                        if not case_raw:
                            state = "empty"
                            warnings.append("case_json_empty_object")
                    else:
                        state = "malformed"
                        warnings.append("case_json_root_not_object")
                except json.JSONDecodeError as exc:
                    state = "malformed"
                    warnings.append(f"case_json_parse_error:{exc.msg}")
        else:
            # Directory exists without case.json
            files_present = [p for p in base_dir.iterdir() if p.is_file()] if base_dir else []
            state = "empty" if not files_present else "normal"
            if not files_present:
                warnings.append("input_directory_empty")
            else:
                warnings.append("case_json_absent_using_dir_materials")

        documents, csv_tables, source_files = self._read_materials(base_dir, warnings)
        if state == "normal" and not case_raw and not documents:
            state = "empty"

        contract = case_raw.get("output_contract") if isinstance(case_raw.get("output_contract"), dict) else {}
        palette = resolve_status_palette(case_raw)
        axes = self._parse_axes(case_raw)
        single_bounds, unapplied_bounds, coupled = self._parse_constraints(case_raw, axes)
        exclusions = self._parse_exclusions(case_raw)
        objectives = self._parse_objectives(case_raw, axes)
        observations = self._parse_observations(case_raw, axes, csv_tables)
        if not objectives and observations:
            objectives = self._infer_objectives(observations, axes)
        resource_schedule = self._parse_resources(case_raw)
        candidate_plans = self._parse_plans(case_raw)

        case_id = str(case_raw["case_id"]) if case_raw.get("case_id") not in (None, "") else None
        title = str(case_raw.get("title") or case_raw.get("name") or case_id or "Experimental Parameter Optimization")

        return HarvestedCase(
            input_state=state,
            case_id=case_id,
            title=title,
            case_raw=case_raw,
            contract=contract,
            palette=palette,
            axes=axes,
            single_bounds=single_bounds,
            unapplied_bounds=unapplied_bounds,
            exclusions=exclusions,
            coupled_rules=coupled,
            objectives=objectives,
            observations=observations,
            resource_schedule=resource_schedule,
            candidate_plans=candidate_plans,
            documents=documents,
            table_rows_count=sum(len(rows) for _, rows in csv_tables),
            ingest_warnings=warnings,
            source_files=source_files,
        )

    def _empty_bundle(self, state: str, reason: str) -> HarvestedCase:
        return HarvestedCase(
            input_state=state,
            case_id=None,
            title="Unavailable Input",
            case_raw={},
            contract={},
            palette=StatusPalette(),
            axes=[],
            single_bounds=[],
            unapplied_bounds=[],
            exclusions=[],
            coupled_rules=[],
            objectives=[],
            observations=[],
            resource_schedule=ResourceSchedule(),
            candidate_plans=[],
            documents=[],
            table_rows_count=0,
            ingest_warnings=[reason],
            source_files=[],
        )

    def _locate_case(self) -> tuple[Path | None, Path | None]:
        t = self.input_target
        if t.is_file():
            return t, t.parent
        if t.is_dir():
            for cand_name in ("case.json", "input.json", "request.json"):
                cand = t / cand_name
                if cand.is_file():
                    return cand, t
            return None, t
        return None, None

    def _read_materials(
        self, base_dir: Path | None, warnings: list[str]
    ) -> tuple[list[HarvestedDocument], list[tuple[str, list[dict[str, str]]]], list[str]]:
        docs: list[HarvestedDocument] = []
        tables: list[tuple[str, list[dict[str, str]]]] = []
        file_list: list[str] = []
        if base_dir is None or not base_dir.is_dir():
            return docs, tables, file_list

        for fp in sorted(base_dir.rglob("*")):
            if not fp.is_file():
                continue
            if "__pycache__" in fp.parts or fp.name.startswith("."):
                continue
            rel = fp.relative_to(base_dir).as_posix()
            file_list.append(rel)
            ext = fp.suffix.lower()

            if ext == ".json":
                txt = _safe_read_text(fp)
                docs.append(
                    HarvestedDocument(
                        rel_name=rel,
                        kind="json",
                        char_count=len(txt),
                        pages_or_rows=txt.count("\n") + 1 if txt else 0,
                        text=txt,
                        extractor="json_text",
                        quotes=_select_salient_quotes(rel, txt, max_quotes=8),
                    )
                )
            elif ext in TEXT_SUFFIXES:
                txt = _safe_read_text(fp)
                docs.append(
                    HarvestedDocument(
                        rel_name=rel,
                        kind=ext.lstrip("."),
                        char_count=len(txt),
                        pages_or_rows=txt.count("\n") + 1 if txt else 0,
                        text=txt,
                        extractor="utf8_text",
                        quotes=_select_salient_quotes(rel, txt, max_quotes=12),
                    )
                )
            elif ext in TABLE_SUFFIXES:
                txt = _safe_read_text(fp)
                delim = "\t" if ext == ".tsv" else ","
                rows: list[dict[str, str]] = []
                try:
                    reader = csv.DictReader(io.StringIO(txt), delimiter=delim)
                    for row in reader:
                        if any((v or "").strip() for v in row.values()):
                            rows.append({str(k).strip(): str(v or "").strip() for k, v in row.items() if k is not None})
                except csv.Error:
                    warnings.append(f"csv_parse_warning:{rel}")
                tables.append((rel, rows))
                docs.append(
                    HarvestedDocument(
                        rel_name=rel,
                        kind=ext.lstrip("."),
                        char_count=len(txt),
                        pages_or_rows=len(rows),
                        text=txt,
                        extractor="stdlib_csv",
                        quotes=_select_salient_quotes(rel, txt, max_quotes=6),
                    )
                )
            elif ext == ".pdf":
                txt, pages, ext_name = _extract_pdf_text(fp)
                docs.append(
                    HarvestedDocument(
                        rel_name=rel,
                        kind="pdf",
                        char_count=len(txt),
                        pages_or_rows=pages,
                        text=txt,
                        extractor=ext_name,
                        quotes=_select_salient_quotes(rel, txt, max_quotes=14),
                    )
                )
            elif ext == ".docx":
                txt, nlines, ext_name = _extract_docx_text(fp)
                docs.append(
                    HarvestedDocument(
                        rel_name=rel,
                        kind="docx",
                        char_count=len(txt),
                        pages_or_rows=nlines,
                        text=txt,
                        extractor=ext_name,
                        quotes=_select_salient_quotes(rel, txt, max_quotes=10),
                    )
                )
            elif ext == ".xlsx":
                txt, nrows, ext_name = _extract_xlsx_text(fp)
                docs.append(
                    HarvestedDocument(
                        rel_name=rel,
                        kind="xlsx",
                        char_count=len(txt),
                        pages_or_rows=nrows,
                        text=txt,
                        extractor=ext_name,
                        quotes=_select_salient_quotes(rel, txt, max_quotes=10),
                    )
                )
        return docs, tables, file_list

    def _parse_axes(self, case: Mapping[str, Any]) -> list[AxisGrid]:
        aliases = (
            "finite_domains",
            "parameters",
            "parameter_domains",
            "parameter_ranges",
            "domains",
            "factors",
            "variables",
        )
        seen: set[str] = set()
        axes: list[AxisGrid] = []
        for path, val in _find_sections(case, aliases):
            if "candidate_plans" in path or "observations" in path:
                continue
            for item in _dict_records(val):
                name = str(item.get("name") or item.get("parameter") or item.get("key") or "").strip()
                if not name:
                    continue
                ck = canonical_key(name)
                if ck in seen:
                    continue
                raw_levels = item.get("values") or item.get("levels") or item.get("allowed") or item.get("grid")
                enum_vals: tuple[Decimal, ...] = ()
                if isinstance(raw_levels, list):
                    parsed = [to_decimal(v) for v in raw_levels]
                    enum_vals = tuple(sorted({v for v in parsed if v is not None}))
                lo = _pick_decimal(item, ("min_val", "min", "minimum", "lower", "low", "range_min"))
                hi = _pick_decimal(item, ("max_val", "max", "maximum", "upper", "high", "range_max"))
                step = _pick_decimal(item, ("step_size", "step", "increment", "resolution", "grid_step"))
                if enum_vals and lo is None:
                    lo = min(enum_vals)
                if enum_vals and hi is None:
                    hi = max(enum_vals)
                axes.append(
                    AxisGrid(
                        name=name,
                        unit=str(item.get("unit") or item.get("units") or "").strip() or None,
                        low=lo,
                        high=hi,
                        step=step,
                        enumerated=enum_vals,
                        hardware_floor=_pick_decimal(item, ("hardware_floor", "equipment_min")),
                        hardware_ceiling=_pick_decimal(item, ("hardware_ceiling", "equipment_max")),
                        material_floor=_pick_decimal(item, ("material_floor", "material_min")),
                        material_ceiling=_pick_decimal(item, ("material_ceiling", "material_max")),
                        safety_floor=_pick_decimal(item, ("safety_floor", "safety_min")),
                        safety_ceiling=_pick_decimal(item, ("safety_ceiling", "safety_max")),
                        basis=str(item.get("constraint_basis") or item.get("basis") or item.get("source") or "").strip(),
                        origin=path,
                    )
                )
                seen.add(ck)
        return axes

    def _parse_constraints(
        self, case: Mapping[str, Any], axes: list[AxisGrid]
    ) -> tuple[list[BoundClause], list[dict[str, Any]], list[CoupledInequality]]:
        axis_map = {canonical_key(ax.name): ax.name for ax in axes}
        applied: list[BoundClause] = []
        unapplied: list[dict[str, Any]] = []
        coupled: list[CoupledInequality] = []

        for path, val in _find_sections(case, ("coupled_constraints", "linear_constraints", "algebraic_constraints")):
            for idx, item in enumerate(_dict_records(val), 1):
                expr = str(item.get("expression") or item.get("formula") or item.get("expr") or "").strip()
                if expr:
                    coupled.append(
                        CoupledInequality(
                            rule_id=str(item.get("id") or f"CC-{idx:02d}"),
                            expression=expr,
                            description=str(item.get("description") or item.get("basis") or "").strip(),
                        )
                    )

        for path, val in _find_sections(case, ("constraints", "limits", "restrictions", "rules")):
            if "coupled" in path or "mutual" in path:
                continue
            for idx, item in enumerate(_dict_records(val), 1):
                expr = str(item.get("expression") or item.get("formula") or "").strip()
                if expr and not item.get("parameter"):
                    coupled.append(
                        CoupledInequality(
                            rule_id=str(item.get("id") or f"CC-R{idx:02d}"),
                            expression=expr,
                            description=str(item.get("description") or "").strip(),
                        )
                    )
                    continue
                pname = str(item.get("parameter") or item.get("name") or item.get("key") or "").strip()
                matched = axis_map.get(canonical_key(pname))
                if not matched:
                    unapplied.append({"constraint": item, "reason": "parameter_not_in_domains", "source": path})
                    continue
                lo = _pick_decimal(item, ("min", "minimum", "lower", "min_val"))
                hi = _pick_decimal(item, ("max", "maximum", "upper", "max_val"))
                op = str(item.get("op") or item.get("operator") or "").strip() or None
                thr = _pick_decimal(item, ("value", "threshold", "limit"))
                if lo is None and hi is None and (op is None or thr is None):
                    unapplied.append({"constraint": item, "reason": "no_numeric_bound", "source": path})
                    continue
                applied.append(
                    BoundClause(
                        parameter=matched,
                        op=op,
                        threshold=thr,
                        low=lo,
                        high=hi,
                        label=str(item.get("description") or item.get("id") or "").strip(),
                        origin=path,
                    )
                )
        return applied, unapplied, coupled

    def _parse_exclusions(self, case: Mapping[str, Any]) -> list[ExclusionRule]:
        rules: list[ExclusionRule] = []
        for path, val in _find_sections(case, ("mutual_exclusions", "exclusions", "forbidden_combinations")):
            for idx, item in enumerate(_dict_records(val), 1):
                raw_conds = item.get("conditions") or item.get("clauses") or []
                conds: list[ExclusionCondition] = []
                if isinstance(raw_conds, list):
                    for c in raw_conds:
                        if not isinstance(c, Mapping):
                            continue
                        p = str(c.get("parameter") or c.get("name") or "").strip()
                        op = str(c.get("op") or c.get("operator") or ">=").strip()
                        v = _pick_decimal(c, ("value", "threshold", "limit"))
                        if p and v is not None:
                            conds.append(ExclusionCondition(parameter=p, op=op, value=v))
                if conds:
                    rules.append(
                        ExclusionRule(
                            rule_id=str(item.get("id") or f"MX-{idx:02d}"),
                            description=str(item.get("description") or "").strip(),
                            conditions=tuple(conds),
                            downgrade_hint=str(item.get("downgrade_rule") or item.get("mitigation") or "").strip(),
                        )
                    )
        return rules

    def _parse_objectives(self, case: Mapping[str, Any], axes: list[AxisGrid]) -> list[ObjectiveSpec]:
        objs: list[ObjectiveSpec] = []
        seen: set[str] = set()
        for path, val in _find_sections(case, ("objectives", "responses", "response", "targets", "metrics")):
            if "candidate_plans" in path:
                continue
            for item in _dict_records(val):
                name = str(item.get("name") or item.get("metric") or item.get("key") or "").strip()
                if not name:
                    continue
                ck = canonical_key(name)
                if ck in seen:
                    continue
                raw_dir = str(item.get("direction") or item.get("goal") or item.get("sense") or "maximize").strip().lower()
                direction = "minimize" if raw_dir in ("minimize", "min", "lower", "decrease") else "maximize"
                objs.append(
                    ObjectiveSpec(
                        name=name,
                        direction=direction,
                        unit=str(item.get("unit") or item.get("units") or "").strip() or None,
                        target=_pick_decimal(item, ("target", "threshold", "goal_value")),
                        inferred=False,
                        origin=path,
                    )
                )
                seen.add(ck)
        return objs

    def _parse_observations(
        self,
        case: Mapping[str, Any],
        axes: list[AxisGrid],
        csv_tables: list[tuple[str, list[dict[str, str]]]],
    ) -> list[ObservationPoint]:
        axis_map = {canonical_key(ax.name): ax.name for ax in axes}
        points: list[ObservationPoint] = []
        dedup: set[str] = set()

        def _ingest_row(row_map: Mapping[str, Any], src: str) -> None:
            flat: dict[str, Decimal] = {}
            for k, v in row_map.items():
                if isinstance(v, Mapping):
                    for sk, sv in v.items():
                        d = to_decimal(sv)
                        if d is not None:
                            flat[f"{k}.{sk}"] = d
                else:
                    d = to_decimal(v)
                    if d is not None:
                        flat[str(k)] = d
            p_vals: dict[str, Decimal] = {}
            r_vals: dict[str, Decimal] = {}
            for k, d in flat.items():
                matched = axis_map.get(canonical_key(k))
                if matched:
                    p_vals[matched] = d
                else:
                    r_vals[k] = d
            if not p_vals:
                return
            sig = json.dumps(
                [{k: str(v) for k, v in sorted(p_vals.items())}, {k: str(v) for k, v in sorted(r_vals.items())}],
                sort_keys=True,
            )
            if sig in dedup:
                return
            dedup.add(sig)
            points.append(ObservationPoint(row_index=len(points) + 1, parameters=p_vals, responses=r_vals, origin=src))

        for path, val in _find_sections(case, ("observations", "runs", "data", "measurements", "experiments", "records")):
            items = val if isinstance(val, list) else [val]
            for entry in items:
                if isinstance(entry, Mapping):
                    _ingest_row(entry, path)

        for rel_name, rows in csv_tables:
            for row in rows:
                _ingest_row(row, rel_name)

        return points

    def _infer_objectives(self, observations: list[ObservationPoint], axes: list[AxisGrid]) -> list[ObjectiveSpec]:
        axis_keys = {canonical_key(ax.name) for ax in axes}
        ignored = {"id", "run", "run_id", "row", "index", "batch", "replicate", "trial"}
        for obs in observations[:5]:
            for rname in obs.responses:
                ck = canonical_key(rname)
                if ck not in axis_keys and ck not in ignored:
                    return [ObjectiveSpec(name=rname, direction="maximize", inferred=True, origin=obs.origin)]
        return []

    def _parse_resources(self, case: Mapping[str, Any]) -> ResourceSchedule:
        merged: dict[str, Any] = {}
        origin = "case.json"
        for path, val in _find_sections(
            case,
            (
                "prospective_resource_contract",
                "resource_contract",
                "booking_contract",
                "budget",
                "cost_model",
                "cost",
            ),
        ):
            if isinstance(val, Mapping):
                origin = path
                for k, v in val.items():
                    merged.setdefault(k, v)
            else:
                dec = to_decimal(val)
                if dec is not None:
                    merged.setdefault("cost_per_run", dec)

        # Also check top-level budget scalars
        for key in ("budget_limit", "max_cost", "cost_limit", "max_runs", "cost_per_run", "schedule_limit_hours"):
            if key in case and key not in merged:
                merged[key] = case[key]

        def _int_opt(keys: tuple[str, ...]) -> int | None:
            d = _pick_decimal(merged, keys)
            return int(d) if d is not None else None

        return ResourceSchedule(
            currency=str(merged.get("currency") or "").strip() or None,
            budget_limit=_pick_decimal(merged, ("budget_limit", "limit", "amount", "max_cost", "total", "cost_limit")),
            schedule_limit_hours=_pick_decimal(merged, ("schedule_limit_hours", "max_hours", "time_limit_hours")),
            max_booking_windows=_int_opt(("max_booking_windows", "max_windows", "booking_limit")),
            samples_per_window=_int_opt(("samples_per_window", "batch_per_window", "slot_capacity")),
            instrument_rate_per_hour=_pick_decimal(merged, ("instrument_rate_per_hour", "hourly_rate", "machine_rate")),
            hours_per_sample=_pick_decimal(merged, ("hours_per_sample", "time_per_sample_hours", "machine_hours_per_run")),
            reagent_gas_per_sample=_pick_decimal(merged, ("reagent_gas_per_sample", "reagent_per_sample", "material_per_sample")),
            consumable_per_sample=_pick_decimal(merged, ("consumable_per_sample", "consumables_per_sample")),
            setup_fee=_pick_decimal(merged, ("setup_fee", "fixed_fee", "calibration_fee")),
            cost_per_run=_pick_decimal(merged, ("cost_per_run", "per_run", "unit_cost")),
            max_runs=_int_opt(("max_runs", "run_limit", "max_experiments", "budget_runs")),
            disclaimer=str(merged.get("disclaimer") or "").strip(),
            origin=origin,
        )

    def _parse_plans(self, case: Mapping[str, Any]) -> list[PlanProposal]:
        plans: list[PlanProposal] = []
        for path, val in _find_sections(case, ("candidate_plans", "versioned_plans", "plans", "proposals")):
            for idx, item in enumerate(_dict_records(val), 1):
                vid = str(item.get("version_id") or item.get("id") or item.get("name") or f"plan_v{idx}").strip()
                raw_params = item.get("parameters") or item.get("settings") or {}
                params: dict[str, Decimal] = {}
                if isinstance(raw_params, Mapping):
                    for pk, pv in raw_params.items():
                        d = to_decimal(pv)
                        if d is not None:
                            params[str(pk)] = d
                raw_resp = item.get("expected_responses") or item.get("responses") or {}
                rmap: dict[str, Decimal] = {}
                if isinstance(raw_resp, Mapping):
                    for rk, rv in raw_resp.items():
                        d = to_decimal(rv)
                        if d is not None:
                            rmap[str(rk)] = d
                exp_score = _pick_decimal(
                    item, ("expected_response_score", "expected_response", "expected_score", "predicted_response")
                )
                if exp_score is None and rmap:
                    exp_score = next(iter(rmap.values()))
                sc = _pick_decimal(item, ("sample_count", "runs", "n_samples", "total_runs"))
                controls = tuple(str(x).strip() for x in (item.get("controls_specified") or item.get("controls") or []) if str(x).strip())
                safety = tuple(
                    str(x).strip()
                    for x in (item.get("safety_prerequisites") or item.get("safety_checks") or [])
                    if str(x).strip()
                )
                eq_raw = item.get("equipment_status") or {}
                eq_map = {str(k): str(v) for k, v in eq_raw.items()} if isinstance(eq_raw, Mapping) else {}
                plans.append(
                    PlanProposal(
                        version_id=vid,
                        label=str(item.get("label") or item.get("title") or vid).strip(),
                        sample_count=int(sc) if sc is not None else 0,
                        parameters=params,
                        expected_response=exp_score,
                        response_map=rmap,
                        controls=controls,
                        safety_prerequisites=safety,
                        equipment_status=eq_map,
                        notes=str(item.get("notes") or "").strip(),
                    )
                )
        return plans
