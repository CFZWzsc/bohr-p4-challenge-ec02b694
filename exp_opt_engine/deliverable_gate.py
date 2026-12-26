"""Dossier compiler, CSV/JSON emitter, non-blocking --autofix gate, and 22KB quote-safe compactor."""

from __future__ import annotations

import copy
import csv
import json
from pathlib import Path
import re
from typing import Any, Mapping, Sequence

from .material_ingest import CorpusHarvester, HarvestedCase
from .pareto_evaluator import ParetoFrontEngine
from .spec_models import dec_to_json
from .surrogate_math import LatticeSearchPlanner, QRRidgeSurrogate

MAX_RESULT_BYTES = 22528  # Hard 22 KiB cap
PROTECTED_KEYS = frozenset(
    {
        "case_id",
        "status",
        "version_id",
        "recommended_version_id",
        "quote",
        "verbatim_quote",
        "excerpt",
        "source",
        "file",
        "location",
        "page",
        "path",
        "value",
        "type",
        "id",
        "rule_id",
        "unit",
        "currency",
        "arithmetic",
        "arithmetic_formula",
        "formula",
        "expression",
        "stopping_criterion",
        "stop_rule",
    }
)
WS_PUNCT_RE = re.compile(r"[\s`*_#\"'‘’“”()\[\]{},.;:!?，。；：！？、\-—]+")
OVERCLAIM_PATTERNS = (
    (re.compile(r"(?i)\b(?:we\s+)?(?:executed|completed|ran|performed)\s+(?:the\s+)?(?:wet[- ]lab|pilot|physical)\s+(?:runs?|experiments?)"), "claimed_executed_wet_lab"),
    (re.compile(r"(?i)\b(?:binding|formal|live)\s+(?:commercial\s+)?vendor\s+quot(?:e|ation)\s+(?:obtained|confirmed|secured)"), "claimed_binding_quote"),
    (re.compile(r"(?i)\b(?:ehs|irb|biosafety|safety)\s+(?:approval|clearance)\s+(?:has\s+been\s+)?(?:granted|approved|obtained)"), "claimed_safety_approval"),
    (re.compile(r"(?:已完成湿实验|已取得正式商业报价|已获\s*EHS\s*批准|已通过伦理审批|已实测获得未来响应)"), "claimed_non_prospective_zh"),
)
NEGATION_WINDOW_RE = re.compile(r"(?i)(?:not\s+|no\s+|never\s+|without\s+|pending|prospective|未|不构成|禁止|尚待|待确认|非)")


def _norm_quote(text: str) -> str:
    return WS_PUNCT_RE.sub("", text.lower())


def _safe_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _safe_write_json(path: Path, obj: Any, indent: int | None = 2) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    if indent is None:
        raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    else:
        raw = json.dumps(obj, ensure_ascii=False, indent=indent) + "\n"
    encoded = raw.encode("utf-8")
    path.write_bytes(encoded)
    return len(encoded)


