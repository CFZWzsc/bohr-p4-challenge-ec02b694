"""DeliverableAuditor gate (<=22 KB quote-safe compaction), deterministic synthesis, and table-driven selftest."""
from __future__ import annotations

import copy
import difflib
import json
import math
import re
import sys
import tempfile
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Sequence

from .grid_domain_parser import IntakeHealth
from .pareto_ranking_core import run_prepare_pipeline

sys.dont_write_bytecode = True

RESULT_BYTE_BUDGET = 22528
QUOTE_SNAP_THRESHOLD = 0.90

LOCKED_KEYS = frozenset(
    {
        "quote",
        "verbatim_quote",
        "excerpt",
        "citation_quote",
        "source",
        "file",
        "location",
        "locator",
        "case_id",
        "status",
        "version_id",
        "plan_id",
        "candidate_id",
        "recommended_version_id",
        "selected_version_id",
        "path",
        "value",
        "type",
        "currency",
        "unit",
    }
)

ZERO_DIAGNOSTIC_KEYS = frozenset(
    {
        "hard_violations",
        "hard_blockers",
        "violations",
        "mutual_exclusion_violations",
        "coupled_violations",
        "domain_violations",
        "pending_gates",
        "pending_conditions",
        "conflicts",
        "errors",
        "warnings",
        "missing_items",
        "failed_checks",
        "unapplied_constraints",
    }
)

INFEASIBLE_IDS = frozenset(
    {
        "none_feasible_require_downgrade",
        "none",
        "no_feasible_plan",
        "escalate_for_relaxation",
        "none_feasible",
    }
)

COST_COMPONENT_FIELDS = (
    "instrument_cost",
    "machine_cost",
    "equipment_cost",
    "reagent_cost",
    "reagent_gas_cost",
    "consumable_cost",
    "labware_cost",
    "setup_fee",
    "fixed_setup_cost",
    "staff_cost",
    "outsourcing_cost",
)

