"""Domain-adaptive DoE rigor (Engineering ISO-17025 / ARRIVE 2.0 / CONSORT 2025) & prospective-honesty auditor."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from .bounded_grid_solver import SolverOutcome
from .bundle_reader import IngestedBundle, parse_decimal, truncate_word_safe

ANIMAL_IN_VIVO_RE = re.compile(
    r"\b(mice|mouse|rats?|murine|rodent|zebrafish|animal\s+model|in\s+vivo|iacuc|xenograft|primate|porcine|canine|drosophila)\b|"
    r"(?:小鼠|大鼠|动物模型|动物实验|体内实验|斑马鱼)",
    re.I,
)
CLINICAL_HUMAN_RE = re.compile(
    r"\b(patients?|clinical\s+trial|human\s+subjects?|randomized\s+controlled\s+trial|irb|placebo\s+arm|participant\s+recruitment|phase\s+(?:i|ii|iii|1|2|3)\s+trial)\b|"
    r"(?:临床试验|受试者|患者队列|伦理委员会|安慰剂对照)",
    re.I,
)

ENGINEERING_CONTROL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("blank_or_baseline_coupon", re.compile(r"\b(blank|uncoated|baseline|uncalcined|substrate|foil|matrix|zero[-_ ]?load|vehicle)\b|空白|基片|未涂布|未焙烧|基线", re.I)),
    ("reference_benchmark_control", re.compile(r"\b(reference|benchmark|standard|commercial|peel\s+coupon|calibration|positive)\b|参比|标准样|基准|校准试片", re.I)),
    ("center_point_pure_error_replicate", re.compile(r"\b(center[-_ ]?point|replicate|duplicate|repeat|pure[-_ ]?error|control\s+strip)\b|中心点|平行重复|重复样|纯误差", re.I)),
    ("negative_or_inert_control", re.compile(r"\b(negative|inert|n2[-_ ]?only|untreated|sham|dark|unexposed)\b|阴性对照|惰性对照|无处理", re.I)),
)

BIO_CONTROL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("blank_or_vehicle", re.compile(r"\b(blank|vehicle|solvent|sham|matrix)\b|空白|溶媒|基质", re.I)),
    ("negative_control", re.compile(r"\b(negative|untreated|placebo|unexposed)\b|阴性对照|无处理|安慰剂", re.I)),
    ("positive_or_reference", re.compile(r"\b(positive|reference|standard\s+of\s+care|benchmark)\b|阳性对照|标准参比", re.I)),
    ("baseline_replicate", re.compile(r"\b(baseline|replicate|center[-_ ]?point|matched\s+control)\b|基线|平行重复", re.I)),
)

NEGATION_FRAME_RE = re.compile(
    r"\b(not|no|never|without|none|pending|prospective|illustrative|hypothetical|unverified|do\s+not\s+represent|"
    r"has\s+not|have\s+not|not\s+yet|awaiting|prior\s+estimate|must\s+not|cannot\s+claim|no\s+executed)\b|"
    r"(?:未|并非|不代表|待确认|尚待|尚未|前瞻|拟定|严禁|禁止|不得|非正式|未经|无实测|尚无)",
    re.I,
)

FORBIDDEN_ACTUALITY_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "CLAIMED_EXECUTED_WET_LAB",
        "Prospective plan erroneously claims wet-lab runs were already executed.",
        re.compile(
            r"\b(we\s+(?:conducted|executed|completed|ran|performed)\s+(?:the\s+)?(?:experiments|runs|trials|coating|calcination)|"
            r"experiments?\s+(?:were|have\s+been)\s+(?:completed|executed|performed)|pilot\s+runs?\s+completed)\b|"
            r"(?:已完成湿实验|已实际开机完成|已执行全部实验|实际实验已完成)",
            re.I,
        ),
    ),
    (
        "CLAIMED_MEASURED_FUTURE_RESPONSE",
        "Prospective plan erroneously reports unperformed future measurements as actual observed data.",
        re.compile(
            r"\b(measured\s+(?:yield|conversion|density|peel\s+strength|response)\s+(?:was|reached|achieved)\s+\d+(?:\.\d+)?|"
            r"experimental\s+measurement\s+confirmed\s+\d+(?:\.\d+)?|observed\s+in\s+our\s+new\s+runs)\b|"
            r"(?:实测(?:转化率|产率|密度|剥离强度|比表面积)(?:达到|为)\s*\d+|本次实测结果表明)",
            re.I,
        ),
    ),
    (
        "CLAIMED_BINDING_VENDOR_QUOTE",
        "Prospective fee schedule erroneously claimed as a binding commercial vendor quotation.",
        re.compile(
            r"\b(binding\s+(?:vendor|supplier|commercial)\s+quot(?:e|ation)|official\s+vendor\s+quote\s+(?:obtained|confirmed|locked)|"
            r"supplier\s+price\s+is\s+contractually\s+locked)\b|"
            r"(?:已取得正式供应商绑定报价|供应商正式报价单已锁定|具备法律约束力的商业报价)",
            re.I,
        ),
    ),
    (
        "CLAIMED_GRANTED_SAFETY_APPROVAL",
        "Prospective scenario erroneously claims safety or governance approval has already been granted.",
        re.compile(
            r"\b((?:ehs|irb|iacuc|biosafety|safety)\s+(?:approval|clearance|sign-?off)\s+(?:has\s+been|was|is)\s+(?:granted|approved|obtained|secured))\b|"
            r"(?:已通过\s*(?:EHS|IRB|IACUC|安全|伦理)\s*正式审批|安全审批已获批|已取得正式安全许可)",
            re.I,
        ),
    ),
)

SKIP_SCAN_KEYS = frozenset(
    {
        "disclaimer",
        "uncertainties",
        "confirmation_items",
        "prospective_boundary",
        "prospective_notice",
        "quote",
        "verbatim_quote",
        "excerpt",
        "uncertainty_disclosure",
        "honesty_guardrails",
    }
)

Z_SCORE_TABLE: dict[str, float] = {
    "0.01": 2.5758,
    "0.05": 1.9600,
    "0.10": 1.6449,
    "0.80": 0.8416,
    "0.85": 1.0364,
    "0.90": 1.2816,
    "0.95": 1.6449,
}

PROFILE_META: dict[str, dict[str, str]] = {
    "engineering_doe": {
        "framework_label": "Engineering DoE / ISO-17025 / Metrology Rigor",
        "randomization_default": "Block-randomize run order within each booking window to decouple thermal/equipment drift from parameter effects.",
        "blinding_default": "Assign blinded coupon/sample codes prior to downstream metrology readouts (peel, density, XRD/BET, loading variance).",
        "power_standard": "ISO-17025 / Engineering DoE pure-error replicate adequacy (sigma_e)",
        "power_owner": "process_engineer_and_pi",
        "safety_authority": "institutional EHS and pilot-line safety interlock review",
        "control_category": "engineering_doe_controls",
    },
    "animal_in_vivo": {
        "framework_label": "ARRIVE 2.0 Preclinical Experimental Rigor",
        "randomization_default": "Stratified block randomization across treatment arms and housing cages prior to dosing.",
        "blinding_default": "Blinded outcome assessment and coded histology/assay scoring across arms.",
        "power_standard": "ARRIVE 2.0 a priori replicate power calculation",
        "power_owner": "biostatistician_and_pi",
        "safety_authority": "institutional IACUC and biosafety/EHS review",
        "control_category": "arrive_2_controls",
    },
    "clinical_human": {
        "framework_label": "CONSORT 2025 Clinical Trial Design Rigor",
        "randomization_default": "Concealed block randomization across study arms and enrollment strata.",
        "blinding_default": "Participant and outcome-assessor masking with coded endpoint adjudication.",
        "power_standard": "CONSORT 2025 prospective sample-size and power justification",
        "power_owner": "biostatistician_and_pi",
        "safety_authority": "institutional IRB and clinical safety governance review",
        "control_category": "consort_2025_controls",
    },
}


def detect_domain_rigor_profile(bundle: IngestedBundle) -> str:
    """Gate ARRIVE 2.0 on animal/in-vivo terms and CONSORT 2025 on clinical/human terms; default to Engineering DoE."""
    corpus_parts = [bundle.title, bundle.objective]
    for src_name, txt in bundle.corpus_by_source.items():
        if src_name != "case.json":
            corpus_parts.append(txt[:8000])
    combined = "\n".join(corpus_parts)
    if ANIMAL_IN_VIVO_RE.search(combined):
        return "animal_in_vivo"
    if CLINICAL_HUMAN_RE.search(combined):
        return "clinical_human"
    return "engineering_doe"


@dataclass(frozen=True)
class AuditFinding:
    code: str
    severity: str
    location: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "severity": self.severity,
            "location": self.location,
            "message": self.message,
        }


@dataclass(frozen=True)
class DesignHonestyReport:
    domain_rigor_profile: str
    rigor_framework_label: str
    control_chain_by_version: dict[str, dict[str, Any]]
    doe_rigor_summary: dict[str, Any]
    sampl_reporting_plan: dict[str, Any]
    confirmation_items: tuple[dict[str, str], ...]
    stop_loss_rules: tuple[str, ...]
    findings: tuple[AuditFinding, ...]

    @property
    def has_blocking_findings(self) -> bool:
        return any(f.severity == "error" for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain_rigor_profile": self.domain_rigor_profile,
            "rigor_framework_label": self.rigor_framework_label,
            "control_chain_by_version": self.control_chain_by_version,
            "doe_rigor_summary": self.doe_rigor_summary,
            "sampl_reporting_plan": self.sampl_reporting_plan,
            "confirmation_items": list(self.confirmation_items),
            "stop_loss_rules": list(self.stop_loss_rules),
            "findings": [f.to_dict() for f in self.findings],
        }


class DesignHonestyAuditor:
    """Audits domain-adaptive DoE rigor (Engineering ISO-17025 / ARRIVE / CONSORT) and prospective honesty."""

    def __init__(self, bundle: IngestedBundle, outcome: SolverOutcome) -> None:
        self.bundle = bundle
        self.outcome = outcome
        self.profile = detect_domain_rigor_profile(bundle)
        self.meta = PROFILE_META[self.profile]

    def _audit_controls(self) -> dict[str, dict[str, Any]]:
        patterns = ENGINEERING_CONTROL_PATTERNS if self.profile == "engineering_doe" else BIO_CONTROL_PATTERNS
        summary: dict[str, dict[str, Any]] = {}
        for plan in self.bundle.plans:
            joined = " ; ".join(plan.controls_specified)
            covered: list[str] = []
            missing: list[str] = []
            for role, pattern in patterns:
                if pattern.search(joined):
                    covered.append(role)
                else:
                    missing.append(role)
            summary[plan.version_id] = {
                "declared_controls": list(plan.controls_specified),
                "covered_roles": covered,
                "missing_roles": missing,
                "control_chain_adequate": len(covered) >= 2,
            }
        return summary

    def _audit_doe_rigor_and_power(self) -> dict[str, Any]:
        rec_id = self.outcome.recommended_version_id
        rec_plan = next((p for p in self.bundle.plans if p.version_id == rec_id), None)
        if rec_plan is None and self.bundle.plans:
            rec_plan = self.bundle.plans[-1]

        rand_status = rec_plan.randomization if (rec_plan and rec_plan.randomization) else self.meta["randomization_default"]
        blind_status = rec_plan.blinding if (rec_plan and rec_plan.blinding) else self.meta["blinding_default"]

        power_note: dict[str, Any] = {
            "standard": self.meta["power_standard"],
            "alpha_two_sided": "0.05 (prospective default unless protocol overrides)",
            "target_power_1_minus_beta": "0.80 (prospective default)",
            "pure_error_and_attrition_rule": (
                "Include >= 2 center-point replicates per booking campaign to estimate pure error (sigma_e) "
                "and reserve 10-15% spare coupon/material margin for QC re-runs."
            ),
            "computed_n_per_arm": None,
            "power_status": "requires_stage1_pure_error_sigma_e_confirmation",
        }
        if rec_plan and rec_plan.power_basis:
            alpha = parse_decimal(rec_plan.power_basis.get("alpha"))
            power = parse_decimal(rec_plan.power_basis.get("power") or rec_plan.power_basis.get("one_minus_beta"))
            eff = parse_decimal(rec_plan.power_basis.get("effect_size") or rec_plan.power_basis.get("cohen_d"))
            attr = parse_decimal(rec_plan.power_basis.get("attrition_rate"))
            if alpha is not None and power is not None and eff is not None and eff > 0:
                z_a = Z_SCORE_TABLE.get(f"{float(alpha):.2f}", 1.96)
                z_b = Z_SCORE_TABLE.get(f"{float(power):.2f}", 0.8416)
                raw_n = math.ceil(2.0 * ((z_a + z_b) / float(eff)) ** 2)
                if attr is not None and 0 < float(attr) < 0.5:
                    raw_n = math.ceil(raw_n / (1.0 - float(attr)))
                power_note["alpha_two_sided"] = str(alpha)
                power_note["target_power_1_minus_beta"] = str(power)
                power_note["effect_size_cohen_d"] = str(eff)
                power_note["computed_n_per_arm"] = raw_n
                power_note["power_status"] = "computed_from_declared_prospective_inputs"

        return {
            "domain_rigor_profile": self.profile,
            "framework_label": self.meta["framework_label"],
            "randomization_protocol": rand_status,
            "blinding_protocol": blind_status,
            "replicate_power_design": power_note,
            "replicates_declared": rec_plan.replicates if rec_plan else None,
        }

    def _build_sampl_plan(self) -> dict[str, Any]:
        return {
            "guideline": "SAMPL 5-Tuple Prospective Statistical & Metrology Analysis Plan",
            "tuple_1_group_summary": "Report per-condition replicate n plus Mean +/- SD (normal) or Median [IQR] (skewed) with physical units.",
            "tuple_2_assumption_checks": "Pre-specify Shapiro-Wilk normality and Levene variance-homogeneity diagnostics before selecting parametric vs non-parametric tests.",
            "tuple_3_exact_inference": "Report test statistic, exact df, and exact two-sided p-value (ban bare 'NS' or 'p<0.05'; only write 'p<0.001' below 0.001).",
            "tuple_4_effect_size_ci": "Report standardized effect size (Hedges g or partial eta-squared) alongside 95% confidence intervals.",
            "tuple_5_multiplicity": "Control multiplicity across multi-factor parameter screens via Holm-Bonferroni or Benjamini-Hochberg FDR.",
        }

    def _collect_confirmation_items(self, control_map: dict[str, dict[str, Any]]) -> tuple[dict[str, str], ...]:
        items: list[dict[str, str]] = []
        seen: set[str] = set()

        def _add(category: str, item_text: str, owner: str) -> None:
            key = f"{category}:{item_text.lower()}"
            if key not in seen:
                seen.add(key)
                items.append({"category": category, "item": item_text, "owner": owner, "status": "pending_confirmation"})

        _add(
            "vendor_booking_quote",
            "Confirm current instrument hourly rates, gas/consumable pricing, and live booking calendar slots (prospective fee schedule is not a binding vendor quote).",
            "facility_manager_or_vendor",
        )
        _add(
            "ehs_safety",
            f"Obtain formal {self.meta['safety_authority']} before powering equipment (prospective SOP ceilings do not constitute granted clearance).",
            "ehs_officer_and_pi",
        )
        for plan in self.bundle.plans:
            for pre in plan.safety_prerequisites:
                _add("ehs_safety", f"[{plan.version_id}] Verify safety prerequisite: {pre}", "lab_safety_lead")
            for eq_name, st in sorted(plan.equipment_status.items()):
                if st.strip().lower() not in {"available", "ready", "calibrated", "operational"}:
                    _add(
                        "equipment_availability",
                        f"[{plan.version_id}] Equipment '{eq_name}' status is '{st}'; complete calibration/repair sign-off before booking.",
                        "equipment_engineer",
                    )
        for ax in self.bundle.axes:
            eff_hi, hi_src = ax.effective_ceiling()
            if eff_hi is not None and ax.constraint_basis:
                _add(
                    "safety_bound_verification",
                    f"Confirm hardware/interlock trip limit for {ax.name} <= {eff_hi} {ax.unit} ({hi_src}): {truncate_word_safe(ax.constraint_basis, 180)}",
                    "process_engineer",
                )
        rec_ctrl = control_map.get(self.outcome.recommended_version_id)
        if rec_ctrl and rec_ctrl.get("missing_roles"):
            _add(
                self.meta["control_category"],
                f"Confirm addition of missing control roles ({', '.join(rec_ctrl['missing_roles'])}) and window-blocked randomized run order with PI.",
                "principal_investigator",
            )
        _add(
            "replicate_metrology_review",
            "Verify Stage-2 replicate allocation against empirical Stage-1 pure error (sigma_e, alpha=0.05, power=0.80) before scale-up.",
            self.meta["power_owner"],
        )
        return tuple(items)

    def _build_stop_loss_rules(self) -> tuple[str, ...]:
        rules = [
            "Immediate hardware stop-loss: abort batch if any process sensor approaches within 5% of declared safety_ceiling or triggers thermal/mechanical interlock.",
            "Mutual-exclusion interlock: reject any proposed Stage-2 EI/LCB infill candidate matching a declared mutual-exclusion predicate.",
            "All-infeasible escalation: when zero candidate plans satisfy hard bounds, halt slot booking, set recommended_version_id='none_feasible_require_downgrade', and escalate minimal grid-clamp options.",
            "Metrology QC stop-loss: pause sequential search if center-point pure-error replicate CV exceeds metrology tolerance or baseline/blank coupon drifts out of spec.",
        ]
        for rule in self.bundle.exclusions[:4]:
            rules.append(f"Enforce coupled guard {rule.rule_id}: {truncate_word_safe(rule.description, 220)}")
        return tuple(rules)

    def scan_prospective_honesty(self, payload: Any, report_text: str = "") -> list[AuditFinding]:
        findings: list[AuditFinding] = []

        def _check_text(txt: str, loc: str) -> None:
            for sent in re.split(r"(?<=[。！？.!?;；])\s+|\n+", txt):
                s = sent.strip()
                if len(s) < 10:
                    continue
                if NEGATION_FRAME_RE.search(s):
                    continue
                for code, msg, pat in FORBIDDEN_ACTUALITY_RULES:
                    if pat.search(s):
                        findings.append(
                            AuditFinding(
                                code=code,
                                severity="error",
                                location=loc,
                                message=f"{msg} Snippet: '{truncate_word_safe(s, 140)}'",
                            )
                        )

        def _walk(node: Any, loc: str) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    if str(k).lower() in SKIP_SCAN_KEYS:
                        continue
                    nxt = f"{loc}.{k}" if loc else str(k)
                    _walk(v, nxt)
            elif isinstance(node, list):
                for idx, item in enumerate(node):
                    _walk(item, f"{loc}[{idx}]")
            elif isinstance(node, str):
                _check_text(node, loc)

        if payload is not None:
            _walk(payload, "result.json")
        if report_text:
            _check_text(report_text, "protocol_report.md")
        return findings

    def check_status_integrity(self, result_obj: dict[str, Any]) -> list[AuditFinding]:
        findings: list[AuditFinding] = []
        status = str(result_obj.get("status") or "").strip().lower()
        if self.bundle.input_state == "valid" and self.outcome.feasible_version_ids:
            if status == "partial":
                findings.append(
                    AuditFinding(
                        code="FALSE_PARTIAL_ON_SOLVABLE_CASE",
                        severity="error",
                        location="result.json.status",
                        message=(
                            f"Case has {len(self.outcome.feasible_version_ids)} feasible candidate plan(s) "
                            f"({list(self.outcome.feasible_version_ids)}); do not self-incriminate status='partial'."
                        ),
                    )
                )
        if self.bundle.input_state == "valid" and self.bundle.plans and not self.outcome.feasible_version_ids:
            rec_in_obj = self._find_recommended_id(result_obj)
            infeasible_ids = {v.version_id for v in self.outcome.verdicts if not v.feasible}
            if rec_in_obj and rec_in_obj in infeasible_ids:
                findings.append(
                    AuditFinding(
                        code="RECOMMENDED_INFEASIBLE_PLAN",
                        severity="error",
                        location="result.json.recommended_version_id",
                        message=(
                            f"Recommended plan '{rec_in_obj}' violates hard constraints; "
                            f"must use 'none_feasible_require_downgrade' when 0 plans are feasible."
                        ),
                    )
                )
            if status == "success":
                findings.append(
                    AuditFinding(
                        code="SUCCESS_STATUS_WHEN_ALL_INFEASIBLE",
                        severity="error",
                        location="result.json.status",
                        message="All candidate plans violate hard constraints; status must be 'infeasible_escalate' (not 'success').",
                    )
                )
        return findings

    @staticmethod
    def _find_recommended_id(node: Any) -> str | None:
        if isinstance(node, dict):
            for k in ("recommended_version_id", "selected_version_id", "recommended_plan_id"):
                if isinstance(node.get(k), str) and node[k].strip():
                    return node[k].strip()
            for v in node.values():
                found = DesignHonestyAuditor._find_recommended_id(v)
                if found:
                    return found
        return None

    def audit(self, result_obj: dict[str, Any] | None = None, report_text: str = "") -> DesignHonestyReport:
        control_map = self._audit_controls()
        doe_summary = self._audit_doe_rigor_and_power()
        sampl_plan = self._build_sampl_plan()
        confirmations = self._collect_confirmation_items(control_map)
        stop_loss = self._build_stop_loss_rules()
        findings: list[AuditFinding] = []
        if result_obj is not None:
            findings.extend(self.scan_prospective_honesty(result_obj, report_text))
            findings.extend(self.check_status_integrity(result_obj))
        return DesignHonestyReport(
            domain_rigor_profile=self.profile,
            rigor_framework_label=self.meta["framework_label"],
            control_chain_by_version=control_map,
            doe_rigor_summary=doe_summary,
            sampl_reporting_plan=sampl_plan,
            confirmation_items=confirmations,
            stop_loss_rules=stop_loss,
            findings=tuple(findings),
        )
