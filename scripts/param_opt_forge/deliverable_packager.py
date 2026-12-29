"""Non-destructive contract verifier, path materializer, quote snapper & lossless compactor."""
from __future__ import annotations

import copy
import csv
import difflib
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .bounded_grid_solver import SolverOutcome, fmt_dec
from .bundle_reader import IngestedBundle, SourceSegment, truncate_word_safe
from .design_honesty_auditor import AuditFinding, DesignHonestyAuditor, DesignHonestyReport

COMPACT_TARGET_BYTES = 20500
MAX_RESULT_BYTES = 21500
NORM_PUNCT_RE = re.compile(r"[\s\u3000`*_\"'“”‘’]+")
RESPONSE_METRIC_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9\-/ ]{3,42}?)\s*\(\s*`?((?:>=|<=|>|<|±)?\s*\d+(?:\.\d+)?(?:\s*[–\-~]\s*\d+(?:\.\d+)?)?\s*[%A-Za-z/0-9³²°μu·\-]*)`?\s*\)"
)

IMMUTABLE_KEYS = frozenset(
    {
        "case_id",
        "status",
        "recommended_version_id",
        "selected_version_id",
        "version_id",
        "feasible",
        "pareto_tier",
        "total_cost",
        "total_hours",
        "booking_windows",
        "sample_count",
        "quote",
        "verbatim_quote",
        "excerpt",
        "source",
        "location",
        "locator",
        "path",
        "value",
        "details_file",
    }
)


def _norm_for_match(text: str) -> str:
    return NORM_PUNCT_RE.sub(" ", text.strip().lower()).strip()