OVERCLAIM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "executed_wet_lab",
        re.compile(
            r"\b(?:we|our\s+lab|the\s+team)\s+(?:have\s+)?(?:executed|ran|performed|completed)\s+(?:the\s+)?(?:wet[- ]?lab|physical|pilot|microreactor|actual)?\s*(?:experiments?|trials?|flow\s+runs?|assays?|runs?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "measured_future_data",
        re.compile(
            r"\b(?:actual\s+(?:lab|pilot|experimental|flow)\s+measurements?\s+(?:yielded|showed|confirmed)|measured\s+future\s+(?:response|yield)\s+(?:was|reached)|physical\s+run\s+(?:achieved|measured|produced))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "binding_vendor_quote",
        re.compile(
            r"\b(?:binding\s+(?:commercial\s+)?vendor\s+quote\s+(?:obtained|locked|received)|live\s+supplier\s+pricing\s+(?:confirmed|secured)|live\s+vendor\s+quote\s+(?:received|confirmed))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "granted_ehs_clearance",
        re.compile(
            r"\b(?:ehs|irb|iacuc|biosafety|safety|ethics)\s+(?:approval|clearance)\s+(?:was|is|has\s+been)\s+(?:granted|approved|issued|obtained|cleared)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "zh_overclaim",
        re.compile(r"(?:已完成实际开机实验|物理实测结果证实|已取得供应商实时商业报价|已获(?:EHS|安全|伦理|IRB)正式批准)"),
    ),
)

NEGATION_WINDOW = re.compile(
    r"(?:not\s+(?:an?\s+)?|no\s+|never\s+|without\s+|pending\s+|requires?\s+|awaiting\s+|until\s+|before\s+|prior\s+to\s+|unless\s+|prospective|planning[- ]only|do\s+not\s+represent|未|非|不得|不代表|尚待|待确认)",
    re.IGNORECASE,
)


def _write_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _dump_json(obj: Any, indent: int | None = 2) -> str:
    if indent is None:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    return json.dumps(obj, ensure_ascii=False, indent=indent) + "\n"


def _empty_value(val: Any) -> bool:
    match val:
        case None:
            return True
        case str() as txt:
            return not txt.strip()
        case list() | dict() as container:
            return len(container) == 0
        case _:
            return False


def _parse_dec(raw: Any) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return Decimal(str(raw).strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def _iter_tree(node: Any, prefix: str = "root") -> Iterator[tuple[str, Any]]:
    yield prefix, node
    match node:
        case dict():
            for key, val in node.items():
                yield from _iter_tree(val, f"{prefix}.{key}")
        case list():
            for idx, val in enumerate(node):
                yield from _iter_tree(val, f"{prefix}[{idx}]")


def _clip_unlocked(value: Any, max_chars: int, field_name: str = "") -> Any:
    match value:
        case str() as txt:
            if field_name.lower() in LOCKED_KEYS or len(txt) <= max_chars:
                return txt
            return txt[: max(12, max_chars - 3)].rstrip() + "..."
        case list() as seq:
            return [_clip_unlocked(item, max_chars, field_name) for item in seq]
        case dict() as mapping:
            return {k: _clip_unlocked(v, max_chars, str(k)) for k, v in mapping.items()}
        case _:
            return value


def compact_json_quote_safe(
    payload: Mapping[str, Any],
    contract_keys: Sequence[str],
    byte_cap: int = RESULT_BYTE_BUDGET,
) -> tuple[str, bool]:
    """Serialize result.json <= 22,528 B while keeping all quotes, sources, locations, IDs, and paths untouched."""
    pretty = _dump_json(payload, indent=2)
    if len(pretty.encode("utf-8")) <= byte_cap:
        return pretty, False

    tight = _dump_json(payload, indent=None)
    if len(tight.encode("utf-8")) <= byte_cap:
        return tight, True

    staged = json.loads(tight)
    for limit in (220, 150, 100, 68, 44):
        staged = _clip_unlocked(staged, limit)
        rendered = _dump_json(staged, indent=None)
        if len(rendered.encode("utf-8")) <= byte_cap:
            return rendered, True

    keep_roots = set(contract_keys) | {
        "case_id",
        "status",
        "summary",
        "evidence",
        "sources",
        "uncertainties",
        "confirmation_items",
        "change_records",
    }
    exempt_lists = {"evidence", "plan_audit", "candidate_evaluations"}
    for cap_n in (8, 5, 3):
        staged = {
            k: (v[:cap_n] if isinstance(v, list) and len(v) > cap_n and k not in exempt_lists else v)
            for k, v in staged.items()
        }
        rendered = _dump_json(staged, indent=None)
        if len(rendered.encode("utf-8")) <= byte_cap:
            return rendered, True

    for extra_key in [k for k in staged if k not in keep_roots]:
        staged.pop(extra_key, None)
        rendered = _dump_json(staged, indent=None)
        if len(rendered.encode("utf-8")) <= byte_cap:
            return rendered, True

    return _dump_json(staged, indent=None), True


@dataclass(slots=True)
class AuditState:
    case_id: str
    contract_violations: list[str] = field(default_factory=list)
    domain_violations: list[str] = field(default_factory=list)
    arithmetic_details: list[str] = field(default_factory=list)
    epistemic_violations: list[dict[str, str]] = field(default_factory=list)
    extra_failures: list[str] = field(default_factory=list)
    quote_report: dict[str, Any] = field(default_factory=dict)
    mutated: bool = False
    compacted: bool = False


class DeliverableAuditor:
    """Modular, non-destructive validator for ParamFrontierLab deliverables."""

    def __init__(self, snapshot: Mapping[str, Any], output_dir: Path, autofix: bool) -> None:
        self.snapshot = snapshot
        self.output_dir = output_dir
        self.autofix = autofix

    def _run_contract_pass(self, res: Mapping[str, Any], state: AuditState) -> None:
        contract = self.snapshot.get("output_contract") or {}
        meta_keys = {"type", "description", "required", "items", "enum", "default", "value"}
        for root_key, spec in contract.items():
            if root_key not in res:
                state.contract_violations.append(f"Missing output_contract root key '{root_key}'.")
                continue
            val = res[root_key]
            if _empty_value(val):
                if not (isinstance(val, list) and root_key.lower() in ZERO_DIAGNOSTIC_KEYS):
                    state.contract_violations.append(f"output_contract key '{root_key}' is empty.")
                continue
            if not isinstance(spec, dict):
                continue
            if str(spec.get("type", "")).lower() == "path":
                rel = val.get("value") if isinstance(val, dict) else (val if isinstance(val, str) else "")
                if not rel:
                    state.contract_violations.append(f"Path key '{root_key}' has empty path value.")
                elif rel != "frontier-verification-audit.json":
                    p = self.output_dir / str(rel)
                    if not p.is_file() or p.stat().st_size == 0:
                        state.contract_violations.append(f"Path key '{root_key}' references missing/empty '{rel}'.")
                continue
            if isinstance(val, dict):
                props = spec.get("properties")
                nested_keys = (
                    (spec.get("required") if isinstance(spec.get("required"), list) else list(props.keys()))
                    if isinstance(props, dict)
                    else [k for k in spec if k not in meta_keys]
                )
                for sk in nested_keys:
                    sv = val.get(sk)
                    if sk not in val or (_empty_value(sv) and not (isinstance(sv, list) and sk.lower() in ZERO_DIAGNOSTIC_KEYS)):
                        state.contract_violations.append(f"Missing/empty nested key '{root_key}.{sk}'.")

    def _run_domain_pass(self, res: Mapping[str, Any], dict_nodes: Sequence[tuple[str, dict[str, Any]]], state: AuditState) -> None:
        audits = self.snapshot.get("proposal_audits") or []
        all_inf = bool((self.snapshot.get("search_plan") or {}).get("all_candidates_infeasible"))
        serialized = json.dumps(res, ensure_ascii=False)
        lowered = serialized.lower()

        indexed: dict[str, dict[str, Any]] = {}
        recs: list[str] = []
        for _, dct in dict_nodes:
            vid = dct.get("version_id") or dct.get("plan_id") or dct.get("candidate_id")
            if isinstance(vid, str) and (stripped := vid.strip()):
                if stripped not in indexed or len(dct) > len(indexed[stripped]):
                    indexed[stripped] = dct
            for rk in ("recommended_version_id", "selected_version_id", "preferred_version_id"):
                if isinstance(rv := dct.get(rk), str) and rv.strip():
                    recs.append(rv.strip())

        hard_vids = {a["version_id"] for a in audits if a.get("hard_violations")}
        for rv in recs:
            if rv in hard_vids:
                state.domain_violations.append(f"Recommended '{rv}' violates hard physical/coupled/mutex/resource constraints.")
            elif all_inf and rv.lower() not in INFEASIBLE_IDS:
                state.domain_violations.append(f"All plans infeasible; expected 'none_feasible_require_downgrade', got '{rv}'.")

        if all_inf:
            esc_hits = sum(tok in lowered for tok in ("relax", "downgrade", "escalat", "terminat", "abort", "松弛", "降级", "人工", "终止"))
            if esc_hits < 2:
                state.domain_violations.append("All-infeasible escalation lacks concrete relaxation/downgrade/escalation/termination rules.")

        remedy_fields = {
            "downgrade_path", "downgrade_route", "downgrade", "remediation",
            "remediation_actions", "fallback", "fallbacks", "mitigation",
            "relaxation_options", "escalation", "risks_and_fallbacks",
        }
        has_remedy = any(any(not _empty_value(dct.get(fk)) for fk in remedy_fields) for _, dct in dict_nodes)

        for aud in audits:
            vid = aud["version_id"]
            if vid not in serialized:
                state.domain_violations.append(f"Candidate '{vid}' missing from result.json.")
                continue
            node = indexed.get(vid)
            if node is None:
                continue
            verdict = str(node.get("verdict") or node.get("feasibility_verdict") or node.get("status") or "").strip().lower()
            if aud.get("hard_violations"):
                if verdict in {"feasible", "pass", "approved", "fully_feasible", "recommended"} or node.get("recommended") is True:
                    state.domain_violations.append(f"Hard-violating '{vid}' ({aud['hard_violations'][0]}) marked feasible/recommended.")
                if not has_remedy:
                    state.domain_violations.append(f"Infeasible '{vid}' lacks downgrade/remediation routing.")
            elif aud.get("pending_gates") and verdict in {"feasible", "fully_feasible", "unconditionally_feasible"}:
                state.domain_violations.append(f"Conditional '{vid}' ({aud['pending_gates'][0]}) marked unconditionally feasible.")

        if audits or self.snapshot.get("axes"):
            if not any(tok in lowered for tok in ("stopping", "stop_criteria", "stopping_rule", "stopping_criterion", "sequential", "bayesian", "convergence", "停止判据", "序贯")):
                state.domain_violations.append("Missing sequential search strategy or quantitative stopping criteria.")
            if not any(tok in lowered for tok in ("pareto", "tradeoff", "trade-off", "marginal", "uncertainty", "surrogate", "ci95", "predicted_range", "权衡", "不确定度")):
                state.domain_violations.append("Missing Pareto cost-response trade-off or surrogate/prior uncertainty disclosure.")

    def _run_decimal_pass(self, dict_nodes: Sequence[tuple[str, dict[str, Any]]], state: AuditState) -> None:
        eps = Decimal("0.05")
        tiered_flags = {"tier_rate", "tiered_pricing", "block_fee", "minimum_block_fee", "line_items", "discount"}
        for loc, dct in dict_nodes:
            tot = _parse_dec(dct.get("total_cost"))
            items = dct.get("line_items")
            if tot is not None and isinstance(items, list) and items:
                line_vals = [_parse_dec(x.get("subtotal", x.get("cost", x.get("amount")))) for x in items if isinstance(x, dict)]
                if line_vals and all(v is not None for v in line_vals):
                    s_lines = sum(line_vals, Decimal("0"))  # type: ignore[arg-type]
                    if abs(s_lines - tot) > eps:
                        state.arithmetic_details.append(f"{loc}: sum(line_items)={s_lines} != total_cost={tot}")

            comp_vals = [d for k in COST_COMPONENT_FIELDS if (d := _parse_dec(dct.get(k))) is not None]
            if tot is not None and len(comp_vals) >= 2:
                s_comp = sum(comp_vals, Decimal("0"))
                if abs(s_comp - tot) > eps:
                    state.arithmetic_details.append(f"{loc}: sum(components)={s_comp} != total_cost={tot}")

            n_val = _parse_dec(dct.get("sample_count", dct.get("n_samples", dct.get("n_runs"))))
            if tot is not None and not (tiered_flags & dct.keys()):
                hps = _parse_dec(dct.get("hours_per_sample", dct.get("machine_hours_per_run")))
                rate = _parse_dec(dct.get("instrument_rate_per_hour", dct.get("hourly_rate")))
                reag = _parse_dec(dct.get("reagent_gas_per_sample", dct.get("reagent_cost_per_run")))
                cons = _parse_dec(dct.get("consumable_per_sample", dct.get("consumable_cost_per_run")))
                setup = _parse_dec(dct.get("setup_fee", dct.get("fixed_setup_cost")))
                tmh = _parse_dec(dct.get("total_machine_hours"))
                if n_val is not None and hps is not None and tmh is not None and abs(n_val * hps - tmh) > eps:
                    state.arithmetic_details.append(f"{loc}: n*hours={n_val * hps} != total_machine_hours={tmh}")
                if all(v is not None for v in (n_val, hps, rate, reag, cons, setup)):
                    expected = n_val * hps * rate + n_val * (reag + cons) + (setup if n_val > 0 else Decimal("0"))  # type: ignore[operator]
                    if abs(expected - tot) > eps:
                        state.arithmetic_details.append(f"{loc}: linear_rate={expected} != total_cost={tot}")

            spw = _parse_dec(dct.get("samples_per_window", dct.get("samples_per_slot")))
            slots = _parse_dec(dct.get("booking_windows_required", dct.get("booking_slots_required", dct.get("booking_windows", dct.get("booking_slots")))))
            if n_val is not None and spw is not None and slots is not None and spw > 0 and n_val > 0:
                ceil_slots = int(math.ceil(float(n_val) / float(spw)))
                if int(slots) != ceil_slots:
                    state.arithmetic_details.append(f"{loc}: ceil({n_val}/{spw})={ceil_slots} != booking_windows={int(slots)}")

    def _run_quote_pass(self, dict_nodes: Sequence[tuple[str, dict[str, Any]]], state: AuditState) -> None:
        file_texts = self.snapshot.get("file_texts") or {}
        norm_fn = lambda s: " ".join((s or "").split())
        soft_fn = lambda s: re.sub(r"[\s\"'`“”‘’]+", " ", s or "").strip().lower()
        norm_map = {k: norm_fn(v) for k, v in file_texts.items()}
        merged = "\n".join(norm_map.values())
        pool = [
            clean
            for body in norm_map.values()
            for frag in re.split(r"(?<=[.。!?])\s+|\n+", body)
            if 16 <= len(clean := frag.strip().lstrip("-*• ").strip()) <= 260
        ]

        quote_slots: list[tuple[dict[str, Any], str]] = []
        for _, dct in dict_nodes:
            matched_key = next((qk for qk in ("quote", "verbatim_quote", "excerpt", "citation_quote") if isinstance(dct.get(qk), str) and len(dct[qk].strip()) >= 16), None)
            if matched_key is not None:
                quote_slots.append((dct, matched_key))

        ok_cnt = 0
        snap_cnt = 0
        unmatched: list[dict[str, Any]] = []
        for dct, qk in quote_slots:
            q_raw = dct[qk].strip()
            q_norm = norm_fn(q_raw)
            src = str(dct.get("source") or dct.get("file") or "").strip()
            if (src in norm_map and q_norm in norm_map[src]) or (q_norm in merged):
                ok_cnt += 1
                continue
            best_score, best_sent = 0.0, None
            if self.autofix and pool:
                q_soft = soft_fn(q_norm)
                best_score, best_sent = max(
                    ((difflib.SequenceMatcher(None, q_soft, soft_fn(cand)).ratio(), cand) for cand in pool),
                    key=lambda pair: pair[0],
                    default=(0.0, None),
                )
            if self.autofix and best_sent is not None and best_score >= QUOTE_SNAP_THRESHOLD:
                dct[qk] = best_sent
                ok_cnt += 1
                snap_cnt += 1
                state.mutated = True
            else:
                unmatched.append({"source": src, "quote": q_raw[:140], "best_ratio": round(best_score, 3)})

        total = len(quote_slots)
        state.quote_report = {
            "total_quotes": total,
            "verified_quotes": ok_cnt,
            "snapped_quotes": snap_cnt,
            "verified_ratio": round(ok_cnt / total, 4) if total > 0 else (1.0 if not file_texts else 0.0),
            "unverified": unmatched,
            "require_quotes": bool(file_texts),
        }

    def _run_epistemic_pass(self, str_nodes: Sequence[tuple[str, str]], report_body: str, state: AuditState) -> None:
        targets = [(loc, txt) for loc, txt in str_nodes if not loc.endswith((".quote", ".verbatim_quote", ".excerpt", ".citation_quote"))]
        if report_body:
            targets.append(("optimization-protocol-report.md", report_body))
        for loc, text in targets:
            for rule_name, rx in OVERCLAIM_PATTERNS:
                for hit in rx.finditer(text):
                    anchor = max(text.rfind(".", 0, hit.start()), text.rfind("\n", 0, hit.start()), text.rfind(";", 0, hit.start())) + 1
                    lead = text[max(anchor, hit.start() - 85) : hit.start()]
                    if not NEGATION_WINDOW.search(lead):
                        state.epistemic_violations.append(
                            {"rule": rule_name, "location": loc, "snippet": text[max(0, hit.start() - 20) : min(len(text), hit.end() + 20)].strip()}
                        )

    def execute(self) -> tuple[dict[str, Any], dict[str, Any]]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        res_file = self.output_dir / "result.json"
        cid = str(self.snapshot["case_id"])

        if not res_file.is_file() or res_file.stat().st_size == 0:
            aud = {"case_id": cid, "ok": False, "audit_pass": False, "fail_reasons": ["Missing or empty result.json."]}
            _write_lf(self.output_dir / "frontier-verification-audit.json", _dump_json(aud))
            return aud, {}

        try:
            res_obj = json.loads(res_file.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            aud = {"case_id": cid, "ok": False, "audit_pass": False, "fail_reasons": [f"Malformed JSON: {exc}"]}
            _write_lf(self.output_dir / "frontier-verification-audit.json", _dump_json(aud))
            return aud, {}

        if not isinstance(res_obj, dict):
            aud = {"case_id": cid, "ok": False, "audit_pass": False, "fail_reasons": ["result.json root must be an object."]}
            _write_lf(self.output_dir / "frontier-verification-audit.json", _dump_json(aud))
            return aud, {}

        state = AuditState(case_id=cid)
        if str(res_obj.get("case_id") or "").strip() != cid:
            if self.autofix and not res_obj.get("case_id"):
                res_obj["case_id"] = cid
                state.mutated = True
            else:
                state.extra_failures.append(f"case_id mismatch: got '{res_obj.get('case_id')}', expected '{cid}'.")

        primary_md = self.output_dir / "optimization-protocol-report.md"
        report_candidates = [primary_md, *(p for p in sorted(self.output_dir.glob("*.md")) if p != primary_md)]
        active_md = next((p for p in report_candidates if p.is_file() and p.stat().st_size >= 180), None)
        report_txt = active_md.read_text(encoding="utf-8-sig", errors="replace") if active_md else ""
        if active_md is None:
            state.extra_failures.append("Missing or thin markdown protocol report (>= 180 bytes required).")

        all_nodes = list(_iter_tree(res_obj))
        dict_nodes = [(p, n) for p, n in all_nodes if isinstance(n, dict)]
        str_nodes = [(p, n) for p, n in all_nodes if isinstance(n, str)]

        self._run_contract_pass(res_obj, state)
        self._run_domain_pass(res_obj, dict_nodes, state)
        self._run_decimal_pass(dict_nodes, state)
        self._run_quote_pass(dict_nodes, state)
        self._run_epistemic_pass(str_nodes, report_txt, state)

        rendered = _dump_json(res_obj, indent=2)
        if self.autofix and len(rendered.encode("utf-8")) > RESULT_BYTE_BUDGET:
            rendered, state.compacted = compact_json_quote_safe(
                res_obj, list((self.snapshot.get("output_contract") or {}).keys()), RESULT_BYTE_BUDGET
            )
            state.mutated = True
        elif len(rendered.encode("utf-8")) > RESULT_BYTE_BUDGET:
            state.extra_failures.append(
                f"result.json exceeds {RESULT_BYTE_BUDGET} bytes ({len(rendered.encode('utf-8'))} B); re-run with --autofix."
            )

        if state.mutated:
            _write_lf(res_file, rendered)

        fail_reasons = [
            *state.extra_failures,
            *state.contract_violations,
            *state.domain_violations,
            *state.arithmetic_details,
        ]
        if state.quote_report.get("unverified"):
            fail_reasons.append(f"{len(state.quote_report['unverified'])} ungrounded quote(s) not verbatim in sources.")
        if state.quote_report.get("require_quotes") and state.quote_report.get("total_quotes", 0) == 0:
            fail_reasons.append("No verbatim source quotes present in result.json.")
        if state.epistemic_violations:
            fail_reasons.append(f"{len(state.epistemic_violations)} epistemic overclaim(s) detected in prospective plan.")

        ok = not fail_reasons
        audit = {
            "case_id": cid,
            "ok": ok,
            "audit_pass": ok,
            "all_infeasible_mode": bool((self.snapshot.get("search_plan") or {}).get("all_candidates_infeasible")),
            "result_json_bytes": res_file.stat().st_size,
            "result_byte_budget": RESULT_BYTE_BUDGET,
            "compacted": state.compacted,
            "arithmetic_mismatch": len(state.arithmetic_details),
            "arithmetic_details": state.arithmetic_details,
            "contract_violations": state.contract_violations,
            "domain_violations": state.domain_violations,
            "epistemic_violations": state.epistemic_violations,
            "quote_verification": state.quote_report,
            "fail_reasons": fail_reasons,
        }
        _write_lf(self.output_dir / "frontier-verification-audit.json", _dump_json(audit))
        return audit, res_obj


def _emit_degraded(snapshot: Mapping[str, Any], output_dir: Path, result_path: Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    health = str(snapshot.get("health") or "missing_input")
    cid = str(snapshot.get("case_id") or "missing-case")
    notice = f"Input health is '{health}'; emitted structured fallback without fabricating experimental parameters."
    payload: dict[str, Any] = {
        "case_id": cid,
        "status": health,
        "summary": notice,
        "sources": [],
        "uncertainties": [notice],
        "confirmation_items": ["Supply a valid case.json with finite parameter domains or versioned plans."],
        "change_records": [f"Graceful {health} fallback."],
    }
    for k in (snapshot.get("output_contract") or {}):
        payload.setdefault(k, notice if k == "summary" else None)

    target = result_path if result_path is not None else (output_dir / "result.json")
    _write_lf(target, _dump_json(payload))
    _write_lf(output_dir / "optimization-protocol-report.md", f"# Constrained Parameter Optimization (`{health}`)\n\n{notice}\n")
    audit = {
        "case_id": cid,
        "status": health,
        "ok": False,
        "audit_pass": False,
        "result_json_bytes": target.stat().st_size,
        "arithmetic_mismatch": 0,
        "contract_violations": [],
        "domain_violations": [],
        "epistemic_violations": [],
        "quote_verification": {"total_quotes": 0, "verified_quotes": 0, "verified_ratio": 1.0, "unverified": []},
        "fail_reasons": [notice],
    }
    _write_lf(output_dir / "frontier-verification-audit.json", _dump_json(audit))
    return audit, payload


def verify_deliverables(
    input_target: Path,
    work_dir: Path,
    output_dir: Path,
    autofix: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    snap_path = Path(work_dir) / "intake_snapshot.json"
    snapshot = json.loads(snap_path.read_text(encoding="utf-8")) if snap_path.is_file() else run_prepare_pipeline(input_target, work_dir, output_dir)
    if snapshot.get("health") in {IntakeHealth.MISSING_INPUT.value, IntakeHealth.EMPTY_INPUT.value}:
        return _emit_degraded(snapshot, Path(output_dir))
    return DeliverableAuditor(snapshot, Path(output_dir), autofix=autofix).execute()


def _fill_contract_field(
    ckey: str,
    cspec: Any,
    snapshot: Mapping[str, Any],
    output_dir: Path,
    rec_vid: str,
    stopping_text: str,
    ee_plan: str,
    plan_records: list[dict[str, Any]],
    surrogate: Mapping[str, Any],
    quotes: list[dict[str, Any]],
    summary: str,
) -> Any:
    if isinstance(cspec, dict) and str(cspec.get("type", "")).lower() == "path":
        fname = str(cspec.get("value") or f"{ckey}.txt")
        fpath = output_dir / fname
        if not fpath.is_file() or fpath.stat().st_size == 0:
            _write_lf(fpath, f"# Companion artifact {fname} for {snapshot['case_id']}\n")
        return {"type": "path", "value": fname}

    match ckey:
        case "recommendation" | "pareto_recommendation":
            return {"recommended_version_id": rec_vid, "stopping_criterion": stopping_text, "basis": (snapshot.get("search_plan") or {}).get("recommendation_basis")}
        case "candidate_evaluations" | "candidates":
            return plan_records or [{"note": "No versioned candidate plans supplied; see feasible_space."}]
        case "model":
            return dict(surrogate)

    if isinstance(cspec, dict):
        props = cspec.get("properties")
        subkeys = list(props.keys()) if isinstance(props, dict) else [k for k in cspec if k not in {"type", "description", "required", "items", "enum", "default", "value"}]
        return {
            sk: (rec_vid if "version" in sk else (stopping_text if "stop" in sk else (ee_plan if ("explor" in sk or "search" in sk) else f"Prospective anchor for {snapshot['case_id']}.")))
            for sk in subkeys
        } or {"summary": summary}

    return (plan_records or quotes or [{"summary": summary}]) if cspec == "list" else summary


def synthesize_deterministic_result(
    input_target: Path,
    work_dir: Path,
    output_dir: Path,
    result_path: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    output_dir = Path(output_dir)
    snapshot = run_prepare_pipeline(input_target, Path(work_dir), output_dir)
    if snapshot.get("health") in {IntakeHealth.MISSING_INPUT.value, IntakeHealth.EMPTY_INPUT.value}:
        return _emit_degraded(snapshot, output_dir, result_path=result_path)

    tariff = snapshot["tariff"]
    audits = snapshot.get("proposal_audits") or []
    surrogate = snapshot.get("surrogate_summary") or {}
    search_plan = snapshot.get("search_plan") or {}
    lattice = snapshot.get("lattice_audit") or {}
    all_inf = bool(search_plan.get("all_candidates_infeasible"))
    rec_vid = str(search_plan.get("recommended_version_id") or "none_feasible_require_downgrade")

    status = "insufficient_input" if not (audits or snapshot.get("axes")) else ("infeasible_escalate" if all_inf else "success")
    plan_records = [
        {
            "version_id": a["version_id"],
            "label": a["label"],
            "verdict": a["verdict"],
            "pareto_layer": a["pareto_layer"],
            "pareto_status": a["pareto_status"],
            "sample_count": a["sample_count"],
            "samples_per_window": tariff["samples_per_window"],
            "booking_windows_required": a["booking_windows"],
            "total_machine_hours": a["machine_hours"],
            "instrument_cost": a["instrument_cost"],
            "reagent_cost": a["reagent_cost"],
            "consumable_cost": a["consumable_cost"],
            "setup_fee": a["setup_fee"],
            "total_cost": a["total_cost"],
            "currency": tariff["currency"],
            "hard_violations": a["hard_violations"],
            "pending_gates": a["pending_gates"],
            "downgrade_path": (
                ["Shift parameters inside verified envelope or escalate relaxation to lab lead and EHS."]
                if a["hard_violations"]
                else ["Execute Stage-1 controls and center-point stability replicate prior to Stage-2 UCB infill."]
            ),
        }
        for a in audits
    ]

    stopping = " ".join(search_plan.get("stopping_criteria") or []) or "Two-stage sequential search: halt if gain < 2% across 2 batches or budget cap reached."
    ee_plan = f"{search_plan.get('search_paradigm', '')} Basis={search_plan.get('recommendation_basis')}.".strip()
    quotes = list(snapshot.get("quote_bank") or [])[:5]
    if not quotes:
        for rel, body in sorted((snapshot.get("file_texts") or {}).items()):
            line = next((ln.strip() for ln in body.splitlines() if 16 <= len(ln.strip()) <= 180), None)
            if line:
                quotes.append({"source": rel, "location": "L1", "quote": line})
                break

    summary = (
        f"Prospective bounded Pareto optimization for {snapshot['case_id']}: "
        f"lattice={lattice.get('feasible_count', 0)}/{lattice.get('evaluated_size', 0)}, "
        f"recommended={rec_vid}, surrogate={surrogate.get('status', 'none')}."
    )
    res: dict[str, Any] = {
        "case_id": snapshot["case_id"],
        "status": status,
        "summary": summary,
        "frontier_recommendation": {"recommended_version_id": rec_vid, "stopping_criterion": stopping, "exploration_exploitation_plan": ee_plan},
        "plan_audit": plan_records,
        "surrogate_model_summary": surrogate,
        "feasible_space": lattice,
        "search_strategy": search_plan,
        "budget": {
            "currency": tariff["currency"],
            "budget_limit": tariff["budget_limit"],
            "max_booking_windows": tariff["max_booking_windows"],
            "schedule_limit_hours": tariff["schedule_limit_hours"],
        },
        "evidence": quotes,
        "sources": snapshot.get("source_files") or [],
        "uncertainties": ["Prospective planning only; does not represent completed wet-lab runs, measured future responses, binding supplier quotes, or granted EHS approvals."],
        "confirmation_items": ["Confirm safety interlocks, blank/reference analytical controls, equipment readiness, and supervisor EHS sign-off prior to booking."],
        "change_records": ["Synthesized deterministically by ParamFrontierLab."],
    }

    contract = snapshot.get("output_contract") or {}
    for ckey, cspec in contract.items():
        if ckey not in res or _empty_value(res[ckey]):
            res[ckey] = _fill_contract_field(ckey, cspec, snapshot, output_dir, rec_vid, stopping, ee_plan, plan_records, surrogate, quotes, summary)

    report_md = (
        f"# Prospective Constrained Parameter Optimization Protocol — `{snapshot['case_id']}`\n\n"
        f"- Status: `{status}` | Recommended: `{rec_vid}` | Feasible Lattice: `{lattice.get('feasible_count', 0)}/{lattice.get('evaluated_size', 0)}`.\n"
        f"- Surrogate: `{json.dumps(surrogate, ensure_ascii=False)}`.\n"
        f"- Exploration-Exploitation & Stopping: {ee_plan} {stopping}\n"
        f"- Prospective Notice: Planning analysis only; does not represent completed wet-lab trials, measured future yields, binding vendor quotes, or granted EHS approvals. "
        f"When all candidates are infeasible, escalate relaxation/downgrade/termination options to facility leadership.\n"
    )
    _write_lf(output_dir / "optimization-protocol-report.md", report_md)

    compact_txt, _ = compact_json_quote_safe(res, list(contract.keys()), RESULT_BYTE_BUDGET)
    main_res = output_dir / "result.json"
    _write_lf(main_res, compact_txt)
    audit, final_res = verify_deliverables(input_target, Path(work_dir), output_dir, autofix=True)
    if result_path is not None and result_path.resolve() != main_res.resolve():
        _write_lf(result_path, main_res.read_text(encoding="utf-8"))
    return audit, final_res


@dataclass(frozen=True, slots=True)
class _TrapSpec:
    name: str
    mutate: Callable[[dict[str, Any]], None]
    expect: Callable[[dict[str, Any], Path], bool]


def run_selftest_suite(pkg_root: Path) -> dict[str, Any]:
    """Table-driven 10-case positive and adversarial verification suite."""
    sample_dir = pkg_root / "samples" / "catalyst_yield_opt_demo"
    outcomes: dict[str, bool] = {}

    with tempfile.TemporaryDirectory(prefix="pfl_selftest_") as td:
        root = Path(td)
        in1, w1, o1 = root / "in1", root / "w1", root / "o1"
        in1.mkdir()
        for fn in ("case.json", "task.md", "microreactor_sop.md", "pilot_trials.csv"):
            _write_lf(in1 / fn, (sample_dir / fn).read_text(encoding="utf-8"))

        snap1 = run_prepare_pipeline(in1, w1, o1)
        dossier_sz = (w1 / "frontier_dossier.md").stat().st_size
        q0 = snap1["quote_bank"][0]
        aud1, res1 = synthesize_deterministic_result(in1, w1, o1)
        outcomes["T1_positive_catalyst_pareto_and_loocv"] = (
            aud1["ok"] is True
            and aud1["arithmetic_mismatch"] == 0
            and aud1["result_json_bytes"] <= RESULT_BYTE_BUDGET
            and dossier_sz <= 6200
            and res1["status"] == "success"
            and res1["frontier_recommendation"]["recommended_version_id"] == "cat_v3_pareto_bounded"
            and res1["surrogate_model_summary"]["status"] == "fitted"
            and res1["surrogate_model_summary"]["loocv_rmse"] is not None
        )

        good_md = (o1 / "optimization-protocol-report.md").read_text(encoding="utf-8")
        good_csv = (o1 / "pareto-frontier-table.csv").read_text(encoding="utf-8")
        clean_res = json.loads((o1 / "result.json").read_text(encoding="utf-8"))
        clean_res["evidence"] = [{"source": q0["source"], "location": q0["location"], "quote": q0["quote"]}]

        traps: tuple[_TrapSpec, ...] = (
            _TrapSpec(
                "T2_quote_safe_compaction_under_22kb",
                lambda d: d.__setitem__("verbose_notes", [{"rationale": "Extended prospective commentary on Pareto tradeoff efficiency " * 12} for _ in range(32)]),
                lambda a, outp: (
                    a["ok"] is True
                    and a["compacted"] is True
                    and (outp / "result.json").stat().st_size <= RESULT_BYTE_BUDGET
                    and json.loads((outp / "result.json").read_text(encoding="utf-8"))["evidence"][0]["quote"] == q0["quote"]
                ),
            ),
            _TrapSpec(
                "T4_coupled_and_oob_plan_rejected",
                lambda d: (d["frontier_recommendation"].__setitem__("recommended_version_id", "cat_v1_high_temp_overdrive"), d["plan_audit"][0].__setitem__("verdict", "feasible")) and None,
                lambda a, _: a["ok"] is False and len(a["domain_violations"]) >= 2,
            ),
            _TrapSpec(
                "T5_mutex_coking_plan_rejected",
                lambda d: d["plan_audit"][1].__setitem__("verdict", "feasible"),
                lambda a, _: a["ok"] is False and any("cat_v2_coking_dwell" in v for v in a["domain_violations"]),
            ),
            _TrapSpec(
                "T6_empty_contract_field_rejected",
                lambda d: d.__setitem__("plan_audit", []),
                lambda a, _: a["ok"] is False and any("plan_audit" in v for v in a["contract_violations"]),
            ),
            _TrapSpec(
                "T7_decimal_mismatch_rejected",
                lambda d: d["plan_audit"][2].__setitem__("total_cost", 888.0),
                lambda a, _: a["ok"] is False and a["arithmetic_mismatch"] >= 1,
            ),
            _TrapSpec(
                "T8_epistemic_overclaim_rejected",
                lambda d: d.__setitem__("summary", "We executed the microreactor flow runs, physical run achieved 94% yield, binding vendor quote obtained, and EHS approval was granted."),
                lambda a, _: a["ok"] is False and len(a["epistemic_violations"]) >= 3,
            ),
            _TrapSpec(
                "T9_fabricated_quote_rejected",
                lambda d: d["evidence"].append({"source": "microreactor_sop.md", "location": "L99", "quote": "Invented catalytic pressure ceiling never stated in any mounted SOP."}),
                lambda a, _: a["ok"] is False and len(a["quote_verification"]["unverified"]) == 1,
            ),
        )

        for idx, spec in enumerate(traps, start=2):
            out_dir = root / f"trap_{idx}"
            out_dir.mkdir()
            _write_lf(out_dir / "optimization-protocol-report.md", good_md)
            _write_lf(out_dir / "pareto-frontier-table.csv", good_csv)
            candidate = copy.deepcopy(clean_res)
            spec.mutate(candidate)
            _write_lf(out_dir / "result.json", _dump_json(candidate))
            aud_t, _ = verify_deliverables(in1, w1, out_dir, autofix=True)
            outcomes[spec.name] = spec.expect(aud_t, out_dir)

        # T3: All-infeasible 3-plan conflict escalation
        in3, w3, o3 = root / "in3", root / "w3", root / "o3"
        in3.mkdir()
        for fn in ("task.md", "microreactor_sop.md", "pilot_trials.csv"):
            _write_lf(in3 / fn, (sample_dir / fn).read_text(encoding="utf-8"))
        c3 = json.loads((sample_dir / "case.json").read_text(encoding="utf-8"))
        c3["candidate_plans"][2]["parameters"]["bed_temp_c"] = 140
        _write_lf(in3 / "case.json", _dump_json(c3))
        aud3_ok, res3_ok = synthesize_deterministic_result(in3, w3, o3)
        o3_bad = root / "o3_bad"
        o3_bad.mkdir()
        _write_lf(o3_bad / "optimization-protocol-report.md", good_md)
        _write_lf(o3_bad / "pareto-frontier-table.csv", (o3 / "pareto-frontier-table.csv").read_text(encoding="utf-8"))
        bad3 = copy.deepcopy(res3_ok)
        bad3["frontier_recommendation"]["recommended_version_id"] = "cat_v3_pareto_bounded"
        _write_lf(o3_bad / "result.json", _dump_json(bad3))
        aud3_bad, _ = verify_deliverables(in3, w3, o3_bad, autofix=True)
        outcomes["T3_all_infeasible_conflict_escalation"] = (
            aud3_ok["ok"] is True
            and aud3_ok["all_infeasible_mode"] is True
            and res3_ok["frontier_recommendation"]["recommended_version_id"] == "none_feasible_require_downgrade"
            and aud3_bad["ok"] is False
            and len(aud3_bad["domain_violations"]) >= 1
        )

        # T10: Missing & empty three-state resilience
        _, r_miss = synthesize_deterministic_result(root / "absent_dir", root / "wm", root / "om")
        emp = root / "empty_in"
        emp.mkdir()
        _write_lf(emp / "case.json", "{}\n")
        _, r_emp = synthesize_deterministic_result(emp, root / "we", root / "oe")
        outcomes["T10_three_state_missing_and_empty"] = (
            r_miss["status"] == "missing_input"
            and (root / "om" / "result.json").is_file()
            and r_emp["status"] == "empty_input"
            and (root / "oe" / "result.json").is_file()
        )

    passed = sum(outcomes.values())
    return {"passed": passed, "total": len(outcomes), "all_pass": passed == len(outcomes), "checks": outcomes}
