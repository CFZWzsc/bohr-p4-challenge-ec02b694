#!/usr/bin/env python3
"""Command-line entry for the clean-room constrained experimental parameter optimizer.

Subcommands:
  inspect  --input /input --work /app/work --output /app/output
  finalize --input /input --work /app/work --output /app/output --autofix
  selftest
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile
from typing import Any

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from exp_opt_engine.deliverable_gate import MAX_RESULT_BYTES, OptimizationOrchestrator  # noqa: E402


def _emit_json(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _run_selftest() -> int:
    orch = OptimizationOrchestrator()
    checks: list[tuple[str, bool, str]] = []
    sample_dir = PKG_ROOT / "samples" / "perovskite_anneal_opt"

    with tempfile.TemporaryDirectory(prefix="opt_selftest_") as td:
        base = Path(td)

        # T1: Perovskite 3-plan + observations + Turn-1 non-prewrite + Pareto + finalize
        if sample_dir.is_dir():
            w1, o1 = base / "t1_work", base / "t1_out"
            r_ins = orch.run_inspect(sample_dir, w1, o1)
            no_prewrite = not (o1 / "result.json").exists()
            r_fin = orch.run_finalize(sample_dir, w1, o1, autofix=True, standalone_build=True)
            res1 = json.loads((o1 / "result.json").read_text(encoding="utf-8"))
            ok1 = (
                r_ins["ok"]
                and no_prewrite
                and r_fin["ok"]
                and res1.get("status") == "answered"
                and res1.get("pareto_recommendation", {}).get("recommended_version_id") == "plan_v3_pareto_balanced"
                and r_fin["result_json_bytes"] <= MAX_RESULT_BYTES
            )
            checks.append(("T1_perovskite_pareto_and_no_prewrite", ok1, f"status={res1.get('status')} bytes={r_fin['result_json_bytes']}"))
        else:
            checks.append(("T1_perovskite_pareto_and_no_prewrite", False, "sample_dir_missing"))

        # T2: Classic grid + observations without candidate_plans
        d2, w2, o2 = base / "t2_in", base / "t2_work", base / "t2_out"
        d2.mkdir(parents=True)
        (d2 / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "selftest-classic-grid",
                    "parameters": [
                        {"name": "temp_c", "min": 40, "max": 60, "step": 5, "unit": "C"},
                        {"name": "time_min", "min": 10, "max": 30, "step": 10, "unit": "min"},
                    ],
                    "objectives": [{"name": "conversion_pct", "direction": "maximize", "unit": "%"}],
                    "observations": [
                        {"temp_c": 40, "time_min": 10, "conversion_pct": 52.0},
                        {"temp_c": 45, "time_min": 20, "conversion_pct": 63.4},
                        {"temp_c": 50, "time_min": 10, "conversion_pct": 61.1},
                        {"temp_c": 55, "time_min": 20, "conversion_pct": 74.2},
                        {"temp_c": 60, "time_min": 30, "conversion_pct": 85.0},
                        {"temp_c": 50, "time_min": 30, "conversion_pct": 76.5},
                    ],
                    "budget": {"cost_per_run": 40, "limit": 600, "max_runs": 10},
                    "output_contract": {"case_id": "string", "status": "string", "recommendation": "object", "budget": "object"},
                }
            ),
            encoding="utf-8",
        )
        r2 = orch.run_finalize(d2, w2, o2, autofix=True, standalone_build=True)
        res2 = json.loads((o2 / "result.json").read_text(encoding="utf-8"))
        ok2 = (
            r2["ok"]
            and res2.get("status") == "answered"
            and res2.get("surrogate_and_uncertainty", {}).get("status") == "fitted"
            and res2.get("budget", {}).get("within_budget") is True
        )
        checks.append(("T2_classic_grid_surrogate_and_budget", ok2, f"surr={res2.get('surrogate_and_uncertainty', {}).get('status')}"))

        # T3: All-infeasible 3-plan conflict escalation
        d3, w3, o3 = base / "t3_in", base / "t3_work", base / "t3_out"
        d3.mkdir(parents=True)
        (d3 / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "selftest-all-infeasible",
                    "finite_domains": [
                        {"name": "temp_c", "min_val": 60, "max_val": 120, "step_size": 10, "safety_ceiling": 100},
                        {"name": "pressure_bar", "min_val": 1, "max_val": 5, "step_size": 1},
                    ],
                    "mutual_exclusions": [
                        {
                            "id": "MX-HI-TP",
                            "description": "temp>=90 and pressure>=4 triggers seal failure",
                            "conditions": [
                                {"parameter": "temp_c", "op": ">=", "value": 90},
                                {"parameter": "pressure_bar", "op": ">=", "value": 4},
                            ],
                        }
                    ],
                    "prospective_resource_contract": {
                        "currency": "USD",
                        "budget_limit": 500,
                        "cost_per_run": 100,
                        "max_booking_windows": 2,
                        "samples_per_window": 2,
                    },
                    "candidate_plans": [
                        {"version_id": "v1", "sample_count": 3, "parameters": {"temp_c": 110, "pressure_bar": 2}, "expected_response_score": 90},
                        {"version_id": "v2", "sample_count": 3, "parameters": {"temp_c": 90, "pressure_bar": 4}, "expected_response_score": 88},
                        {"version_id": "v3", "sample_count": 6, "parameters": {"temp_c": 80, "pressure_bar": 2}, "expected_response_score": 82},
                    ],
                    "output_contract": {"case_id": "string", "status": "string", "pareto_recommendation": "object", "risks_and_escalation": "object"},
                }
            ),
            encoding="utf-8",
        )
        r3 = orch.run_finalize(d3, w3, o3, autofix=True, standalone_build=True)
        res3 = json.loads((o3 / "result.json").read_text(encoding="utf-8"))
        ok3 = (
            r3["ok"]
            and res3.get("pareto_recommendation", {}).get("recommended_version_id") == "none_feasible_require_downgrade"
            and bool(res3.get("risks_and_escalation", {}).get("all_infeasible_escalation"))
        )
        checks.append(("T3_all_infeasible_conflict_escalation", ok3, f"rec={res3.get('pareto_recommendation', {}).get('recommended_version_id')}"))

        # T4: Empty feasible grid intersection
        d4, w4, o4 = base / "t4_in", base / "t4_work", base / "t4_out"
        d4.mkdir(parents=True)
        (d4 / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "selftest-empty-intersection",
                    "finite_domains": [{"name": "temp_c", "min_val": 110, "max_val": 140, "step_size": 10, "material_ceiling": 95}],
                    "output_contract": {"case_id": "string", "status": "string", "feasible_space": "object"},
                }
            ),
            encoding="utf-8",
        )
        r4 = orch.run_finalize(d4, w4, o4, autofix=True, standalone_build=True)
        res4 = json.loads((o4 / "result.json").read_text(encoding="utf-8"))
        ok4 = r4["ok"] and res4.get("feasible_space", {}).get("feasible_grid_count") == 0
        checks.append(("T4_empty_domain_intersection", ok4, f"feasible={res4.get('feasible_space', {}).get('feasible_grid_count')}"))

        # T5: Missing and empty inputs
        r5m = orch.run_finalize(base / "no_such_dir", base / "t5m_w", base / "t5m_o", autofix=True, standalone_build=True)
        d5e = base / "t5e_in"
        d5e.mkdir(parents=True)
        (d5e / "case.json").write_text("{}\n", encoding="utf-8")
        r5e = orch.run_finalize(d5e, base / "t5e_w", base / "t5e_o", autofix=True, standalone_build=True)
        ok5 = (
            (base / "t5m_o" / "result.json").is_file()
            and (base / "t5e_o" / "result.json").is_file()
            and r5m["status"] == "insufficient_evidence"
            and r5e["status"] == "insufficient_evidence"
        )
        checks.append(("T5_missing_and_empty_graceful", ok5, f"missing={r5m['status']} empty={r5e['status']}"))

        # T6: >22,528 B quote-safe compaction preserving verbatim quotes and answered status
        w6, o6 = base / "t6_w", base / "t6_o"
        o6.mkdir(parents=True)
        verbatim = "Material ceiling 125 degC prevents organic cation volatilization in perovskite films."
        oversized = {
            "case_id": "selftest-classic-grid",
            "status": "answered",
            "summary": "详细说明：" + ("参数权衡依据与实验误差边界。" * 1200),
            "recommendation": {"basis": "长说明：" + ("可行域内最优候选点与灵敏度分析。" * 1200)},
            "budget": {"within_budget": True, "arithmetic": "planned_cost = 6 * 40 = 240"},
            "evidence": [{"source": "sop.md", "location": "L12", "quote": verbatim}],
        }
        (o6 / "result.json").write_text(json.dumps(oversized, ensure_ascii=False, indent=2), encoding="utf-8")
        r6 = orch.run_finalize(d2, w6, o6, autofix=True, standalone_build=False)
        res6 = json.loads((o6 / "result.json").read_text(encoding="utf-8"))
        ok6 = (
            r6["ok"]
            and r6["result_json_bytes"] <= MAX_RESULT_BYTES
            and res6.get("status") == "answered"
            and res6["evidence"][0]["quote"] == verbatim
        )
        checks.append(("T6_22kb_quote_safe_compaction", ok6, f"bytes={r6['result_json_bytes']} stage={r6['compaction_stage']}"))

        # T7: Native status enum preservation
        d7, w7, o7 = base / "t7_in", base / "t7_work", base / "t7_out"
        d7.mkdir(parents=True)
        (d7 / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "selftest-native-enum",
                    "parameters": [{"name": "x", "min": 1, "max": 5, "step": 1}],
                    "output_contract": {"case_id": "string", "status": "success | partial | insufficient_input"},
                }
            ),
            encoding="utf-8",
        )
        r7 = orch.run_finalize(d7, w7, o7, autofix=True, standalone_build=True)
        ok7 = r7["ok"] and r7["status"] == "success"
        checks.append(("T7_native_status_enum_preserved", ok7, f"status={r7['status']}"))

        # T8: Extrapolation detection & missing cost_per_run honesty
        d8, w8, o8 = base / "t8_in", base / "t8_work", base / "t8_out"
        d8.mkdir(parents=True)
        (d8 / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "selftest-extrapolation-nocost",
                    "parameters": [{"name": "temp_c", "min": 20, "max": 80, "step": 10}],
                    "objectives": [{"name": "yield_pct", "direction": "maximize"}],
                    "observations": [
                        {"temp_c": 20, "yield_pct": 30.0},
                        {"temp_c": 30, "yield_pct": 42.0},
                        {"temp_c": 40, "yield_pct": 54.0},
                        {"temp_c": 50, "yield_pct": 66.0},
                    ],
                    "budget": {"limit": 1000, "max_runs": 6},
                    "output_contract": {"case_id": "string", "status": "string", "recommendation": "object", "budget": "object"},
                }
            ),
            encoding="utf-8",
        )
        r8 = orch.run_finalize(d8, w8, o8, autofix=True, standalone_build=True)
        res8 = json.loads((o8 / "result.json").read_text(encoding="utf-8"))
        lat8 = res8.get("recommendation", {}).get("lattice_recommendation", {})
        ok8 = r8["ok"] and (lat8.get("in_observed_hull") is False) and (res8.get("budget", {}).get("within_budget") is None)
        checks.append(("T8_extrapolation_and_missing_cost_honesty", ok8, f"in_hull={lat8.get('in_observed_hull')} budget={res8.get('budget', {}).get('within_budget')}"))

    passed = sum(1 for _, ok, _ in checks if ok)
    report = {
        "selftest_ok": passed == len(checks),
        "passed": passed,
        "total": len(checks),
        "checks": [{"name": n, "passed": ok, "detail": d} for n, ok, d in checks],
    }
    _emit_json(report)
    return 0 if passed == len(checks) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Constrained experimental parameter optimization CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Parse inputs, precompute grids/Pareto/surrogate, emit work dossier (never pre-writes result.json)")
    p_ins.add_argument("--input", "--case", dest="input_path", default="/input")
    p_ins.add_argument("--work", default="/app/work")
    p_ins.add_argument("--output", "--out", dest="output_path", default="/app/output")

    p_fin = sub.add_parser("finalize", help="Non-blocking contract completion, audit, and <=22,528 B quote-safe compaction")
    p_fin.add_argument("--input", "--case", dest="input_path", default="/input")
    p_fin.add_argument("--work", default="/app/work")
    p_fin.add_argument("--output", "--out", dest="output_path", default="/app/output")
    p_fin.add_argument("--autofix", action="store_true")
    p_fin.add_argument("--standalone", action="store_true")

    sub.add_parser("selftest", help="Run isolated 8-case verification suite")

    args = parser.parse_args(argv)
    orch = OptimizationOrchestrator()

    match args.cmd:
        case "selftest":
            return _run_selftest()
        case "inspect":
            try:
                out_dir = Path(args.output_path)
                if out_dir.suffix.lower() == ".json":
                    out_dir = out_dir.parent
                rep = orch.run_inspect(Path(args.input_path), Path(args.work), out_dir)
                _emit_json(rep)
            except Exception as exc:
                _emit_json({"phase": "inspect", "ok": False, "error": f"{type(exc).__name__}: {exc}"})
            return 0
        case "finalize":
            try:
                out_dir = Path(args.output_path)
                if out_dir.suffix.lower() == ".json":
                    out_dir = out_dir.parent
                rep = orch.run_finalize(
                    Path(args.input_path),
                    Path(args.work),
                    out_dir,
                    autofix=bool(args.autofix),
                    standalone_build=bool(args.standalone),
                )
                _emit_json(rep)
            except Exception as exc:
                _emit_json({"phase": "finalize", "ok": False, "error": f"{type(exc).__name__}: {exc}"})
            return 0
        case _:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