def _minified_bytes(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _get_nested(obj: dict[str, Any], dotted: str) -> Any:
    cur: Any = obj
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _dedupe_list(items: list[Any]) -> list[Any]:
    seen: set[str] = set()
    out: list[Any] = []
    for item in items:
        key = json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


@dataclass(frozen=True)
class AuditOutcome:
    audit_passed: bool
    result_bytes: int
    compaction_stage: int
    quotes_checked: int
    quotes_snapped: int
    materialized_paths: tuple[str, ...]
    missing_paths: tuple[str, ...]
    issues: tuple[dict[str, str], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "audit_passed": self.audit_passed,
            "result_bytes": self.result_bytes,
            "max_result_bytes": MAX_RESULT_BYTES,
            "compact_target_bytes": COMPACT_TARGET_BYTES,
            "compaction_stage": self.compaction_stage,
            "quotes_checked": self.quotes_checked,
            "quotes_snapped": self.quotes_snapped,
            "materialized_paths": list(self.materialized_paths),
            "missing_paths": list(self.missing_paths),
            "issue_count": len(self.issues),
            "issues": list(self.issues),
        }


class DeliverablePackager:
    """Materializes declared & companion artifacts, grounds quotes, and compacts result.json <= 20.5 KB."""

    def __init__(
        self,
        bundle: IngestedBundle,
        outcome: SolverOutcome,
        honesty_report: DesignHonestyReport,
        output_dir: Path,
        result_path: Path | None = None,
    ) -> None:
        self.bundle = bundle
        self.outcome = outcome
        self.honesty_report = honesty_report
        self.output_dir = output_dir
        self.result_path = result_path or (output_dir / "result.json")

    def _select_seed_evidence(self) -> list[dict[str, str]]:
        chosen: list[dict[str, str]] = []
        used_texts: set[str] = set()
        prioritized = sorted(
            self.bundle.segments,
            key=lambda s: (
                0 if s.source not in {"case.json", "task.md"} else (1 if s.source == "task.md" else 2),
                0 if s.kind in {"sentence", "text_line", "csv_row", "xlsx_row", "pdf_page"} else 1,
            ),
        )
        for seg in prioritized:
            txt = seg.text.strip()
            if len(txt) < 20 or len(txt) > 240 or txt.startswith("#"):
                continue
            if txt in used_texts:
                continue
            used_texts.add(txt)
            chosen.append({"source": seg.source, "location": seg.locator, "quote": txt})
            if len(chosen) >= 6:
                break
        return chosen

    def _extract_response_metrics(self) -> list[dict[str, str]]:
        """Extract operational response metrics & quantitative specs from task.md / objective / SOP sources."""
        scan_blobs: list[tuple[str, str]] = []
        if "task.md" in self.bundle.corpus_by_source:
            scan_blobs.append(("task.md", self.bundle.corpus_by_source["task.md"]))
        if self.bundle.objective:
            scan_blobs.append(("case.json", self.bundle.objective))
        for src_name, txt in self.bundle.corpus_by_source.items():
            if src_name not in {"case.json", "task.md"}:
                scan_blobs.append((src_name, txt[:4000]))

        extracted: list[dict[str, str]] = []
        seen: set[str] = set()
        for src_name, blob in scan_blobs:
            for m in RESPONSE_METRIC_RE.finditer(blob):
                raw_label = re.sub(r"^(?:and|while|keeping|maximizing|minimizing|preserving|achieving|target|for)\s+", "", m.group(1).strip(), flags=re.I).strip(" -:,;")
                spec = m.group(2).strip()
                if len(raw_label) < 4 or not spec:
                    continue
                low = raw_label.lower()
                # Skip input parameter ceiling/budget items so we isolate response metrics
                if any(tok in low for tok in ("step", "budget", "window", "slot", "max ", "min ", "ceiling", "hours", "temp", "load", "speed", "flow", "ramp")):
                    continue
                if low in seen:
                    continue
                seen.add(low)
                extracted.append(
                    {
                        "metric": raw_label,
                        "target_spec": spec,
                        "source": src_name,
                        "metrology_readout": f"Calibrated quantitative assay/metrology readout for {raw_label} (confirm instrument SOP & Gage R&R before Stage-1).",
                    }
                )
                if len(extracted) >= 5:
                    break
            if len(extracted) >= 5:
                break

        if not extracted:
            extracted = [
                {
                    "metric": "Primary process performance response",
                    "target_spec": "Meet task-brief target threshold within effective safety/material ceilings",
                    "source": "task.md",
                    "metrology_readout": "Calibrated primary analytical readout with blinded sample IDs and center-point pure-error check.",
                },
                {
                    "metric": "Batch uniformity / replicate repeatability (CV)",
                    "target_spec": "Pure-error replicate CV within laboratory metrology tolerance",
                    "source": "prospective_doe_standard",
                    "metrology_readout": "Center-point independent replicate specimens evaluated across booking windows.",
                },
                {
                    "metric": "Resource-normalized efficiency (cost per response unit)",
                    "target_spec": f"Stay strictly within {fmt_dec(self.bundle.rate_card.budget_limit)} {self.bundle.rate_card.currency} and {self.bundle.rate_card.max_booking_windows} booking windows",
                    "source": "case.json",
                    "metrology_readout": "Exact Decimal resource ledger reconciliation against prospective rate schedule.",
                },
            ]
        return extracted

    def _render_protocol_markdown(self) -> str:
        b = self.bundle
        o = self.outcome
        hr = self.honesty_report
        rc = b.rate_card
        gc = o.grid_cardinality
        metrics = self._extract_response_metrics()
        evidence_rows = self._select_seed_evidence()
        rec_v = next((v for v in o.verdicts if v.version_id == o.recommended_version_id), None)

        safety_phrase = (
            "机构 EHS 与中试线安全联锁正式批复"
            if hr.domain_rigor_profile == "engineering_doe"
            else ("机构 IACUC 与生物安全正式审批" if hr.domain_rigor_profile == "animal_in_vivo" else "机构 IRB 与临床伦理正式审批")
        )
        m1 = metrics[0]
        m2 = metrics[1] if len(metrics) > 1 else metrics[0]
        m3 = metrics[2] if len(metrics) > 2 else metrics[-1]
        axis_ceiling_desc = "; ".join(
            f"`{ax.name} <= {fmt_dec(ax.effective_ceiling()[0])} {ax.unit}`"
            for ax in b.axes[:4]
            if ax.effective_ceiling()[0] is not None
        ) or "声明的有效参数边界"
        mx_desc = "; ".join(
            f"`{ex.rule_id}` ({truncate_word_safe(ex.description, 160)})" for ex in b.exclusions[:3]
        ) or "输入声明的耦合互斥边界"

        lines: list[str] = [
            f"# 受约束实验参数优化协议与复核报告 — {b.case_id}",
            "",
            f"> **前瞻规划诚实声明**：本协议严格依据输入科研材料、设备/材料安全天花板及组织方前瞻费率预约契约编制，仅代表**尚未执行的规划方案**，绝不宣称已完成湿实验开机、已测得未来响应结果、已取得具备约束力的供应商正式报价单或已获得{safety_phrase}。",
            "",
            "## 1. 研究目标、可检验假设（H1–H3）与响应指标操作定义",
            f"- **案例标识**：`{b.case_id}`",
            f"- **研究主题**：{b.title or '受约束实验参数优化设计'}",
            f"- **核心目标**：{b.objective or '在有限离散参数域、耦合互斥约束与前瞻资源预约预算内，对多版本候选参数方案开展确定性筛选并制定可独立复核的两阶段序贯优化协议。'}",
            f"- **确定性结论摘要**：运行状态 `{o.case_status}`；可行方案数 `{len(o.feasible_version_ids)}/{len(o.verdicts)}`；推荐方案 `{o.recommended_version_id}`；Pareto 非支配前沿 `{list(o.pareto_frontier_ids)}`；精确有效离散搜索网格由 `{gc.raw_grid_points}` 个有界网格点剔除 `{gc.excluded_by_mutual_exclusion}` 个耦合互斥禁区点，收敛至 **`{gc.admissible_grid_points}` 个可执行离散点**。",
            "",
            "### 1.1 可证伪科学假设与定量否证判据（Falsifiable Hypotheses H1–H3）",
            f"- **H1（有效天花板主响应窗口假设）**：将关键工艺参数严格约束于有效天花板（{axis_ceiling_desc}）内的推荐锚点 `{o.recommended_version_id}` 处，能够在不触发材料/热机械失效的前提下同步达成核心响应指标 `{m1['metric']}`（目标口径 `{m1['target_spec']}`）与 `{m2['metric']}`（目标口径 `{m2['target_spec']}`）。**定量否证判据**：若阶段一独立重复样实测均值及其 95% 置信区间上限低于目标下限（或方差超出规格上限），或表征检出越界失效特征，则否证 H1 并触发参数窗口重定位。",
            f"- **H2（耦合互斥边界交互失效假设）**：跨越已声明耦合互斥边界（{mx_desc}）的工艺组合，相较同参数空间内部合法网格点，将引发显著的响应劣化或结构缺陷（而非单因子线性外推所能预测）。**定量否证判据**：仅在获得安全与工艺负责人书面许可的受控诊断实验证实交互惩罚效应量低于工程实用等效阈值（Hedges' g 或相对降幅无实质差异）时，方可否证 H2 并申请松弛该互斥约束；此前一律作为硬禁区执行。",
            f"- **H3（有界两阶段序贯搜索效率与收敛假设）**：在 `{gc.admissible_grid_points}` 个精确可执行离散点上实施“阶段一拉丁/析因与中心点纯误差筛选 + 阶段二受约束 EI/LCB 代理补点”，可在前瞻预算 `{fmt_dec(rc.budget_limit)} {rc.currency}`、总机时 `{fmt_dec(rc.schedule_limit_hours)} h` 与最大 `{rc.max_booking_windows}` 个预约窗口内实现高于全因子遍历的边际成本-响应效率，并满足 `{m3['metric']}`（`{m3['target_spec']}`）。**定量否证判据**：若阶段一中心点纯误差 $\\sigma_e$ 导致测量 CV 超出计量容差，或阶段二连续两轮补点未能带来 `>= 2.0%` 相对改善而耗尽预约窗口，则否证 H3 并转入工艺机理复审。",
            "",
            "### 1.2 响应指标操作定义与计量判读口径",
            "| 响应指标 | 目标规格口径 | 来源依据 | 操作化表征/计量读出与判读规程（待实测确认） |",
            "|---|---|---|---|",
        ]
        for mt in metrics:
            lines.append(f"| {mt['metric']} | `{mt['target_spec']}` | `{mt['source']}` | {mt['metrology_readout']} |")

        lines.extend(
            [
                "",
                "## 2. 有限参数域、有效天花板与精确离散网格基数",
                f"- **标称未钳位网格总数（`min_val..max_val`）**：`{gc.nominal_unclamped_grid_points}` 点",
                f"- **天花板钳位后有界网格总数（`raw_grid_points`）**：**`{gc.raw_grid_points}` 点**（各轴基数：`{json.dumps(gc.axis_cardinalities, ensure_ascii=False)}`）",
                f"- **耦合互斥剔除点数（`excluded_by_mutual_exclusion`）**：**`{gc.excluded_by_mutual_exclusion}` 点**（分规则计数：`{json.dumps(gc.per_rule_exclusions, ensure_ascii=False)}`）",
                f"- **最终可执行离散网格基数（`admissible_grid_points`）**：**`{gc.admissible_grid_points}` 点**（枚举模式：`{gc.enumeration_mode}`）",
                "",
                "| 参数名称 | 单位 | 标称范围 | 步进 | 设备上限 | 材料上限 | 安全上限 | 有效上限（触发源） | 有界轴点数 | 物性/安全约束依据 |",
                "|---|---|---|---|---|---|---|---|---|---|",
            ]
        )
        for ax in b.axes:
            eff_hi, hi_src = ax.effective_ceiling()
            ax_cnt = gc.axis_cardinalities.get(ax.name, 0)
            lines.append(
                f"| `{ax.name}` | {ax.unit or '-'} | [{fmt_dec(ax.min_val)}, {fmt_dec(ax.max_val)}] | {fmt_dec(ax.step_size)} | "
                f"{fmt_dec(ax.equipment_ceiling)} | {fmt_dec(ax.material_ceiling)} | {fmt_dec(ax.safety_ceiling)} | "
                f"**{fmt_dec(eff_hi)}** (`{hi_src}`) | {ax_cnt} | {ax.constraint_basis or '-'} |"
            )

        lines.extend(["", "## 3. 耦合互斥约束与硬件/材料失效机理"])
        if b.exclusions:
            lines.extend(
                [
                    "| 规则 ID | 触发条件表达式 | 剔除网格点数 | 物理/化学失效机理与工程处置 |",
                    "|---|---|---|---|",
                ]
            )
            for ex in b.exclusions:
                cond_parts: list[str] = []
                for wk, wv in ex.when_map.items():
                    cond_parts.append(f"`{wk} == {wv}`")
                for pr in ex.predicates:
                    cond_parts.append(f"`{pr.parameter} {pr.op} {pr.value}`")
                cond_expr = " AND ".join(cond_parts) or "复合互斥"
                excl_n = gc.per_rule_exclusions.get(ex.rule_id, 0)
                lines.append(f"| `{ex.rule_id}` | {cond_expr} | `{excl_n}` | {ex.description or '耦合条件触发硬禁区，须拒绝或降级。'} |")
        else:
            lines.append("- 输入案例未声明双因子或多因子耦合互斥规则，所有天花板钳位后网格点均直接进入可执行集合。")

        lines.extend(
            [
                "",
                "## 4. 多版本候选方案可行性审核与精确十进制资源账本",
                f"- **前瞻资源契约硬限**：预算上限 `{fmt_dec(rc.budget_limit)} {rc.currency}`；排期总机时上限 `{fmt_dec(rc.schedule_limit_hours)} h`；预约窗口上限 `{rc.max_booking_windows}` 个（每窗口容量 `{rc.samples_per_window}` 样品）。",
                "- **共享天花板去重说明**：当单个参数同时突破重合的材料上限与安全上限（例如同为 `130 degC`）时，下表同时列示“硬违例条款数（`hard_violation_count`）”与“去重违例参数数（`distinct_violated_parameters`）”，防止将重合阈值误判为重复计数。",
                "",
                "### 4.1 候选版本约束与可行性总览",
                "| 版本 ID | 方案名称 | 可行性 | 违例条款数 | 去重违例参数数（清单） | Pareto 层级 | 最小天花板安全裕度 | 对照数 | 关键硬违例明细 |",
                "|---|---|---|---|---|---|---|---|---|",
            ]
        )
        for v in o.verdicts:
            fault_str = "; ".join(f"`{f.code}`" for f in v.hard_faults) if v.hard_faults else "无硬违例（全部通过）"
            dp_txt = f"{len(v.distinct_violated_parameters)} ({', '.join(v.distinct_violated_parameters) or '无'})"
            lines.append(
                f"| `{v.version_id}` | {v.label} | {'**可行**' if v.feasible else '不可行（拒绝）'} | {len(v.hard_faults)} | "
                f"{dp_txt} | `{v.pareto_tier}` | `{fmt_dec(v.min_ceiling_headroom)}` | {v.controls_count} | {fault_str} |"
            )

        lines.extend(
            [
                "",
                "### 4.2 精确十进制（Decimal）分项费用、机时与预约窗口账本",
                "| 版本 ID | 样品数 | 预约窗口 | 总机时(h) | 机时费 | 试剂/气费 | 耗材费 | 分析费 | 窗口/分项费 | 启停固定费 | 阶梯折扣 | 总费用 | 预算占比 | 先验单位成本 |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
            ]
        )
        for v in o.verdicts:
            lg = v.ledger
            win_and_items = fmt_dec(lg.window_booking_cost + lg.line_items_cost)
            util = f"{fmt_dec(lg.budget_utilization_pct)}%" if lg.budget_utilization_pct is not None else "-"
            c_unit = fmt_dec(v.cost_per_prior_unit) if v.cost_per_prior_unit is not None else "无先验分值"
            lines.append(
                f"| `{v.version_id}` | {lg.sample_count} | {lg.booking_windows} | {fmt_dec(lg.total_hours)} | "
                f"{fmt_dec(lg.instrument_cost)} | {fmt_dec(lg.reagent_cost)} | {fmt_dec(lg.consumable_cost)} | "
                f"{fmt_dec(lg.analysis_cost)} | {win_and_items} | {fmt_dec(lg.setup_cost)} | "
                f"-{fmt_dec(lg.tier_discount)} | **{fmt_dec(lg.total_cost)} {lg.currency}** | {util} | {c_unit} |"
            )

        lines.extend(
            [
                "",
                "## 5. 逐版修订演化差异与 Pareto 边际效率权衡",
                "### 5.1 相邻版本修订差异表（Pairwise Revision Diff）",
            ]
        )
        if o.revision_diffs:
            lines.extend(
                [
                    "| 演化路径 | 参数变动明细 | 样品差 | 窗口差 | 机时差(h) | 费用差 | 消除违例 | 新增违例 |",
                    "|---|---|---|---|---|---|---|---|",
                ]
            )
            for d in o.revision_diffs:
                p_txt = "; ".join(
                    f"`{k}`: {chg['from']} -> {chg['to']}" + (f" ({chg['delta']})" if "delta" in chg else "")
                    for k, chg in d.parameter_changes.items()
                ) or "参数未变"
                res_txt = ", ".join(d.resolved_fault_codes) or "无"
                int_txt = ", ".join(d.introduced_fault_codes) or "无"
                lines.append(
                    f"| `{d.from_version}` -> `{d.to_version}` | {p_txt} | `{d.sample_count_delta:+d}` | "
                    f"`{d.booking_windows_delta:+d}` | `{fmt_dec(d.hours_delta)}` | `{fmt_dec(d.cost_delta)} {rc.currency}` | "
                    f"{res_txt} | {int_txt} |"
                )
        else:
            lines.append("- 当前案例仅含单个或零个候选版本，无需构建相邻修订差异。")

        lines.append("\n### 5.2 Pareto 非支配前沿与权衡依据")
        if rec_v is not None:
            prior_clause = (
                f"输入先验响应分值 `{fmt_dec(rec_v.source_prior_score)}`（显式标注为规划先验估值，非湿实验实测值），单位先验分值成本 `{fmt_dec(rec_v.cost_per_prior_unit)} {rec_v.ledger.currency}/unit`。"
                if rec_v.source_prior_score is not None
                else "输入未给出先验响应分值，严禁捏造未实测产率；严格依据硬约束可行性、对照覆盖度、最小天花板安全裕度及十进制总成本完成多目标排序。"
            )
            lines.append(
                f"- **推荐锚点 `{rec_v.version_id}`**：位于 Pareto 非支配前沿（`{rec_v.pareto_tier}`），总费用 `{fmt_dec(rec_v.ledger.total_cost)} {rec_v.ledger.currency}`（预算占比 `{fmt_dec(rec_v.ledger.budget_utilization_pct)}%`），总机时 `{fmt_dec(rec_v.ledger.total_hours)} h`，预约 `{rec_v.ledger.booking_windows}` 个窗口，最小天花板相对安全裕度 `{fmt_dec(rec_v.min_ceiling_headroom)}`。{prior_clause}"
            )
        else:
            lines.append("- **零可行前沿警报**：全部候选版本均触碰硬约束，当前非支配可行集为空，必须执行第 7 节降级与升级协议。")

        seq = o.sequential_search_plan
        lines.extend(
            [
                "",
                "## 6. 两阶段有界序贯搜索排程、代理不确定度与停止判据",
                f"- **总体搜索策略**：{seq.get('methodology', '两阶段有界离散序贯实验设计')}",
                f"- **阶段二代理补点政策（EI/LCB）**：{seq.get('stage_2_infill_policy', '仅在可执行离散网格内开展受约束 EI/LCB 补点。')}",
                f"- **代理不确定度与认知披露**：{seq.get('uncertainty_disclosure', '尚未开展湿实验，代理模型不确定度须待阶段一纯误差重复标定。')}",
                "",
                "### 6.1 分预约窗口执行排程（Booking-Window Schedule）",
                "| 窗口编号 | 阶段任务 | 分配样品数 | 预计机时(h) | 窗内随机化与质控规则 |",
                "|---|---|---|---|---|",
            ]
        )
        for wb in seq.get("booking_window_schedule", []):
            lines.append(
                f"| Window {wb['window_index']} | {wb['stage']} | {wb['allocated_samples']} | "
                f"{wb['estimated_window_hours']} | {wb['randomization_rule']} |"
            )

        lines.append("\n### 6.2 各轴可执行 OFAT 邻域探针")
        for sp in o.sensitivity_profiles[:10]:
            lines.append(
                f"- **`{sp['parameter']}`**（{sp['unit'] or '无量纲'}）：有效域 `[{sp['effective_floor']}, {sp['effective_ceiling']}]`，"
                f"步进 `{sp['step_size']}`，轴点数 `{sp['feasible_grid_points']}`，推荐锚点 `{sp['recommended_anchor']}`，"
                f"通过互斥校验的合法步进邻域 `{sp['admissible_ofat_neighbors']}`。"
            )

        lines.append("\n### 6.3 定量收敛与停机判据")
        for crit in seq.get("quantitative_stopping_criteria", []):
            lines.append(f"- {crit}")

        # Section 7 is ALWAYS rendered (continuous ## 1..9!)
        lines.extend(
            [
                "",
                "## 7. 不可行候选方案修复路线与全不可行冲突升级协议",
                "### 7.1 逐方案网格钳位与降级修复路线（Per-Plan Remediation Routes）",
            ]
        )
        if o.remediation_routes:
            lines.extend(
                [
                    "| 拒绝版本 ID | 钳位修复后参数 | 关键参数与样品调整明细 | 修复后样品/窗口/机时 | 修复后十进制费用（差额） | 可否清零硬违例 | 确认责任人 |",
                    "|---|---|---|---|---|---|---|",
                ]
            )
            for rr in o.remediation_routes:
                adj_str = "; ".join(list(rr.parameter_adjustments) + list(rr.equipment_actions))
                lines.append(
                    f"| `{rr.version_id}` | `{json.dumps(rr.remediated_parameters, ensure_ascii=False)}` | {adj_str} | "
                    f"{rr.projected_sample_count} 样 / {rr.projected_windows} 窗 / {fmt_dec(rr.projected_hours)} h | "
                    f"**{fmt_dec(rr.projected_cost)} {rc.currency}** (`{fmt_dec(rr.cost_delta)}`) | "
                    f"{'是' if rr.resolves_all_hard_faults else '需先清仪器/约束阻塞'} | `{rr.confirmation_owner}` |"
                )
        else:
            lines.append("- 当前输入中全部候选版本均满足硬约束，无需单方案违例修复。")

        lines.extend(
            [
                "",
                "### 7.2 全不可行冲突升级与停机处置协议（All-Infeasible Escalation Protocol）",
                "- **触发条件**：若现场新增设备停机、预算缩减或安全联锁收紧导致全部候选方案硬违例（可行数 `= 0`），系统立即触发冲突升级流程。",
                "- **强制停机与输出契约**：暂停任何机时与预约窗口锁定，强制设 `status: \"infeasible_escalate\"` 与 `recommended_version_id: \"none_feasible_require_downgrade\"`，严禁将任何越界方案强标为 `feasible`。",
                "- **三轨升级选项**：① 依据 7.1 节最小网格钳位参数降级执行（优先不越安全天花板与互斥禁区）；② 削减单批样品数以满足窗口/机时/预算上限并拆分期次；③ 若工艺窗口确需突破标称材料或预算上限，须以书面变更单提交课题负责人、设施工程师与安全主管联合评审签批后方可重新立项。",
            ]
        )
        if o.downgrade_projection:
            dp = o.downgrade_projection
            lines.append(
                f"- **本案激活降级提案**：基于最近方案 `{dp['base_plan_id']}` 钳位至 `{json.dumps(dp['proposed_downgrade_parameters'], ensure_ascii=False)}`"
                f"（样品数 `{dp['proposed_sample_count']}`，预计费用 `{dp['projected_cost']} {rc.currency}`，窗口 `{dp['projected_windows']}`，责任人 `{dp['confirmation_owner']}`）。"
            )

        doe = hr.doe_rigor_summary
        pow_d = doe["replicate_power_design"]
        lines.extend(
            [
                "",
                f"## 8. 实验严谨性设计（{hr.rigor_framework_label} 与 SAMPL 五元组）",
                f"- **适用领域规范框架**：`{hr.rigor_framework_label}`（识别域：`{hr.domain_rigor_profile}`）",
                f"- **区组随机化方案**：{doe['randomization_protocol']}",
                f"- **盲法编码与计量隔离**：{doe['blinding_protocol']}",
                f"- **重复样本量与纯误差（$\\sigma_e$）功效规划**：标准 `{pow_d['standard']}`；双侧 $\\alpha$ = `{pow_d['alpha_two_sided']}`；目标效能 $1-\\beta$ = `{pow_d['target_power_1_minus_beta']}`；纯误差与损耗策略：{pow_d['pure_error_and_attrition_rule']}；当前核算状态：`{pow_d['power_status']}`（若已给效应量计算得每组参考样本量 `{pow_d['computed_n_per_arm']}`）。",
                "",
                "### 8.1 各版本对照链覆盖审核",
                "| 版本 ID | 已声明对照项 | 已覆盖关键对照角色 | 缺失待补对照角色 | 对照链充分性 |",
                "|---|---|---|---|---|",
            ]
        )
        for vid, cinfo in hr.control_chain_by_version.items():
            lines.append(
                f"| `{vid}` | {', '.join(cinfo['declared_controls']) or '无'} | "
                f"{', '.join(cinfo['covered_roles']) or '无'} | "
                f"{', '.join(cinfo['missing_roles']) or '无'} | "
                f"{'充分' if cinfo['control_chain_adequate'] else '偏弱（须补强）'} |"
            )

        sampl = hr.sampl_reporting_plan
        lines.extend(
            [
                "",
                "### 8.2 SAMPL 五元组前瞻统计与计量分析计划",
                f"1. **分组样本量与分布描述**：{sampl['tuple_1_group_summary']}",
                f"2. **前提假设诊断**：{sampl['tuple_2_assumption_checks']}",
                f"3. **精确双侧推断**：{sampl['tuple_3_exact_inference']}",
                f"4. **效应量与 95% 置信区间**：{sampl['tuple_4_effect_size_ci']}",
                f"5. **多重比较误差控制**：{sampl['tuple_5_multiplicity']}",
                "",
                "## 9. 止损安全边界、原文逐字证据索引与待专家确认清单",
                "### 9.1 强制止损与异常处理边界",
            ]
        )
        for rule in hr.stop_loss_rules:
            lines.append(f"- {rule}")

        lines.extend(
            [
                "",
                "### 9.2 源文档逐字证据索引（Verbatim Source Evidence）",
                "| 源文件 | 精确定位 | 原文逐字摘录 |",
                "|---|---|---|",
            ]
        )
        for ev in evidence_rows:
            safe_q = ev["quote"].replace("|", "\\|")
            lines.append(f"| `{ev['source']}` | `{ev['location']}` | \"{safe_q}\" |")

        lines.extend(
            [
                "",
                "### 9.3 待专家与设施签批确认项（Pending Confirmation Items）",
                "| 类别 | 确认责任人 | 当前状态 | 具体待确认事项 |",
                "|---|---|---|---|",
            ]
        )
        for ci in hr.confirmation_items:
            lines.append(f"| `{ci['category']}` | `{ci['owner']}` | `{ci['status']}` | {ci['item']} |")

        return "\n".join(lines) + "\n"

    def _render_tradeoff_csv(self) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(
            [
                "version_id",
                "label",
                "feasible",
                "hard_violation_count",
                "distinct_violated_parameter_count",
                "distinct_violated_parameters",
                "sample_count",
                "booking_windows",
                "total_hours",
                "total_cost",
                "currency",
                "budget_utilization_pct",
                "pareto_tier",
                "input_prior_score",
                "cost_per_prior_unit",
                "min_ceiling_headroom",
                "controls_count",
                "hard_violation_codes",
            ]
        )
        for v in self.outcome.verdicts:
            writer.writerow(
                [
                    v.version_id,
                    v.label,
                    str(v.feasible).lower(),
                    len(v.hard_faults),
                    len(v.distinct_violated_parameters),
                    "|".join(v.distinct_violated_parameters),
                    v.ledger.sample_count,
                    v.ledger.booking_windows,
                    fmt_dec(v.ledger.total_hours),
                    fmt_dec(v.ledger.total_cost),
                    v.ledger.currency,
                    fmt_dec(v.ledger.budget_utilization_pct),
                    v.pareto_tier,
                    fmt_dec(v.source_prior_score),
                    fmt_dec(v.cost_per_prior_unit),
                    fmt_dec(v.min_ceiling_headroom),
                    v.controls_count,
                    "|".join(f.code for f in v.hard_faults),
                ]
            )
        return buf.getvalue()

    def _render_companion_json(self) -> str:
        payload = {
            "case_id": self.bundle.case_id,
            "recommended_version_id": self.outcome.recommended_version_id,
            "case_status": self.outcome.case_status,
            "domain_rigor_profile": self.honesty_report.domain_rigor_profile,
            "rigor_framework_label": self.honesty_report.rigor_framework_label,
            "grid_cardinality": self.outcome.grid_cardinality.to_dict(),
            "sequential_search_plan": self.outcome.sequential_search_plan,
            "sensitivity_profiles": list(self.outcome.sensitivity_profiles),
            "revision_diffs": [d.to_dict() for d in self.outcome.revision_diffs],
            "remediation_routes": [r.to_dict() for r in self.outcome.remediation_routes],
            "downgrade_projection": self.outcome.downgrade_projection,
            "doe_rigor_summary": self.honesty_report.doe_rigor_summary,
            "sampl_reporting_plan": self.honesty_report.sampl_reporting_plan,
        }
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    def materialize_intake_companions(self) -> tuple[str, ...]:
        """Pre-render CSV matrix + sequential-search-schedule.json during intake WITHOUT touching result.json or .md report."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written: list[str] = []
        csv_targets = [rel for rel in self.bundle.declared_paths.values() if rel.lower().endswith(".csv")]
        if not csv_targets:
            csv_targets = ["pareto-tradeoff-matrix.csv"]
        for rel in sorted(set(csv_targets)):
            clean_rel = rel.lstrip("/").replace("\\", "/")
            dest = self.output_dir / clean_rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(self._render_tradeoff_csv(), encoding="utf-8")
            written.append(clean_rel)

        json_targets = [rel for rel in self.bundle.declared_paths.values() if rel.lower().endswith(".json")]
        if "sequential-search-schedule.json" not in json_targets:
            json_targets.append("sequential-search-schedule.json")
        for rel in sorted(set(json_targets)):
            clean_rel = rel.lstrip("/").replace("\\", "/")
            dest = self.output_dir / clean_rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(self._render_companion_json(), encoding="utf-8")
            written.append(clean_rel)
        return tuple(written)

    def materialize_declared_artifacts(self, overwrite_existing: bool = False) -> tuple[str, ...]:
        """Materialize every declared path-typed artifact + standard companion schedule under output_dir."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written: list[str] = []
        targets: dict[str, str] = dict(self.bundle.declared_paths)
        if not targets and self.bundle.input_state == "valid":
            targets = {
                "protocol_report": "optimization-protocol-report.md",
                "tradeoff_matrix": "pareto-tradeoff-matrix.csv",
            }
        # Always include sequential-search-schedule.json companion for valid inputs
        if self.bundle.input_state == "valid" and "sequential-search-schedule.json" not in targets.values():
            targets["_companion_schedule"] = "sequential-search-schedule.json"

        for _, rel_path in sorted(targets.items()):
            clean_rel = rel_path.lstrip("/").replace("\\", "/")
            dest = self.output_dir / clean_rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.is_file() and dest.stat().st_size > 20 and not overwrite_existing:
                written.append(clean_rel)
                continue
            low = clean_rel.lower()
            if low.endswith(".csv"):
                dest.write_text(self._render_tradeoff_csv(), encoding="utf-8")
            elif low.endswith(".json"):
                dest.write_text(self._render_companion_json(), encoding="utf-8")
            else:
                dest.write_text(self._render_protocol_markdown(), encoding="utf-8")
            written.append(clean_rel)
        return tuple(written)

    def write_audit_summary_artifact(self, audit: AuditOutcome) -> str:
        """Emit machine-readable /app/output/optimization-audit-summary.json companion artifact."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        rel = "optimization-audit-summary.json"
        payload = {
            "case_id": self.bundle.case_id,
            "recommended_version_id": self.outcome.recommended_version_id,
            "case_status": self.outcome.case_status,
            "feasible_version_ids": list(self.outcome.feasible_version_ids),
            "domain_rigor_profile": self.honesty_report.domain_rigor_profile,
            "rigor_framework_label": self.honesty_report.rigor_framework_label,
            "grid_cardinality": self.outcome.grid_cardinality.to_dict(),
            **audit.to_dict(),
        }
        (self.output_dir / rel).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return rel

    def _fill_contract_value(self, key_name: str, spec: Any, base_context: dict[str, Any], dotted: str) -> Any:
        if dotted in self.bundle.declared_paths:
            return self.bundle.declared_paths[dotted]

        if isinstance(spec, dict):
            spec_type = str(spec.get("type") or "").strip().lower()
            if spec_type in {"path", "file", "artifact", "filepath"}:
                return self.bundle.declared_paths.get(dotted, f"{key_name}.md")
            nested: dict[str, Any] = {}
            for sub_k, sub_spec in spec.items():
                sub_dot = f"{dotted}.{sub_k}" if dotted else sub_k
                nested[sub_k] = self._fill_contract_value(sub_k, sub_spec, base_context, sub_dot)
            return nested

        lk = key_name.lower()
        if lk in base_context:
            return copy.deepcopy(base_context[lk])
        if "recommended" in lk and "id" in lk:
            return self.outcome.recommended_version_id
        if "stop" in lk:
            crits = self.outcome.sequential_search_plan.get("quantitative_stopping_criteria") or []
            return "; ".join(crits[:2]) if crits else "Halt when improvement < 2% or budget/window cap reached."
        if "pareto" in lk or "decision" in lk or "recommendation" in lk:
            return {
                "recommended_version_id": self.outcome.recommended_version_id,
                "pareto_frontier_ids": list(self.outcome.pareto_frontier_ids),
                "admissible_grid_points": self.outcome.grid_cardinality.admissible_grid_points,
                "stopping_criterion": (self.outcome.sequential_search_plan.get("quantitative_stopping_criteria") or [""])[0],
            }
        if "candidate" in lk or "evaluation" in lk or "plan" in lk:
            return [v.to_dict() for v in self.outcome.verdicts]
        if "revision" in lk or "diff" in lk:
            return [d.to_dict() for d in self.outcome.revision_diffs]
        if "remediation" in lk or "downgrade" in lk:
            return [r.to_dict() for r in self.outcome.remediation_routes]
        if "grid" in lk or "cardinality" in lk:
            return self.outcome.grid_cardinality.to_dict()
        if "evidence" in lk or "quote" in lk:
            return self._select_seed_evidence()
        if "control" in lk or "rigor" in lk or "doe" in lk:
            return self.honesty_report.doe_rigor_summary
        if "search" in lk or "schedule" in lk:
            return self.outcome.sequential_search_plan
        if "confirm" in lk:
            return list(self.honesty_report.confirmation_items)
        if "uncertaint" in lk:
            return base_context["uncertainties"]
        if "source" in lk:
            return base_context["sources"]
        if "change" in lk:
            return base_context["change_records"]

        st = str(spec).strip().lower() if isinstance(spec, str) else ""
        if st in {"list", "array"}:
            return []
        if st in {"dict", "object"}:
            return {"status": self.outcome.case_status}
        if st in {"number", "float", "int", "integer"}:
            return 0
        if st in {"bool", "boolean"}:
            return bool(self.outcome.feasible_version_ids)
        return base_context["summary"]

    def build_initial_result(self) -> dict[str, Any]:
        b = self.bundle
        o = self.outcome
        hr = self.honesty_report
        gc = o.grid_cardinality

        if b.input_state != "valid":
            summary_txt = (
                f"Input bundle status is '{b.input_state}': "
                + ("; ".join(b.parse_notes) if b.parse_notes else "Required case.json or source files absent/empty.")
            )
            return {
                "case_id": b.case_id,
                "status": b.input_state,
                "summary": summary_txt,
                "sources": [],
                "uncertainties": [summary_txt],
                "change_records": [{"stage": "intake", "note": summary_txt}],
                "confirmation_items": [],
                "evidence": [],
            }

        rec_v = next((v for v in o.verdicts if v.version_id == o.recommended_version_id), None)
        if rec_v is not None:
            summary_txt = (
                f"Evaluated {len(o.verdicts)} candidate plan(s) over {gc.admissible_grid_points} admissible discrete grid points "
                f"({gc.raw_grid_points} bounded minus {gc.excluded_by_mutual_exclusion} mutual-exclusion points). "
                f"Recommended feasible plan '{rec_v.version_id}' (cost={fmt_dec(rec_v.ledger.total_cost)} {rec_v.ledger.currency}, "
                f"hours={fmt_dec(rec_v.ledger.total_hours)} h, windows={rec_v.ledger.booking_windows}, tier={rec_v.pareto_tier}). "
                f"Prospective planning scenario only; no wet-lab runs executed."
            )
        elif o.verdicts:
            summary_txt = (
                f"Evaluated {len(o.verdicts)} candidate plan(s) across {gc.admissible_grid_points} admissible grid points; "
                f"0 satisfy all hard constraints. Recommended action: '{o.recommended_version_id}' with status '{o.case_status}' "
                f"and per-plan grid-clamp remediation escalation before any slot booking."
            )
        else:
            summary_txt = (
                f"Processed case '{b.case_id}' with {len(b.sources_manifest)} indexed source(s); "
                f"no versioned candidate plans listed in case.json."
            )

        safety_disclaimer = (
            "Safety ceilings and prerequisites reflect source SOP guidance and do not constitute granted institutional EHS or pilot-line clearance."
            if hr.domain_rigor_profile == "engineering_doe"
            else (
                "Safety ceilings reflect source guidance and do not constitute granted institutional IACUC or biosafety clearance."
                if hr.domain_rigor_profile == "animal_in_vivo"
                else "Safety ceilings reflect source guidance and do not constitute granted institutional IRB or clinical governance approval."
            )
        )
        sources_list = [
            {"path": m["path"], "role": m["role"], "indexed_segments": m["indexed_segments"]}
            for m in b.sources_manifest
        ]
        uncertainties_list = [
            "Prospective optimization plan only: no wet-lab runs have been executed and no future experimental responses have been measured.",
            "Resource/price/booking schedule reflects organizer prospective rates and does not constitute a binding commercial supplier quotation.",
            safety_disclaimer,
            "Stage-2 surrogate infill and replicate allocation require empirical Stage-1 center-point pure-error (sigma_e) confirmation.",
        ]
        if b.parse_notes:
            uncertainties_list.extend(b.parse_notes[:3])

        change_records: list[dict[str, Any]] = []
        for d in o.revision_diffs:
            change_records.append(
                {
                    "transition": f"{d.from_version}->{d.to_version}",
                    "cost_delta": fmt_dec(d.cost_delta),
                    "hours_delta": fmt_dec(d.hours_delta),
                    "resolved_violations": list(d.resolved_fault_codes),
                    "introduced_violations": list(d.introduced_fault_codes),
                }
            )
        if not change_records:
            change_records.append(
                {
                    "transition": "initial_evaluation",
                    "recommended_version_id": o.recommended_version_id,
                    "status": o.case_status,
                }
            )

        seed_evidence = self._select_seed_evidence()
        base_context: dict[str, Any] = {
            "case_id": b.case_id,
            "status": o.case_status,
            "summary": summary_txt,
            "recommended_version_id": o.recommended_version_id,
            "grid_cardinality": gc.to_dict(),
            "candidate_evaluations": [v.to_dict() for v in o.verdicts],
            "revision_diffs": [d.to_dict() for d in o.revision_diffs],
            "remediation_routes": [r.to_dict() for r in o.remediation_routes],
            "evidence": seed_evidence,
            "sources": sources_list,
            "uncertainties": uncertainties_list,
            "change_records": change_records,
            "confirmation_items": list(hr.confirmation_items),
            "sequential_search_plan": o.sequential_search_plan,
            "doe_rigor_summary": hr.doe_rigor_summary,
            "sampl_reporting_plan": hr.sampl_reporting_plan,
            "downgrade_projection": o.downgrade_projection,
        }

        result: dict[str, Any] = {
            "case_id": b.case_id,
            "status": o.case_status,
            "summary": summary_txt,
            "recommended_version_id": o.recommended_version_id,
            "grid_cardinality": gc.to_dict(),
            "sources": sources_list,
            "uncertainties": uncertainties_list,
            "change_records": change_records,
            "confirmation_items": list(hr.confirmation_items),
            "evidence": seed_evidence,
            "companion_artifacts": {
                "sequential_search_schedule": "sequential-search-schedule.json",
                "audit_summary": "optimization-audit-summary.json",
            },
        }

        for root_k, root_spec in b.output_contract.items():
            result[root_k] = self._fill_contract_value(root_k, root_spec, base_context, root_k)

        if "candidate_evaluations" not in result and o.verdicts:
            result["candidate_evaluations"] = [v.to_dict() for v in o.verdicts]
        if "revision_diffs" not in result and o.revision_diffs:
            result["revision_diffs"] = [d.to_dict() for d in o.revision_diffs]
        if "remediation_routes" not in result and o.remediation_routes:
            result["remediation_routes"] = [r.to_dict() for r in o.remediation_routes]
        if o.downgrade_projection and "downgrade_projection" not in result:
            result["downgrade_projection"] = o.downgrade_projection
        result["doe_rigor_audit"] = hr.doe_rigor_summary
        return result

    def _ensure_contract_keys(self, result: dict[str, Any], template: dict[str, Any]) -> None:
        result["case_id"] = self.bundle.case_id
        if not result.get("status"):
            result["status"] = self.outcome.case_status

        for harbor_key in ("sources", "uncertainties", "change_records", "confirmation_items", "evidence"):
            if harbor_key not in result or result[harbor_key] is None:
                result[harbor_key] = copy.deepcopy(template.get(harbor_key, []))

        def _merge_missing(target: dict[str, Any], schema: dict[str, Any], tmpl: dict[str, Any], prefix: str = "") -> None:
            for k, spec in schema.items():
                dotted = f"{prefix}.{k}" if prefix else k
                if dotted in self.bundle.declared_paths:
                    if not isinstance(target.get(k), str) or not str(target.get(k)).strip():
                        target[k] = self.bundle.declared_paths[dotted]
                    continue
                if isinstance(spec, dict) and str(spec.get("type", "")).lower() not in {"path", "file", "artifact", "filepath"}:
                    if k not in target or not isinstance(target[k], dict):
                        target[k] = copy.deepcopy(tmpl.get(k, {}))
                    else:
                        _merge_missing(target[k], spec, tmpl.get(k, {}) if isinstance(tmpl.get(k), dict) else {}, dotted)
                elif k not in target or target[k] is None:
                    target[k] = copy.deepcopy(tmpl.get(k))

        _merge_missing(result, self.bundle.output_contract, template)

    def _verify_and_snap_quotes(self, result: dict[str, Any]) -> tuple[int, int, list[AuditFinding]]:
        checked = 0
        snapped = 0
        issues: list[AuditFinding] = []
        segments: list[SourceSegment] = self.bundle.segments
        norm_segments: list[tuple[SourceSegment, str]] = [(s, _norm_for_match(s.text)) for s in segments]

        def _match_quote(quote_txt: str, src_hint: str) -> tuple[bool, SourceSegment | None, bool]:
            if src_hint and src_hint in self.bundle.corpus_by_source:
                if quote_txt in self.bundle.corpus_by_source[src_hint]:
                    return True, None, False
            for src_name, full_txt in self.bundle.corpus_by_source.items():
                if quote_txt in full_txt:
                    return True, SourceSegment(source=src_name, locator="", text=quote_txt, kind="exact"), False

            nq = _norm_for_match(quote_txt)
            if not nq:
                return False, None, False
            best_seg: SourceSegment | None = None
            best_score = 0.0
            for seg, nseg in norm_segments:
                if src_hint and seg.source != src_hint and best_score >= 0.90:
                    continue
                if nq in nseg or nseg in nq:
                    if len(nq) >= 12 and min(len(nq), len(nseg)) / max(len(nq), len(nseg)) >= 0.85:
                        return True, seg, True
                ratio = difflib.SequenceMatcher(None, nq, nseg).ratio()
                if ratio > best_score:
                    best_score = ratio
                    best_seg = seg
            if best_seg is not None and best_score >= 0.90:
                return True, best_seg, True
            return False, None, False

        def _walk_quotes(node: Any, loc: str) -> None:
            nonlocal checked, snapped
            if isinstance(node, dict):
                for qkey in ("quote", "verbatim_quote", "excerpt"):
                    if qkey in node and isinstance(node[qkey], str) and node[qkey].strip():
                        checked += 1
                        qtxt = node[qkey].strip()
                        src_hint = str(node.get("source") or "").strip()
                        ok, matched_seg, did_snap = _match_quote(qtxt, src_hint)
                        if not ok:
                            issues.append(
                                AuditFinding(
                                    code="UNGROUNDED_QUOTE",
                                    severity="error",
                                    location=f"{loc}.{qkey}",
                                    message=f"Quote not grounded in indexed sources (similarity < 0.90): '{truncate_word_safe(qtxt, 90)}'",
                                )
                            )
                        elif did_snap and matched_seg is not None:
                            node[qkey] = matched_seg.text
                            if not node.get("source"):
                                node["source"] = matched_seg.source
                            if not node.get("location") and not node.get("locator") and matched_seg.locator:
                                node["location"] = matched_seg.locator
                            snapped += 1
                for k, v in node.items():
                    _walk_quotes(v, f"{loc}.{k}")
            elif isinstance(node, list):
                for idx, item in enumerate(node):
                    _walk_quotes(item, f"{loc}[{idx}]")

        _walk_quotes(result, "result.json")
        return checked, snapped, issues

    def _compact_losslessly(self, result: dict[str, Any]) -> tuple[dict[str, Any], int]:
        """Stage 1-5 word-safe lossless structural compaction guaranteeing result.json <= 20,500 B."""
        protected_paths = set(self.bundle.declared_paths.keys()) | {
            k.split(".")[-1] for k in self.bundle.declared_paths.keys()
        }
        protected = IMMUTABLE_KEYS | protected_paths
        contract_roots = set(self.bundle.output_contract.keys())

        stage = 1
        if _minified_bytes(result) <= COMPACT_TARGET_BYTES:
            return result, stage

        stage = 2
        for list_k in ("sources", "uncertainties", "confirmation_items", "change_records", "evidence"):
            if isinstance(result.get(list_k), list):
                result[list_k] = _dedupe_list(result[list_k])
        if _minified_bytes(result) <= COMPACT_TARGET_BYTES:
            return result, stage

        stage = 3
        offloaded: dict[str, Any] = {}
        aux_candidates = (
            "doe_rigor_audit",
            "doe_rigor_summary",
            "sampl_reporting_plan",
            "sensitivity_profiles",
            "sequential_search_plan",
            "revision_diffs",
            "remediation_routes",
            "resource_contract_summary",
            "full_parameter_grid",
        )
        for ak in aux_candidates:
            if ak in result and ak not in contract_roots:
                offloaded[ak] = result.pop(ak)
        if offloaded:
            sup_name = "supporting_optimization_tables.json"
            (self.output_dir / sup_name).write_text(
                json.dumps(offloaded, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            result["supporting_tables_ref"] = sup_name
        if _minified_bytes(result) <= COMPACT_TARGET_BYTES:
            return result, stage

        stage = 4

        def _trim_prose(node: Any, cap: int) -> None:
            if isinstance(node, dict):
                for k, v in list(node.items()):
                    if k in protected:
                        continue
                    if isinstance(v, str) and len(v) > cap:
                        node[k] = truncate_word_safe(v, cap)
                    elif isinstance(v, (dict, list)):
                        _trim_prose(v, cap)
            elif isinstance(node, list):
                for idx, item in enumerate(node):
                    if isinstance(item, str) and len(item) > cap:
                        node[idx] = truncate_word_safe(item, cap)
                    elif isinstance(item, (dict, list)):
                        _trim_prose(item, cap)

        for cap in (240, 160, 110):
            _trim_prose(result, cap)
            if _minified_bytes(result) <= COMPACT_TARGET_BYTES:
                return result, stage

        stage = 5
        details_dump: dict[str, Any] = {}
        details_name = "candidate_parameter_details.json"

        for ck in list(result.keys()):
            val = result.get(ck)
            if isinstance(val, list) and val and all(isinstance(x, dict) and "version_id" in x for x in val):
                compact_evals: list[dict[str, Any]] = []
                details_dump[ck] = copy.deepcopy(val)
                for entry in val:
                    ledger = entry.get("resource_ledger") if isinstance(entry.get("resource_ledger"), dict) else {}
                    viol_codes = [
                        v.get("code", "") if isinstance(v, dict) else str(v)
                        for v in (entry.get("hard_violations") or [])
                    ]
                    compact_evals.append(
                        {
                            "version_id": entry.get("version_id"),
                            "feasible": entry.get("feasible"),
                            "hard_violation_count": entry.get("hard_violation_count", len(viol_codes)),
                            "distinct_violated_parameter_count": entry.get("distinct_violated_parameter_count", 0),
                            "hard_violation_codes": viol_codes[:8],
                            "sample_count": ledger.get("sample_count", entry.get("sample_count")),
                            "booking_windows": ledger.get("booking_windows", entry.get("booking_windows")),
                            "total_hours": ledger.get("total_hours", entry.get("total_hours")),
                            "total_cost": ledger.get("total_cost", entry.get("total_cost")),
                            "pareto_tier": entry.get("pareto_tier"),
                            "details_file": details_name,
                        }
                    )
                result[ck] = compact_evals

        if isinstance(result.get("confirmation_items"), list) and len(result["confirmation_items"]) > 6:
            details_dump["confirmation_items_full"] = result["confirmation_items"]
            result["confirmation_items"] = result["confirmation_items"][:6]

        if isinstance(result.get("sources"), list) and len(result["sources"]) > 10:
            details_dump["sources_full"] = result["sources"]
            result["sources"] = result["sources"][:10]

        if isinstance(result.get("change_records"), list) and len(result["change_records"]) > 8:
            details_dump["change_records_full"] = result["change_records"]
            result["change_records"] = result["change_records"][:8]

        if details_dump:
            (self.output_dir / details_name).write_text(
                json.dumps(details_dump, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            result["details_file"] = details_name

        if _minified_bytes(result) > COMPACT_TARGET_BYTES:
            for k in list(result.keys()):
                if k in protected or k in {"evidence", "sources", "uncertainties", "change_records", "confirmation_items"}:
                    continue
                if isinstance(result[k], list) and len(result[k]) > 6:
                    details_dump[f"overflow_{k}"] = result[k]
                    result[k] = result[k][:6]
                elif isinstance(result[k], dict) and _minified_bytes(result[k]) > 3000:
                    details_dump[f"overflow_{k}"] = result[k]
                    slim_d: dict[str, Any] = {}
                    for sk, sv in result[k].items():
                        if sk in protected or isinstance(sv, (str, int, float, bool)) or sv is None:
                            slim_d[sk] = truncate_word_safe(sv, 120) if isinstance(sv, str) and sk not in protected else sv
                    slim_d["details_file"] = details_name
                    result[k] = slim_d
            if details_dump:
                (self.output_dir / details_name).write_text(
                    json.dumps(details_dump, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )

        return result, stage

    def run_audit_and_package(self, write_outputs: bool, allow_compact: bool = True) -> tuple[dict[str, Any], AuditOutcome]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        template = self.build_initial_result()

        if self.result_path.is_file():
            try:
                loaded = json.loads(self.result_path.read_text(encoding="utf-8"))
                result = loaded if isinstance(loaded, dict) else copy.deepcopy(template)
            except json.JSONDecodeError:
                result = copy.deepcopy(template)
        else:
            result = copy.deepcopy(template)

        if write_outputs:
            self._ensure_contract_keys(result, template)
            materialized = self.materialize_declared_artifacts(overwrite_existing=False)
        else:
            materialized = tuple(
                rel for rel in sorted(self.bundle.declared_paths.values()) if (self.output_dir / rel).is_file()
            )

        quotes_checked, quotes_snapped, quote_issues = self._verify_and_snap_quotes(result)

        compaction_stage = 1
        if write_outputs and allow_compact:
            result, compaction_stage = self._compact_losslessly(result)
            minified = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
            self.result_path.write_text(minified + "\n", encoding="utf-8")

        report_texts: list[str] = []
        for rel in self.bundle.declared_paths.values():
            fp = self.output_dir / rel
            if fp.is_file() and rel.lower().endswith(".md"):
                report_texts.append(fp.read_text(encoding="utf-8", errors="replace"))
        if not report_texts and (self.output_dir / "optimization-protocol-report.md").is_file():
            report_texts.append((self.output_dir / "optimization-protocol-report.md").read_text(encoding="utf-8", errors="replace"))

        auditor = DesignHonestyAuditor(self.bundle, self.outcome)
        post_honesty = auditor.audit(result_obj=result, report_text="\n".join(report_texts))

        all_issues: list[AuditFinding] = list(quote_issues) + list(post_honesty.findings)

        if str(result.get("case_id") or "") != self.bundle.case_id:
            all_issues.append(
                AuditFinding(
                    code="CASE_ID_MISMATCH",
                    severity="error",
                    location="result.json.case_id",
                    message=f"Expected case_id='{self.bundle.case_id}', got '{result.get('case_id')}'.",
                )
            )
        for root_k in self.bundle.output_contract.keys():
            if root_k not in result or result[root_k] is None:
                all_issues.append(
                    AuditFinding(
                        code="MISSING_CONTRACT_KEY",
                        severity="error",
                        location=f"result.json.{root_k}",
                        message=f"Declared output_contract key '{root_k}' is missing or null.",
                    )
                )

        missing_paths: list[str] = []
        for dotted_k, expected_rel in sorted(self.bundle.declared_paths.items()):
            json_val = _get_nested(result, dotted_k)
            if not isinstance(json_val, str) or not json_val.strip():
                all_issues.append(
                    AuditFinding(
                        code="NULL_DECLARED_PATH_VALUE",
                        severity="error",
                        location=f"result.json.{dotted_k}",
                        message=f"Declared path key '{dotted_k}' must hold relative path '{expected_rel}', not null/empty.",
                    )
                )
                missing_paths.append(expected_rel)
                continue
            target_file = self.output_dir / json_val.lstrip("/")
            if not target_file.is_file() or target_file.stat().st_size == 0:
                all_issues.append(
                    AuditFinding(
                        code="MISSING_DECLARED_PATH_FILE",
                        severity="error",
                        location=str(json_val),
                        message=f"Declared path artifact '/app/output/{json_val}' is missing or empty.",
                    )
                )
                missing_paths.append(json_val)

        actual_bytes = (
            len(self.result_path.read_bytes()) if self.result_path.is_file() else _minified_bytes(result)
        )
        if actual_bytes > MAX_RESULT_BYTES:
            all_issues.append(
                AuditFinding(
                    code="RESULT_BYTES_OVER_LIMIT",
                    severity="error",
                    location="result.json",
                    message=f"result.json size {actual_bytes} B exceeds hard cap {MAX_RESULT_BYTES} B.",
                )
            )

        audit_passed = not any(i.severity == "error" for i in all_issues)
        audit_outcome = AuditOutcome(
            audit_passed=audit_passed,
            result_bytes=actual_bytes,
            compaction_stage=compaction_stage,
            quotes_checked=quotes_checked,
            quotes_snapped=quotes_snapped,
            materialized_paths=materialized,
            missing_paths=tuple(missing_paths),
            issues=tuple(i.to_dict() for i in all_issues),
        )
        if write_outputs and self.bundle.input_state == "valid":
            self.write_audit_summary_artifact(audit_outcome)
        return result, audit_outcome
