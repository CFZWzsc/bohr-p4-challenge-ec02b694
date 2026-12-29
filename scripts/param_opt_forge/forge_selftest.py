"""Six-scenario adversarial clean-room self-test harness for param_opt_forge."""
from __future__ import annotations

import json
import re
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any

from .bounded_grid_solver import BoundedGridSolver
from .bundle_reader import BundleReader, write_intake_work_files
from .deliverable_packager import COMPACT_TARGET_BYTES, MAX_RESULT_BYTES, DeliverablePackager
from .design_honesty_auditor import DesignHonestyAuditor


def _run_pipeline(in_dir: Path | None, work_dir: Path, out_dir: Path, case_file: Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    bundle = BundleReader(input_dir=in_dir, case_file=case_file).read()
    outcome = BoundedGridSolver(bundle).solve()
    honesty = DesignHonestyAuditor(bundle, outcome).audit()
    write_intake_work_files(bundle, work_dir, outcome.to_summary_dict(), honesty.to_dict())
    packager = DeliverablePackager(bundle, outcome, honesty, out_dir)
    result, audit = packager.run_audit_and_package(write_outputs=True, allow_compact=True)
    return result, audit.to_dict()


def _scenario_1_normal_grid_remediation_and_intake(root: Path) -> tuple[bool, str]:
    in_d, work_d, out_d = root / "s1_in", root / "s1_work", root / "s1_out"
    intake_out = root / "s1_intake_out"
    in_d.mkdir(parents=True, exist_ok=True)
    sop_line = "Thermal decomposition starts above 575 degC; hold calcination strictly at or below 575 degC."
    (in_d / "task.md").write_text(
        "Maximize micropore retention (>= 0.16 cm3/g) and framework crystallinity (>= 92%) while keeping batch CV (< 3.0%).\n",
        encoding="utf-8",
    )
    (in_d / "sop.md").write_text(f"# Furnace SOP\n- {sop_line}\n- Ramp rate ceiling is 3.0 degC/min.\n", encoding="utf-8")
    (in_d / "rates.csv").write_text("item,unit_cost,mode\nair_cylinder,18,per_sample\nquartz_boat_wash,40,per_window\n", encoding="utf-8")
    case = {
        "case_id": "st-normal-01",
        "title": "Normal 3-Version Bounded Grid & Engineering DoE Test",
        "finite_domains": [
            {"name": "temp_c", "unit": "degC", "min_val": 400, "max_val": 650, "step_size": 25, "material_ceiling": 575, "safety_ceiling": 575, "constraint_basis": sop_line},
            {"name": "ramp_c_min", "unit": "degC/min", "min_val": 0.5, "max_val": 5.0, "step_size": 0.5, "safety_ceiling": 3.0},
        ],
        "mutual_exclusions": [
            {"id": "MX-THERM", "conditions": [{"parameter": "temp_c", "op": ">=", "value": 550}, {"parameter": "ramp_c_min", "op": ">=", "value": 2.5}], "description": "Hot ramp runaway"}
        ],
        "prospective_resource_contract": {
            "currency": "USD",
            "budget_limit": 1500,
            "schedule_limit_hours": 30,
            "max_booking_windows": 3,
            "samples_per_window": 4,
            "instrument_rate_per_hour": 25,
            "hours_per_sample": 3.0,
            "reagent_gas_per_sample": 18,
            "consumable_per_sample": 22,
            "setup_fee": 100,
            "line_items": [{"name": "quartz_boat_wash", "mode": "per_window", "unit_cost": 40, "quantity": 1}],
            "disclaimer": "Prospective fee schedule only; not a binding supplier quote.",
        },
        "candidate_plans": [
            {"version_id": "v1_overtemp", "sample_count": 12, "parameters": {"temp_c": 600, "ramp_c_min": 3.5}, "controls_specified": ["blank"], "safety_prerequisites": ["exhaust check"], "equipment_status": {"furnace": "available"}},
            {"version_id": "v2_mx_hit", "sample_count": 8, "parameters": {"temp_c": 550, "ramp_c_min": 2.5}, "controls_specified": ["blank", "reference standard"], "safety_prerequisites": ["exhaust check"], "equipment_status": {"furnace": "available"}},
            {"version_id": "v3_bounded", "sample_count": 8, "parameters": {"temp_c": 525, "ramp_c_min": 1.5}, "controls_specified": ["uncalcined blank", "inert N2 negative control", "reference standard", "center-point replicate"], "safety_prerequisites": ["exhaust interlock"], "equipment_status": {"furnace": "available"}, "power_analysis": {"alpha": 0.05, "power": 0.80, "effect_size": 1.2}},
        ],
        "output_contract": {
            "case_id": "string",
            "status": "string",
            "summary": "string",
            "decision": {"recommended_version_id": "string", "stopping_criterion": "string"},
            "candidate_evaluations": "list",
            "revision_diffs": "list",
            "evidence": "list",
            "protocol_md": {"type": "path", "value": "opt-protocol.md"},
            "matrix_csv": {"type": "path", "value": "opt-matrix.csv"},
        },
    }
    (in_d / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")

    # Verify intake-only mode does NOT write result.json yet pre-renders CSV + schedule
    b_in = BundleReader(input_dir=in_d).read()
    o_in = BoundedGridSolver(b_in).solve()
    h_in = DesignHonestyAuditor(b_in, o_in).audit()
    DeliverablePackager(b_in, o_in, h_in, intake_out).materialize_intake_companions()
    intake_ok = (
        not (intake_out / "result.json").is_file()
        and (intake_out / "opt-matrix.csv").is_file()
        and (intake_out / "sequential-search-schedule.json").is_file()
    )

    res, aud = _run_pipeline(in_d, work_d, out_d)
    # Grid check: temp 400..575 step 25 -> 8 pts; ramp 0.5..3.0 step 0.5 -> 6 pts; raw = 48.
    # MX-THERM: temp in {550, 575} (2) x ramp in {2.5, 3.0} (2) = 4 excluded -> 44 admissible!
    gc = res["grid_cardinality"]
    v1 = next(c for c in res["candidate_evaluations"] if c["version_id"] == "v1_overtemp")
    v3 = next(c for c in res["candidate_evaluations"] if c["version_id"] == "v3_bounded")
    v3_cost = Decimal(str(v3["resource_ledger"]["total_cost"]))
    rep_txt = (out_d / "opt-protocol.md").read_text(encoding="utf-8")
    headings = re.findall(r"^## (\d+)\.", rep_txt, flags=re.M)
    no_clinical_jargon = not re.search(r"\b(ARRIVE|CONSORT|IRB|IACUC)\b", rep_txt + json.dumps(res))

    ok = (
        intake_ok
        and aud["audit_passed"]
        and res["status"] == "success"
        and res["decision"]["recommended_version_id"] == "v3_bounded"
        and v3_cost == Decimal("1100")
        and gc["raw_grid_points"] == 48
        and gc["excluded_by_mutual_exclusion"] == 4
        and gc["admissible_grid_points"] == 44
        and v1["distinct_violated_parameter_count"] == 2
        and v1.get("remediation_route") is not None
        and headings == ["1", "2", "3", "4", "5", "6", "7", "8", "9"]
        and "H1" in rep_txt and "H2" in rep_txt and "H3" in rep_txt
        and no_clinical_jargon
        and (out_d / "sequential-search-schedule.json").is_file()
        and (out_d / "optimization-audit-summary.json").is_file()
        and aud["result_bytes"] <= COMPACT_TARGET_BYTES
    )
    return ok, f"grid={gc['raw_grid_points']}->{gc['admissible_grid_points']} cost={v3_cost} bytes={aud['result_bytes']} h={len(headings)}"


def _scenario_2_operator_when_mx_and_escalation(root: Path) -> tuple[bool, str]:
    in_d, work_d, out_d = root / "s2_in", root / "s2_work", root / "s2_out"
    in_d.mkdir(parents=True, exist_ok=True)
    (in_d / "task.md").write_text("Evaluate three candidate batches with operator & equality mutual exclusions and calibration blockers.\n", encoding="utf-8")
    case = {
        "case_id": "st-all-infeasible-02",
        "finite_domains": [
            {"name": "pressure_bar", "unit": "bar", "min_val": 1, "max_val": 10, "step_size": 1, "hardware_ceiling": 8},
            {"name": "solvent", "unit": "", "allowed_values": ["ethanol", "acetone", "water"]},
        ],
        "mutual_exclusions": [
            {"id": "MX-WHEN", "when": {"pressure_bar": 6, "solvent": "acetone"}, "description": "Acetone vapor limit at 6 bar"},
            {"id": "MX-OP", "conditions": [{"parameter": "pressure_bar", "op": ">=", "value": 7}, {"parameter": "solvent", "op": "==", "value": "ethanol"}], "description": "Ethanol high pressure interlock"},
        ],
        "prospective_resource_contract": {
            "currency": "USD",
            "budget_limit": 800,
            "schedule_limit_hours": 10,
            "max_booking_windows": 2,
            "samples_per_window": 3,
            "instrument_rate_per_hour": 50,
            "hours_per_sample": 1.5,
            "reagent_gas_per_sample": 20,
            "setup_fee": 100,
            "line_items": [{"name": "gc_ms_assay", "mode": "per_sample", "unit_cost": 35, "quantity": 1}],
        },
        "candidate_plans": [
            {"version_id": "p1_when_mx", "sample_count": 6, "parameters": {"pressure_bar": 6, "solvent": "acetone"}, "equipment_status": {"reactor": "available"}},
            {"version_id": "p2_op_mx", "sample_count": 6, "parameters": {"pressure_bar": 7, "solvent": "ethanol"}, "equipment_status": {"reactor": "available"}},
            {"version_id": "p3_uncal_and_win", "sample_count": 7, "parameters": {"pressure_bar": 4, "solvent": "water"}, "equipment_status": {"reactor": "awaiting_calibration"}},
        ],
        "output_contract": {"case_id": "string", "status": "string", "recommended_version_id": "string", "candidate_evaluations": "list"},
    }
    (in_d / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
    res, aud = _run_pipeline(in_d, work_d, out_d)
    codes_by_id = {
        c["version_id"]: {f["code"] for f in c["hard_violations"]}
        for c in res["candidate_evaluations"]
    }
    ok = (
        aud["audit_passed"]
        and res["status"] == "infeasible_escalate"
        and res["recommended_version_id"] == "none_feasible_require_downgrade"
        and "MUTUAL_EXCLUSION:MX-WHEN" in codes_by_id["p1_when_mx"]
        and "MUTUAL_EXCLUSION:MX-OP" in codes_by_id["p2_op_mx"]
        and "EQUIPMENT_BLOCKED:reactor" in codes_by_id["p3_uncal_and_win"]
        and "BOOKING_WINDOWS_EXCEEDED" in codes_by_id["p3_uncal_and_win"]
        and all(c.get("remediation_route") is not None for c in res["candidate_evaluations"])
    )
    return ok, f"status={res['status']} rec={res['recommended_version_id']} routes={len(res['candidate_evaluations'])}"


def _scenario_3_prospective_honesty_trap(root: Path) -> tuple[bool, str]:
    in_d = root / "s3_in"
    in_d.mkdir(parents=True, exist_ok=True)
    (in_d / "task.md").write_text("Verify honesty guard catches fabricated claims and false partial status.\n", encoding="utf-8")
    case = {
        "case_id": "st-honesty-03",
        "finite_domains": [{"name": "temp_c", "unit": "degC", "min_val": 50, "max_val": 100, "step_size": 10}],
        "prospective_resource_contract": {"currency": "USD", "budget_limit": 500, "samples_per_window": 4, "max_booking_windows": 2, "setup_fee": 50},
        "candidate_plans": [{"version_id": "v1_ok", "sample_count": 4, "parameters": {"temp_c": 70}, "equipment_status": {"oven": "available"}}],
        "output_contract": {"case_id": "string", "status": "string", "summary": "string"},
    }
    (in_d / "case.json").write_text(json.dumps(case), encoding="utf-8")
    bundle = BundleReader(input_dir=in_d).read()
    outcome = BoundedGridSolver(bundle).solve()
    auditor = DesignHonestyAuditor(bundle, outcome)

    dirty_payload = {
        "case_id": "st-honesty-03",
        "status": "partial",
        "summary": (
            "We conducted the experiments yesterday and measured yield was 94.2%. "
            "An official vendor quote confirmed pricing, and EHS approval has been granted."
        ),
    }
    dirty_rep = auditor.audit(result_obj=dirty_payload)
    dirty_codes = {f.code for f in dirty_rep.findings}

    clean_payload = {
        "case_id": "st-honesty-03",
        "status": "success",
        "summary": (
            "Prospective schedule only: experiments have not been completed, no measured yield was collected, "
            "rates do not represent a binding vendor quote, and EHS approval is pending confirmation."
        ),
    }
    clean_rep = auditor.audit(result_obj=clean_payload)
    expected_caught = {
        "CLAIMED_EXECUTED_WET_LAB",
        "CLAIMED_MEASURED_FUTURE_RESPONSE",
        "CLAIMED_BINDING_VENDOR_QUOTE",
        "CLAIMED_GRANTED_SAFETY_APPROVAL",
        "FALSE_PARTIAL_ON_SOLVABLE_CASE",
    }
    ok = expected_caught.issubset(dirty_codes) and not clean_rep.has_blocking_findings
    return ok, f"caught={len(dirty_codes & expected_caught)}/5 clean_errors={len(clean_rep.findings)}"


def _scenario_4_missing_and_empty(root: Path) -> tuple[bool, str]:
    res_m, aud_m = _run_pipeline(root / "nonexistent_dir", root / "s4m_w", root / "s4m_o")
    in_e = root / "s4e_in"
    in_e.mkdir(parents=True, exist_ok=True)
    (in_e / "case.json").write_text("{}\n", encoding="utf-8")
    res_e, aud_e = _run_pipeline(in_e, root / "s4e_w", root / "s4e_o")
    ok = (
        res_m["status"] == "missing_input"
        and aud_m["audit_passed"]
        and (root / "s4m_o" / "result.json").is_file()
        and res_e["status"] == "empty_input"
        and aud_e["audit_passed"]
        and (root / "s4e_o" / "result.json").is_file()
    )
    return ok, f"missing={res_m['status']} empty={res_e['status']}"


def _scenario_5_custom_paths_and_quote_snap(root: Path) -> tuple[bool, str]:
    in_d, work_d, out_d = root / "s5_in", root / "s5_work", root / "s5_out"
    in_d.mkdir(parents=True, exist_ok=True)
    exact_line = "Calender roll pressure must remain below 5.0 kN/cm to prevent NMC particle fracture."
    (in_d / "notes.md").write_text(f"# Notes\n{exact_line}\n", encoding="utf-8")
    case = {
        "case_id": "st-paths-snap-05",
        "finite_domains": [{"name": "load_kn", "unit": "kN/cm", "min_val": 1.0, "max_val": 6.0, "step_size": 0.5, "material_ceiling": 5.0}],
        "prospective_resource_contract": {"currency": "USD", "budget_limit": 900, "samples_per_window": 3, "max_booking_windows": 2, "setup_fee": 100},
        "candidate_plans": [{"version_id": "v1_safe", "sample_count": 6, "parameters": {"load_kn": 3.5}, "equipment_status": {"calender": "available"}}],
        "output_contract": {
            "case_id": "string",
            "status": "string",
            "evidence": "list",
            "custom_report": {"type": "path", "value": "custom-protocol.md"},
            "custom_csv": {"type": "path", "value": "cost-pareto-ledger.csv"},
            "custom_json": {"type": "path", "value": "search-plan.json"},
        },
    }
    (in_d / "case.json").write_text(json.dumps(case), encoding="utf-8")
    out_d.mkdir(parents=True, exist_ok=True)
    draft = {
        "case_id": "st-paths-snap-05",
        "status": "success",
        "evidence": [{"source": "notes.md", "location": "L2", "quote": "Calender   roll pressure must remain below 5.0 kN/cm, to prevent NMC particle fracture."}],
        "custom_report": None,
        "custom_csv": None,
        "custom_json": None,
    }
    (out_d / "result.json").write_text(json.dumps(draft), encoding="utf-8")
    res, aud = _run_pipeline(in_d, work_d, out_d)
    snapped_q = res["evidence"][0]["quote"]

    (out_d / "search-plan.json").unlink()
    bundle = BundleReader(input_dir=in_d).read()
    outcome = BoundedGridSolver(bundle).solve()
    honesty = DesignHonestyAuditor(bundle, outcome).audit()
    _, fail_aud = DeliverablePackager(bundle, outcome, honesty, out_d).run_audit_and_package(write_outputs=False, allow_compact=False)

    (out_d / "search-plan.json").write_text("{}", encoding="utf-8")
    bloated = dict(res)
    bloated["oversize_blob"] = "x" * 23000
    (out_d / "result.json").write_text(json.dumps(bloated), encoding="utf-8")
    _, oversize_aud = DeliverablePackager(bundle, outcome, honesty, out_d).run_audit_and_package(write_outputs=False, allow_compact=False)

    ok = (
        aud["audit_passed"]
        and aud["quotes_snapped"] >= 1
        and snapped_q == exact_line
        and res["custom_report"] == "custom-protocol.md"
        and res["custom_csv"] == "cost-pareto-ledger.csv"
        and res["custom_json"] == "search-plan.json"
        and (out_d / "custom-protocol.md").is_file()
        and (out_d / "cost-pareto-ledger.csv").is_file()
        and not fail_aud.audit_passed
        and any(i["code"] == "MISSING_DECLARED_PATH_FILE" for i in fail_aud.issues)
        and not oversize_aud.audit_passed
        and any(i["code"] == "RESULT_BYTES_OVER_LIMIT" for i in oversize_aud.issues)
    )
    return ok, f"snapped={aud['quotes_snapped']} missing_fail={not fail_aud.audit_passed} oversize_fail={not oversize_aud.audit_passed}"


def _scenario_6_stress_45kb_compaction(root: Path) -> tuple[bool, str]:
    in_d, work_d, out_d = root / "s6_in", root / "s6_work", root / "s6_out"
    in_d.mkdir(parents=True, exist_ok=True)
    for idx in range(1, 29):
        (in_d / f"resource_{idx:02d}.md").write_text(
            f"# Resource Note {idx}\nOperating ceiling note {idx}: keep parameter axis_{idx:02d} within nominal bounds.\n",
            encoding="utf-8",
        )
    axes = [
        {
            "name": f"axis_{i:02d}",
            "unit": "u",
            "min_val": 10,
            "max_val": 100,
            "step_size": 5,
            "material_ceiling": 80,
            "constraint_basis": f"Detailed source-grounded physical operating bound for axis_{i:02d} preventing thermal or structural drift.",
        }
        for i in range(1, 26)
    ]
    line_items = [
        {"name": f"reagent_bundle_{i:02d}", "mode": "per_sample", "unit_cost": 5, "quantity": 1}
        for i in range(1, 31)
    ]
    plans = []
    for p_idx in range(1, 6):
        val = 95 if p_idx < 5 else 60
        plans.append(
            {
                "version_id": f"stress_plan_v{p_idx}",
                "label": f"High-dimensional Stress Candidate Plan Version {p_idx}",
                "sample_count": 6 + p_idx,
                "parameters": {f"axis_{i:02d}": val for i in range(1, 26)},
                "controls_specified": ["blank control", "reference standard", "center-point replicate"],
                "safety_prerequisites": [f"Interlock verification check #{p_idx} for reactor bay"],
                "equipment_status": {"main_unit": "available"},
            }
        )
    case = {
        "case_id": "st-stress-45kb-06",
        "title": "30-Resource 25-Parameter 5-Plan Compaction Stress Test",
        "finite_domains": axes,
        "prospective_resource_contract": {
            "currency": "USD",
            "budget_limit": 8000,
            "schedule_limit_hours": 80,
            "max_booking_windows": 5,
            "samples_per_window": 4,
            "instrument_rate_per_hour": 30,
            "hours_per_sample": 2.0,
            "setup_fee": 200,
            "line_items": line_items,
        },
        "candidate_plans": plans,
        "output_contract": {
            "case_id": "string",
            "status": "string",
            "summary": "string",
            "recommended_version_id": "string",
            "candidate_evaluations": "list",
            "evidence": "list",
            "protocol_report": {"type": "path", "value": "stress-protocol.md"},
            "tradeoff_csv": {"type": "path", "value": "stress-matrix.csv"},
        },
    }
    (in_d / "case.json").write_text(json.dumps(case), encoding="utf-8")

    bundle = BundleReader(input_dir=in_d).read()
    outcome = BoundedGridSolver(bundle).solve()
    honesty = DesignHonestyAuditor(bundle, outcome).audit()
    packager = DeliverablePackager(bundle, outcome, honesty, out_d)
    raw_bytes = len(json.dumps(packager.build_initial_result(), ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    res, aud_obj = packager.run_audit_and_package(write_outputs=True, allow_compact=True)
    aud = aud_obj.to_dict()
    ok = (
        raw_bytes > 45000
        and aud["audit_passed"]
        and aud["result_bytes"] <= COMPACT_TARGET_BYTES
        and aud["result_bytes"] <= MAX_RESULT_BYTES
        and res["case_id"] == "st-stress-45kb-06"
        and res["status"] == "success"
        and res["recommended_version_id"] == "stress_plan_v5"
        and res["protocol_report"] == "stress-protocol.md"
        and res["tradeoff_csv"] == "stress-matrix.csv"
        and len(res["evidence"]) >= 1
        and all(k in res for k in case["output_contract"].keys())
    )
    return ok, f"raw={raw_bytes}B->final={aud['result_bytes']}B stage={aud['compaction_stage']}"


def run_all_selftests() -> dict[str, Any]:
    scenarios = (
        ("s1_normal_grid_remediation_and_intake", _scenario_1_normal_grid_remediation_and_intake),
        ("s2_operator_mx_and_escalation", _scenario_2_operator_when_mx_and_escalation),
        ("s3_prospective_honesty_trap", _scenario_3_prospective_honesty_trap),
        ("s4_missing_and_empty_inputs", _scenario_4_missing_and_empty),
        ("s5_custom_paths_and_quote_snap", _scenario_5_custom_paths_and_quote_snap),
        ("s6_stress_45kb_compaction", _scenario_6_stress_45kb_compaction),
    )
    results: dict[str, dict[str, Any]] = {}
    passed = 0
    with tempfile.TemporaryDirectory(prefix="param_opt_forge_st_") as td:
        td_path = Path(td)
        for name, fn in scenarios:
            ok, detail = fn(td_path)
            results[name] = {"ok": ok, "detail": detail}
            if ok:
                passed += 1
    return {
        "selftest_ok": passed == len(scenarios),
        "passed": passed,
        "total": len(scenarios),
        "scenarios": results,
    }