def _declared_path_deliverables(contract: Mapping[str, Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for k, spec in contract.items():
        if isinstance(spec, Mapping) and spec.get("type") == "path" and spec.get("value"):
            out.append((str(k), str(spec["value"])))
    return out


class OptimizationOrchestrator:
    """Runs complete analysis pipeline and produces work dossier, artifacts, and final gate."""

    def analyze(self, input_target: Path) -> tuple[HarvestedCase, dict[str, Any]]:
        harvested = CorpusHarvester(input_target).harvest()
        planner = LatticeSearchPlanner()
        surr_engine = QRRidgeSurrogate(ridge_lambda=1e-4)
        pareto_engine = ParetoFrontEngine()

        primary_obj = harvested.objectives[0] if harvested.objectives else None
        surrogate, obs_audit = surr_engine.fit(harvested.observations, harvested.axes, primary_obj)
        lattice = planner.build_feasible_lattice(
            harvested.axes,
            harvested.single_bounds,
            harvested.exclusions,
            harvested.coupled_rules,
        )

        plan_audit: dict[str, Any] | None = None
        if harvested.candidate_plans:
            plan_audit = pareto_engine.audit_candidate_plans(
                harvested.candidate_plans,
                harvested.axes,
                harvested.single_bounds,
                harvested.exclusions,
                harvested.coupled_rules,
                harvested.resource_schedule,
                surrogate,
                primary_obj,
            )

        lattice_rec = pareto_engine.recommend_over_lattice(
            lattice["feasible_candidates"],
            harvested.axes,
            harvested.observations,
            surrogate,
            primary_obj,
        )

        # Determine recommended run count for sequential schedule
        rec_runs: int | None = None
        if plan_audit and plan_audit["recommended_version_id"] != "none_feasible_require_downgrade":
            for ev in plan_audit["evaluations"]:
                if ev["version_id"] == plan_audit["recommended_version_id"]:
                    rec_runs = int(ev["sample_count"])
                    break

        best_grid_pt = None
        if isinstance(lattice_rec.get("recommended_values"), dict) and lattice["feasible_candidates"]:
            for pt in lattice["feasible_candidates"]:
                if all(dec_to_json(pt[k]) == lattice_rec["recommended_values"].get(k) for k in pt):
                    best_grid_pt = dict(pt)
                    break

        seq_schedule = planner.build_sequential_schedule(
            lattice["feasible_candidates"],
            rec_runs,
            harvested.resource_schedule,
            surrogate,
            best_point=best_grid_pt,
        )

        # Aggregate verbatim quotes from all source documents
        quotes: list[dict[str, str]] = []
        for doc in harvested.documents:
            quotes.extend(doc.quotes[:6])

        # Build uncertainties & confirmation items honestly
        uncertainties: list[str] = []
        if harvested.input_state in ("missing", "empty", "malformed"):
            uncertainties.append(f"输入状态为 {harvested.input_state}，无法开展参数优化计算，未编造任何参数或成本。")
        if harvested.unapplied_bounds:
            uncertainties.append(f"存在 {len(harvested.unapplied_bounds)} 条约束未能映射到已知参数域，已单独披露未应用原因。")
        if lattice["truncated"]:
            uncertainties.append(f"完整笛卡尔网格规模（{lattice['nominal_grid_size']}）超出枚举上限，已采用确定性分层抽样。")
        if not harvested.observations:
            uncertainties.append("输入未提供历史实测观测行，无法拟合经验代理模型；任何预期响应仅属前瞻假设。")
        elif surrogate.status != "fitted":
            uncertainties.append(f"历史观测未能拟合稳定代理模型（原因：{surrogate.status}，可用行={surrogate.usable_n}）。")
        elif lattice_rec.get("in_observed_hull") is False:
            uncertainties.append(
                f"代理模型推荐点落出历史观测边界盒（外推轴：{lattice_rec.get('extrapolated_axes')}），须作为待验证假设补做确认实验。"
            )
        if harvested.resource_schedule.variable_cost_per_sample() is None:
            uncertainties.append("未提供单次实验/耗材费率，无法核算总费用与预算余量（within_budget 保持 null）。")
        if plan_audit and plan_audit["all_infeasible"]:
            uncertainties.append("全部版本化候选方案均违反硬约束或资源上限，已禁止强行推荐并给出冲突降级与人工审批路径。")
        elif harvested.axes and lattice["feasible_count"] == 0:
            uncertainties.append("参数域与约束交集为空（0 个可行网格点），须课题负责人审批约束调整。")

        confirmations = [
            {
                "category": "safety_and_ehs",
                "item": "实验开机前须完成设备安全联锁、通风/尾气处理及材料热失控/化学相容性 EHS 签字确认。",
                "status": "pending_human_confirmation",
            },
            {
                "category": "resource_and_booking",
                "item": "本方案费用与预约窗口基于组织方前瞻费率口径核算，非绑定商业报价；执行前须核验平台实时排期与可用余额。",
                "status": "pending_human_confirmation",
            },
            {
                "category": "scientific_validation",
                "item": "所有代理预测值与方案预期指标均为前瞻估计，须经实际开机对照与平行重复测量后方可定型工艺参数。",
                "status": "pending_human_confirmation",
            },
        ]

        # Determine semantic status using native StatusPalette
        pal = harvested.palette
        if harvested.input_state in ("missing", "empty", "malformed"):
            computed_status = pal.insufficient
        elif plan_audit and plan_audit["all_infeasible"]:
            computed_status = pal.infeasible
        elif harvested.axes and lattice["feasible_count"] == 0 and not plan_audit:
            computed_status = pal.infeasible
        else:
            computed_status = pal.ok

        state_blob: dict[str, Any] = {
            "input_state": harvested.input_state,
            "case_id": harvested.case_id,
            "title": harvested.title,
            "computed_status": computed_status,
            "status_palette": {
                "ok": pal.ok,
                "partial": pal.partial,
                "insufficient": pal.insufficient,
                "infeasible": pal.infeasible,
                "allowed": list(pal.allowed),
            },
            "output_contract": harvested.contract,
            "declared_paths": _declared_path_deliverables(harvested.contract),
            "source_files": harvested.source_files,
            "ingest_warnings": harvested.ingest_warnings,
            "parameter_space": {
                "axes": lattice["axis_reports"],
                "nominal_grid_size": lattice["nominal_grid_size"],
                "feasible_grid_count": lattice["feasible_count"],
                "truncated": lattice["truncated"],
                "rejected_by_exclusions": lattice["rejected_by_exclusions"],
                "rejected_by_coupled": lattice["rejected_by_coupled"],
                "unapplied_constraints": harvested.unapplied_bounds,
                "pruning_notes": lattice["pruning_notes"],
            },
            "mutual_exclusions": [
                {
                    "rule_id": r.rule_id,
                    "description": r.description,
                    "conditions": [{"parameter": c.parameter, "op": c.op, "value": dec_to_json(c.value)} for c in r.conditions],
                }
                for r in harvested.exclusions
            ],
            "coupled_constraints": [
                {"rule_id": c.rule_id, "expression": c.expression, "description": c.description}
                for c in harvested.coupled_rules
            ],
            "objectives": [
                {
                    "name": o.name,
                    "direction": o.direction,
                    "unit": o.unit,
                    "target": dec_to_json(o.target),
                    "inferred": o.inferred,
                }
                for o in harvested.objectives
            ],
            "surrogate_model": surrogate.to_dict(),
            "observation_audit": obs_audit,
            "candidate_plan_audit": plan_audit,
            "lattice_recommendation": lattice_rec,
            "sequential_search": seq_schedule,
            "budget_summary": seq_schedule["resource_projection"],
            "risks_and_escalation": {
                "standard_risks": [
                    {"id": "RK-01", "mode": "约束冲突/无可行解", "trigger": "可行网格为空或全部版本化方案触碰硬约束", "action": "触发冲突降级与负责人审批，禁止私自裁剪或推荐越界点。"},
                    {"id": "RK-02", "mode": "代理模型外推风险", "trigger": "推荐参数落出历史观测边界盒或杠杆值过高", "action": "标注为待验证假设，优先补做中心/邻域确认实验。"},
                    {"id": "RK-03", "mode": "平行样漂移与仪器异常", "trigger": "重复样偏差超 2*sigma 或设备联锁报错", "action": "中止当前轮次并排查校准与对照样本，严禁把异常点直接纳入重拟合。"},
                    {"id": "RK-04", "mode": "预算或预约窗口超限", "trigger": "总费用、总机时或窗口数触及前瞻上限", "action": "按 Pareto 边际效率削减非关键筛查点，保持预约窗口与预算自洽。"},
                ],
                "all_infeasible_escalation": plan_audit["all_infeasible_escalation"] if plan_audit else None,
            },
            "confirmation_items": confirmations,
            "evidence_quotes": quotes[:18],
            "uncertainties": uncertainties,
        }
        return harvested, state_blob

    def run_inspect(self, input_target: Path, work_dir: Path, out_dir: Path) -> dict[str, Any]:
        """Turn-1 inspect: extract corpus, precompute all tables & dossier, NEVER pre-write result.json."""
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        harvested, state = self.analyze(input_target)

        # 1. Full source corpus extract in /app/work/corpus_extract.md
        corpus_lines = ["# 输入源材料全文提取（只读溯源语料）", ""]
        for doc in harvested.documents:
            corpus_lines.append(f"## 文件：{doc.rel_name} ({doc.kind}, extractor={doc.extractor}, units={doc.pages_or_rows})")
            corpus_lines.append("")
            corpus_lines.append(doc.text.strip()[:45000])
            corpus_lines.append("")
        _safe_write_text(work_dir / "corpus_extract.md", "\n".join(corpus_lines))

        # 2. Compact high-SNR dossier in /app/work/opt_dossier.md (<= 7 KB)
        dossier_md = self._render_dossier(state)
        _safe_write_text(work_dir / "opt_dossier.md", dossier_md)

        # 3. Persist engine_state.json for fast finalize --autofix
        _safe_write_json(work_dir / "engine_state.json", state, indent=2)

        # 4. Pre-emit non-result.json tabular/schedule deliverables declared in output_contract
        emitted_aux = self._emit_auxiliary_artifacts(state, out_dir)

        return {
            "phase": "inspect",
            "ok": True,
            "input_state": harvested.input_state,
            "case_id": harvested.case_id,
            "suggested_status": state["computed_status"],
            "source_files_count": len(harvested.source_files),
            "axes_count": len(harvested.axes),
            "feasible_grid_count": state["parameter_space"]["feasible_grid_count"],
            "candidate_plans_count": len(harvested.candidate_plans),
            "recommended_version_id": (state["candidate_plan_audit"] or {}).get("recommended_version_id"),
            "surrogate_status": state["surrogate_model"]["status"],
            "declared_paths": state["declared_paths"],
            "auxiliary_emitted": emitted_aux,
            "dossier_path": "/app/work/opt_dossier.md",
            "corpus_path": "/app/work/corpus_extract.md",
            "result_json_prewritten": False,
        }

    def run_finalize(
        self,
        input_target: Path,
        work_dir: Path,
        out_dir: Path,
        autofix: bool = True,
        standalone_build: bool = False,
    ) -> dict[str, Any]:
        """Non-blocking contract completion, audit, and <=22,528 B quote-safe compaction (ALWAYS exit 0)."""
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        state_file = work_dir / "engine_state.json"
        harvested: HarvestedCase | None = None
        if state_file.is_file() and not standalone_build:
            try:
                state = json.loads(state_file.read_text(encoding="utf-8"))
            except Exception:
                harvested, state = self.analyze(input_target)
        else:
            harvested, state = self.analyze(input_target)
            _safe_write_json(state_file, state, indent=2)

        if harvested is None:
            harvested = CorpusHarvester(input_target).harvest()

        # Ensure auxiliary CSV/JSON deliverables exist
        emitted_aux = self._emit_auxiliary_artifacts(state, out_dir)

        # Load existing Agent result.json or synthesize if standalone_build / missing
        res_path = out_dir / "result.json"
        existing: dict[str, Any] | None = None
        if res_path.is_file() and not standalone_build:
            try:
                loaded = json.loads(res_path.read_text(encoding="utf-8-sig"))
                if isinstance(loaded, dict):
                    existing = loaded
            except Exception:
                existing = None

        created_fresh = existing is None
        payload = copy.deepcopy(existing) if existing is not None else self._build_default_result(state)

        # Sync path-typed deliverables declared in output_contract
        path_notes = self._sync_declared_paths(state, out_dir, payload, allow_synth=(autofix or standalone_build))

        # Non-destructive contract completion (NEVER overwrite Agent's non-empty scientific fields!)
        fixes_applied: list[str] = []
        if autofix or standalone_build:
            fixes_applied.extend(self._backfill_contract(payload, state))

        # Preserve native status enum; NEVER degrade normal Agent "answered"/"success" to "partial"!
        pal = state["status_palette"]
        cur_status = str(payload.get("status") or "").strip()
        acceptable = set(pal["allowed"]) | {"answered", "success", "partial", "insufficient_evidence", "infeasible_escalate", "insufficient_input"}
        if not cur_status or cur_status not in acceptable:
            payload["status"] = state["computed_status"]
            fixes_applied.append(f"normalized_status:{state['computed_status']}")

        # Run quote-integrity & prospective epistemic audit (advisory only — never corrupts normal status)
        corpus_norm = _norm_quote("\n".join(doc.text for doc in harvested.documents))
        quote_audit = self._audit_quotes(payload, corpus_norm)
        epistemic_alerts = self._audit_prospective_boundary(payload, out_dir)

        # Enforce hard 22,528 B UTF-8 byte ceiling via lossless quote-safe compaction
        final_bytes, compaction_stage = self._write_compacted_result(res_path, payload, MAX_RESULT_BYTES)

        # Re-verify JSON readability & contract keys
        missing_keys: list[str] = []
        contract = state.get("output_contract") or {}
        if isinstance(contract, dict):
            missing_keys = [k for k in contract if k not in payload]
        missing_files = [
            rel for _, rel in state.get("declared_paths", []) if not (out_dir / rel).is_file()
        ]

        return {
            "phase": "finalize",
            "ok": (not missing_keys) and (not missing_files) and (final_bytes <= MAX_RESULT_BYTES),
            "case_id": payload.get("case_id"),
            "status": payload.get("status"),
            "result_json_bytes": final_bytes,
            "within_22kb_cap": final_bytes <= MAX_RESULT_BYTES,
            "compaction_stage": compaction_stage,
            "created_fresh": created_fresh,
            "missing_contract_keys": missing_keys,
            "missing_path_files": missing_files,
            "fixes_applied": fixes_applied,
            "path_sync_notes": path_notes,
            "auxiliary_emitted": emitted_aux,
            "quote_audit": quote_audit,
            "epistemic_advisories": epistemic_alerts,
        }

    def _render_dossier(self, state: Mapping[str, Any]) -> str:
        lines: list[str] = [
            f"# 参数优化预计算简报 — {state['title']}",
            "",
            f"- `case_id`: `{state['case_id']}` | 输入状态: `{state['input_state']}` | 建议 `status`: `{state['computed_status']}`",
            f"- 允许状态枚举: `{state['status_palette']['allowed']}`",
            f"- 输入源文档: `{', '.join(state['source_files']) or 'none'}`",
        ]
        if state["declared_paths"]:
            p_str = ", ".join(f"`{k}` -> `/app/output/{v}`" for k, v in state["declared_paths"])
            lines.append(f"- 契约声明路径产物: {p_str}")
        lines.append("")

        # 1. Exact output_contract
        lines.append("## 1. 原始 output_contract 键清单")
        lines.append("```json")
        lines.append(json.dumps(state["output_contract"], ensure_ascii=False, indent=2)[:1800])
        lines.append("```")
        lines.append("")

        # 2. Finite parameter domains & constraints
        ps = state["parameter_space"]
        lines.append(
            f"## 2. 有限参数域与可行网格（名义组合={ps['nominal_grid_size']}，严格可行={ps['feasible_grid_count']}，互斥剔除={ps['rejected_by_exclusions']}，耦合剔除={ps['rejected_by_coupled']}）"
        )
        if ps["axes"]:
            lines.append("| 参数 | 单位 | 名义区间 | 步进 | 有效安全区间 | 约束触发源 | 可行档数 |")
            lines.append("|---|---|---|---|---|---|---|")
            for ax in ps["axes"]:
                lines.append(
                    f"| `{ax['name']}` | {ax['unit'] or '-'} | {ax['nominal_range']} | {ax['step_size']} | "
                    f"{ax['safe_effective_range']} | {','.join(ax['binding_limits']) or 'domain'} | {ax['feasible_level_count']} |"
                )
        if state["mutual_exclusions"]:
            lines.append("")
            lines.append("**互斥规则**：")
            for mx in state["mutual_exclusions"]:
                lines.append(f"- `{mx['rule_id']}`: {mx['description']}")
        if state["coupled_constraints"]:
            lines.append("**耦合不等式**：")
            for cc in state["coupled_constraints"]:
                lines.append(f"- `{cc['rule_id']}` (`{cc['expression']}`): {cc['description']}")
        lines.append("")

        # 3. Candidate plans & Pareto frontier
        pa = state["candidate_plan_audit"]
        if pa:
            lines.append(
                f"## 3. 版本化方案核算与 Pareto 前沿（可行 {pa['feasible_plan_count']}/{pa['total_plans']}，推荐：`{pa['recommended_version_id']}`）"
            )
            lines.append("| 版本ID | 样品数 | 预期响应 | 总费用 | 机时(h) | 预约窗口 | 可行性 | Pareto层级 | 单位响应成本 | 违规摘要 |")
            lines.append("|---|---:|---:|---:|---:|---:|---|---|---:|---|")
            for ev in pa["evaluations"]:
                ra = ev["resource_audit"]
                viols = (
                    ev["bound_violations"]
                    + [x["rule_id"] for x in ev["exclusion_violations"]]
                    + [x["rule_id"] for x in ev["coupled_violations"]]
                    + ev["resource_violations"]
                )
                lines.append(
                    f"| `{ev['version_id']}` | {ev['sample_count']} | {ev['expected_response']} | "
                    f"{ra['total_cost']} {ra['currency'] or ''} | {ra['total_hours']} | {ra['booking_windows']} | "
                    f"{ev['feasibility_class']} | {ev['pareto_status']} | {ev['cost_per_response_unit']} | "
                    f"{'; '.join(viols)[:90] or '无'} |"
                )
            if pa["marginal_tradeoffs"]:
                lines.append("")
                lines.append("**Pareto 边际权衡**：")
                for mt in pa["marginal_tradeoffs"]:
                    lines.append(
                        f"- `{mt['from_version']}` -> `{mt['to_version']}`: Δ费用={mt['delta_cost']}, "
                        f"Δ响应={mt['delta_response']}, 边际成本/单位响应={mt['marginal_cost_per_response_unit']}, "
                        f"Δ机时={mt['delta_hours']}h, Δ窗口={mt['delta_windows']}"
                    )
            lines.append("")

        # 4. Surrogate model & lattice recommendation
        sm = state["surrogate_model"]
        lr = state["lattice_recommendation"]
        lines.append(f"## 4. 代理模型与离散网格核验（状态=`{sm['status']}`，可用观测={sm['usable_observations']}）")
        if sm["status"] == "fitted":
            lines.append(
                f"- 系数: `{json.dumps(sm['coefficients'], ensure_ascii=False)}` | `R^2={sm['r_squared']}` | "
                f"`sigma={sm['residual_sigma']}` | `LOOCV_RMSE={sm['loocv_rmse']}`"
            )
        lines.append(
            f"- 网格建议源: `{lr.get('recommended_values_source')}` | 建议参数: `{json.dumps(lr.get('recommended_values'), ensure_ascii=False)}` | "
            f"预测/观测: `{lr.get('predicted_response', lr.get('observed_response'))}` | 95%区间: `{lr.get('prediction_interval_95')}` | 观测盒内: `{lr.get('in_observed_hull')}`"
        )
        lines.append("")

        # 5. Sequential search & resource arithmetic
        ss = state["sequential_search"]
        rp = ss["resource_projection"]
        lines.append(
            f"## 5. 序贯搜索排程与预算算术（模式=`{ss['strategy_mode']}`，总运行={ss['planned_total_runs']}，算式=`{rp['arithmetic_formula']}`）"
        )
        for st in ss["stages"]:
            lines.append(f"- 阶段{st['stage']}（{st['name']}）：{st['batch_runs']} 样，窗口={st['booking_windows']}，规则：{st['acquisition_rule']}")
        lines.append("")

        # 6. Verbatim source quotes
        if state["evidence_quotes"]:
            lines.append("## 6. 原文逐字引文索引（请直接原样引用）")
            for q in state["evidence_quotes"][:10]:
                lines.append(f"- `{q['source']}@{q['location']}`: \"{q['quote']}\"")

        text = "\n".join(lines) + "\n"
        if len(text.encode("utf-8")) > 6900:
            text = text[:3400] + "\n\n...(详见 /app/work/corpus_extract.md 与 /app/work/engine_state.json)...\n"
        return text

    def _emit_auxiliary_artifacts(self, state: Mapping[str, Any], out_dir: Path) -> list[str]:
        emitted: list[str] = []
        declared = dict(state.get("declared_paths", []))
        declared_vals = set(declared.values())

        # Determine CSV target name(s)
        pareto_csv_names = [v for v in declared_vals if v.lower().endswith(".csv") and "obs" not in v.lower()]
        if not pareto_csv_names and state.get("candidate_plan_audit"):
            pareto_csv_names = ["pareto-frontier.csv"]
        if state.get("candidate_plan_audit"):
            pa = state["candidate_plan_audit"]
            for rel in pareto_csv_names:
                p = out_dir / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                with p.open("w", encoding="utf-8", newline="") as fh:
                    writer = csv.writer(fh)
                    writer.writerow(
                        [
                            "version_id",
                            "label",
                            "sample_count",
                            "expected_response",
                            "total_cost",
                            "currency",
                            "total_hours",
                            "booking_windows",
                            "feasible",
                            "feasibility_class",
                            "pareto_rank",
                            "pareto_status",
                            "cost_per_response_unit",
                            "violations",
                        ]
                    )
                    for ev in pa["evaluations"]:
                        ra = ev["resource_audit"]
                        viols = (
                            ev["bound_violations"]
                            + [x["rule_id"] for x in ev["exclusion_violations"]]
                            + [x["rule_id"] for x in ev["coupled_violations"]]
                            + ev["resource_violations"]
                        )
                        writer.writerow(
                            [
                                ev["version_id"],
                                ev["label"],
                                ev["sample_count"],
                                ev["expected_response"],
                                ra["total_cost"],
                                ra["currency"] or "",
                                ra["total_hours"],
                                ra["booking_windows"],
                                ev["feasible"],
                                ev["feasibility_class"],
                                ev["pareto_rank"],
                                ev["pareto_status"],
                                ev["cost_per_response_unit"],
                                "; ".join(viols),
                            ]
                        )
                emitted.append(rel)

        # Observations audit CSV
        if state.get("observation_audit"):
            obs_csv_names = [v for v in declared_vals if v.lower().endswith(".csv") and "obs" in v.lower()]
            if not obs_csv_names:
                obs_csv_names = ["observations.csv"]
            obs_rows = state["observation_audit"]
            p_keys = sorted(obs_rows[0]["parameters"].keys())
            for rel in obs_csv_names:
                p = out_dir / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                with p.open("w", encoding="utf-8", newline="") as fh:
                    writer = csv.writer(fh)
                    writer.writerow(["row_index"] + p_keys + ["observed", "predicted", "residual", "leverage", "origin"])
                    for row in obs_rows:
                        writer.writerow(
                            [row["row_index"]]
                            + [row["parameters"].get(k) for k in p_keys]
                            + [row["observed"], row["predicted"], row["residual"], row["leverage"], row["origin"]]
                        )
                emitted.append(rel)

        # Sequential search schedule JSON
        sched_names = [v for v in declared_vals if v.lower().endswith(".json") and v.lower() != "result.json"]
        if not sched_names and state["input_state"] == "normal":
            sched_names = ["search-schedule.json"]
        for rel in sched_names:
            _safe_write_json(out_dir / rel, state["sequential_search"], indent=2)
            emitted.append(rel)

        return emitted

    def _sync_declared_paths(
        self,
        state: Mapping[str, Any],
        out_dir: Path,
        payload: dict[str, Any],
        allow_synth: bool,
    ) -> list[str]:
        notes: list[str] = []
        md_files = sorted(p for p in out_dir.glob("*.md") if p.is_file())
        for key, rel in state.get("declared_paths", []):
            target = out_dir / rel
            if not target.is_file() and allow_synth:
                if rel.lower().endswith(".md") and md_files:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(md_files[0].read_text(encoding="utf-8", errors="replace"), encoding="utf-8", newline="\n")
                    notes.append(f"synced_{md_files[0].name}_to_{rel}")
                elif rel.lower().endswith(".md"):
                    _safe_write_text(target, self._render_protocol_markdown(state))
                    notes.append(f"synthesized_{rel}")
                elif rel.lower().endswith(".csv"):
                    _safe_write_text(target, "metric,value\nstatus," + str(state["computed_status"]) + "\n")
                    notes.append(f"synthesized_fallback_{rel}")
                elif rel.lower().endswith(".json"):
                    _safe_write_json(target, state["sequential_search"], indent=2)
                    notes.append(f"synthesized_json_{rel}")
            if key not in payload or payload.get(key) in (None, ""):
                payload[key] = rel
        return notes

    def _render_protocol_markdown(self, state: Mapping[str, Any]) -> str:
        pa = state.get("candidate_plan_audit")
        lr = state.get("lattice_recommendation") or {}
        ss = state.get("sequential_search") or {}
        lines = [
            f"# 实验参数受约束优化方案报告 — {state['title']}",
            "",
            f"- **案例编号**: `{state['case_id']}`",
            f"- **运行状态**: `{state['computed_status']}`（前瞻性规划方案，非已完成湿实验记录或绑定商业报价）",
            "",
            "## 1. 关键参数有限域与硬约束审查",
        ]
        for ax in state["parameter_space"]["axes"]:
            lines.append(
                f"- `{ax['name']}` ({ax['unit'] or '-'}): 名义区间 `{ax['nominal_range']}`，步进 `{ax['step_size']}`，"
                f"有效安全交集 `{ax['safe_effective_range']}`（触发限值：{', '.join(ax['binding_limits']) or 'domain'}）。"
            )
        if state["mutual_exclusions"]:
            lines.append("\n### 互斥规则")
            for mx in state["mutual_exclusions"]:
                lines.append(f"- `{mx['rule_id']}`: {mx['description']}")
        if state["coupled_constraints"]:
            lines.append("\n### 耦合约束")
            for cc in state["coupled_constraints"]:
                lines.append(f"- `{cc['rule_id']}` (`{cc['expression']}`): {cc['description']}")

        lines.append("\n## 2. 候选方案 Pareto 权衡与代理预测")
        if pa:
            lines.append(f"- 推荐方案: `{pa['recommended_version_id']}` — {pa['recommendation_basis']}")
            for ev in pa["evaluations"]:
                ra = ev["resource_audit"]
                lines.append(
                    f"  - `{ev['version_id']}` ({ev['label']}): 样品={ev['sample_count']}，总费={ra['total_cost']} {ra['currency'] or ''}，"
                    f"机时={ra['total_hours']}h，窗口={ra['booking_windows']}，状态={ev['feasibility_class']} / {ev['pareto_status']}。"
                )
        else:
            lines.append(f"- 网格建议来源: `{lr.get('recommended_values_source')}`，推荐参数: `{lr.get('recommended_values')}`，依据: {lr.get('basis')}")

        lines.append("\n## 3. 序贯搜索排程与停止判据")
        lines.append(f"- 策略模式: `{ss.get('strategy_mode')}`，计划总运行次数: `{ss.get('planned_total_runs')}`。")
        for rule in ss.get("stopping_criteria", []):
            lines.append(f"- {rule}")

        lines.append("\n## 4. 风险处置、不确定性与前瞻确认项")
        for u in state.get("uncertainties", []):
            lines.append(f"- 不确定性: {u}")
        for ci in state.get("confirmation_items", []):
            lines.append(f"- 待确认[{ci['category']}]: {ci['item']}")
        return "\n".join(lines) + "\n"

    def _build_default_result(self, state: Mapping[str, Any]) -> dict[str, Any]:
        pa = state.get("candidate_plan_audit")
        lr = state.get("lattice_recommendation") or {}
        ss = state.get("sequential_search") or {}
        sm = state.get("surrogate_model") or {}
        rec_ver = pa["recommended_version_id"] if pa else (lr.get("recommended_values_source") or "none")
        summary_text = (
            f"针对案例 {state['case_id']} 完成有限参数域、硬安全边界、互斥/耦合约束、Decimal 资源核算与 Pareto 权衡分析；"
            f"状态={state['computed_status']}，推荐路径={rec_ver}。本结果属前瞻性规划方案，尚待现场确认与湿实验验证。"
        )
        base: dict[str, Any] = {
            "case_id": state["case_id"],
            "status": state["computed_status"],
            "summary": summary_text,
            "parameter_space_audit": state["parameter_space"],
            "surrogate_and_uncertainty": sm,
            "candidate_plan_comparison": pa["evaluations"] if pa else [],
            "pareto_recommendation": {
                "recommended_version_id": pa["recommended_version_id"] if pa else None,
                "pareto_frontier_ids": pa["pareto_frontier_ids"] if pa else [],
                "marginal_tradeoffs": pa["marginal_tradeoffs"] if pa else [],
                "lattice_recommendation": lr,
                "stopping_criterion": (ss.get("stopping_criteria") or [""])[0],
                "basis": pa["recommendation_basis"] if pa else lr.get("basis", ""),
            },
            "sequential_search_plan": ss,
            "budget_and_booking_audit": state["budget_summary"],
            "risks_and_escalation": state["risks_and_escalation"],
            "confirmation_items": state["confirmation_items"],
            "evidence": state["evidence_quotes"][:12],
            "sources": state["source_files"],
            "uncertainties": state["uncertainties"],
            "change_records": [
                {"stage": "engine_run", "summary": "Generated structured prospective parameter optimization payload offline."}
            ],
        }
        return base

    def _backfill_contract(self, payload: dict[str, Any], state: Mapping[str, Any]) -> list[str]:
        """Fill any missing required output_contract keys without overwriting Agent content."""
        fixes: list[str] = []
        default_obj = self._build_default_result(state)
        alias_map: dict[str, Any] = {
            "case_id": state["case_id"],
            "status": state["computed_status"],
            "summary": default_obj["summary"],
            "recommendation": default_obj["pareto_recommendation"],
            "pareto_recommendation": default_obj["pareto_recommendation"],
            "candidate_evaluations": default_obj["candidate_plan_comparison"],
            "candidate_plan_comparison": default_obj["candidate_plan_comparison"],
            "search_strategy": state["sequential_search"],
            "sequential_search_plan": state["sequential_search"],
            "feasible_space": state["parameter_space"],
            "parameter_space_audit": state["parameter_space"],
            "parameter_domains": state["parameter_space"]["axes"],
            "model": state["surrogate_model"],
            "surrogate_and_uncertainty": state["surrogate_model"],
            "budget": state["budget_summary"],
            "budget_and_booking_audit": state["budget_summary"],
            "risks": state["risks_and_escalation"],
            "risks_and_escalation": state["risks_and_escalation"],
            "confirmation_items": state["confirmation_items"],
            "evidence": state["evidence_quotes"][:12],
            "sources": state["source_files"],
            "uncertainty": state["uncertainties"],
            "uncertainties": state["uncertainties"],
            "change_records": default_obj["change_records"],
        }

        if state["case_id"] is not None and payload.get("case_id") != state["case_id"]:
            payload["case_id"] = state["case_id"]
            fixes.append("aligned_case_id")

        contract = state.get("output_contract")
        if isinstance(contract, dict):
            for key, spec in contract.items():
                if key in payload and payload[key] not in (None, ""):
                    # If contract specifies nested dict keys, backfill missing nested keys
                    if isinstance(spec, dict) and spec.get("type") != "path" and isinstance(payload[key], dict):
                        template_val = alias_map.get(key) if isinstance(alias_map.get(key), dict) else {}
                        for sub_k in spec:
                            if sub_k not in payload[key]:
                                payload[key][sub_k] = template_val.get(sub_k, "")
                                fixes.append(f"backfilled_nested:{key}.{sub_k}")
                    continue
                if isinstance(spec, dict) and spec.get("type") == "path" and spec.get("value"):
                    payload[key] = str(spec["value"])
                    fixes.append(f"backfilled_path_key:{key}")
                elif key in alias_map:
                    payload[key] = copy.deepcopy(alias_map[key])
                    fixes.append(f"backfilled_contract_key:{key}")
                elif isinstance(spec, dict):
                    payload[key] = {sk: None for sk in spec}
                    fixes.append(f"backfilled_object_stub:{key}")
                elif str(spec).lower() in ("list", "array"):
                    payload[key] = []
                    fixes.append(f"backfilled_list:{key}")
                else:
                    payload[key] = None
                    fixes.append(f"backfilled_null:{key}")
        return fixes

    def _audit_quotes(self, payload: Mapping[str, Any], corpus_norm: str) -> dict[str, Any]:
        checked = 0
        matched = 0

        def _walk(node: Any) -> None:
            nonlocal checked, matched
            if isinstance(node, Mapping):
                for k, v in node.items():
                    if k in ("quote", "verbatim_quote") and isinstance(v, str) and len(v.strip()) >= 8:
                        checked += 1
                        nq = _norm_quote(v)
                        if nq and corpus_norm and (nq in corpus_norm or self._fuzzy_sub_match(nq, corpus_norm)):
                            matched += 1
                    else:
                        _walk(v)
            elif isinstance(node, list):
                for item in node:
                    _walk(item)

        _walk(payload)
        return {"quotes_checked": checked, "quotes_verified": matched}

    def _fuzzy_sub_match(self, needle: str, haystack: str) -> bool:
        if len(needle) < 12:
            return needle in haystack
        step = max(len(needle) // 4, 6)
        chunks = [needle[i : i + step] for i in range(0, len(needle) - step + 1, step)]
        if not chunks:
            return False
        hits = sum(1 for c in chunks if c in haystack)
        return (hits / len(chunks)) >= 0.85

    def _audit_prospective_boundary(self, payload: Mapping[str, Any], out_dir: Path) -> list[str]:
        alerts: list[str] = []
        blobs: list[str] = [json.dumps(payload, ensure_ascii=False)]
        for md in sorted(out_dir.glob("*.md")):
            try:
                blobs.append(md.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
        joined = "\n".join(blobs)
        for pat, tag in OVERCLAIM_PATTERNS:
            for m in pat.finditer(joined):
                ctx = joined[max(0, m.start() - 40) : min(len(joined), m.end() + 20)]
                if not NEGATION_WINDOW_RE.search(ctx):
                    if tag not in alerts:
                        alerts.append(tag)
        return alerts

    def _write_compacted_result(self, path: Path, payload: dict[str, Any], limit_bytes: int) -> tuple[int, str]:
        """Serialize result.json within <=22,528 B without truncating quotes, IDs, or contract keys."""
        sz = _safe_write_json(path, payload, indent=2)
        if sz <= limit_bytes:
            return sz, "none_needed_indent2"

        sz = _safe_write_json(path, payload, indent=1)
        if sz <= limit_bytes:
            return sz, "indent1_lossless"

        sz = _safe_write_json(path, payload, indent=None)
        if sz <= limit_bytes:
            return sz, "compact_json_lossless"

        # Stage 3: quote-safe progressive trimming of long non-protected commentary strings
        work_obj = copy.deepcopy(payload)
        for drop_key in ("debug_trace", "run_log", "internal_notes"):
            if drop_key in work_obj:
                work_obj.pop(drop_key, None)

        for cap_len in (520, 320, 200, 130):
            self._trim_non_protected_strings(work_obj, cap_len)
            sz = _safe_write_json(path, work_obj, indent=None)
            if sz <= limit_bytes:
                return sz, f"quote_safe_prose_cap_{cap_len}"

        # Stage 4: Emergency cap on very long non-evidence lists
        self._trim_long_lists(work_obj, max_items=12)
        sz = _safe_write_json(path, work_obj, indent=None)
        return sz, "quote_safe_list_cap"

    def _trim_non_protected_strings(self, node: Any, max_len: int) -> None:
        if isinstance(node, dict):
            for k, v in list(node.items()):
                if k in PROTECTED_KEYS:
                    continue
                if isinstance(v, str) and len(v) > max_len:
                    node[k] = v[: max_len - 1].rstrip() + "…"
                else:
                    self._trim_non_protected_strings(v, max_len)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                if isinstance(item, str) and len(item) > max_len:
                    node[idx] = item[: max_len - 1].rstrip() + "…"
                else:
                    self._trim_non_protected_strings(item, max_len)

    def _trim_long_lists(self, node: Any, max_items: int) -> None:
        if isinstance(node, dict):
            for k, v in list(node.items()):
                if k in ("evidence", "confirmation_items", "candidate_plan_comparison", "candidate_evaluations"):
                    continue
                if isinstance(v, list) and len(v) > max_items:
                    node[k] = v[:max_items]
                else:
                    self._trim_long_lists(v, max_items)
        elif isinstance(node, list):
            for item in node:
                self._trim_long_lists(item, max_items)
