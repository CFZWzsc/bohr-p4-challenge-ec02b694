#!/usr/bin/env python3
"""Command-line entry driver for ParamFrontierLab (prepare, verify, oneshot, --selftest)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

sys.dont_write_bytecode = True

_PKG_ROOT = Path(__file__).resolve().parents[1]
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from param_frontier_lab import (  # noqa: E402
    run_prepare_pipeline,
    run_selftest_suite,
    synthesize_deterministic_result,
    verify_deliverables,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="frontier_lab_cli.py",
        description="ParamFrontierLab CLI: finite-domain Pareto optimization, LOOCV surrogate & 22 KB quote-safe contract verifier.",
    )
    parser.add_argument("--selftest", action="store_true", help="Run offline 10-trap self-test suite.")
    sub = parser.add_subparsers(dest="command")

    p_prep = sub.add_parser("prepare", help="Ingest sources, audit domains/plans, fit surrogate, emit dossier & companions.")
    p_prep.add_argument("--input", type=Path, required=True)
    p_prep.add_argument("--work", type=Path, required=True)
    p_prep.add_argument("--output", type=Path, default=None)

    p_ver = sub.add_parser("verify", help="Non-destructively verify report & result.json with <=22 KB quote-safe compaction.")
    p_ver.add_argument("--input", type=Path, required=True)
    p_ver.add_argument("--work", type=Path, required=True)
    p_ver.add_argument("--output", type=Path, required=True)
    p_ver.add_argument("--autofix", action="store_true")

    p_one = sub.add_parser("oneshot", help="Deterministic end-to-end prepare + synthesize + verify.")
    p_one.add_argument("--input", type=Path, required=True)
    p_one.add_argument("--work", type=Path, required=True)
    p_one.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    ns = build_parser().parse_args(list(sys.argv[1:] if argv is None else argv))

    if ns.selftest:
        report = run_selftest_suite(_PKG_ROOT)
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report["all_pass"] else 1

    match ns.command:
        case "prepare":
            snap = run_prepare_pipeline(ns.input, ns.work, ns.output)
            dossier = ns.work / "frontier_dossier.md"
            print(
                json.dumps(
                    {
                        "stage": "prepare",
                        "case_id": snap["case_id"],
                        "health": snap["health"],
                        "all_candidates_infeasible": snap["search_plan"].get("all_candidates_infeasible", False),
                        "feasible_lattice": f"{snap['lattice_audit']['feasible_count']}/{snap['lattice_audit']['evaluated_size']}",
                        "surrogate_status": snap["surrogate_summary"]["status"],
                        "candidates": [c["version_id"] for c in snap["proposal_audits"]],
                        "output_contract_keys": list(snap["output_contract"].keys()),
                        "prerendered": snap.get("prerendered_companions", []),
                        "dossier_path": str(dossier),
                        "dossier_bytes": dossier.stat().st_size if dossier.is_file() else 0,
                    },
                    ensure_ascii=False,
                )
            )
            return 0

        case "verify":
            audit, res = verify_deliverables(ns.input, ns.work, ns.output, autofix=bool(ns.autofix))
            qver = audit.get("quote_verification") or {}
            print(
                json.dumps(
                    {
                        "stage": "verify",
                        "case_id": audit.get("case_id", ""),
                        "status": res.get("status", audit.get("status", "unknown")),
                        "ok": audit.get("ok", False),
                        "all_infeasible_mode": audit.get("all_infeasible_mode", False),
                        "result_json_bytes": audit.get("result_json_bytes", 0),
                        "result_byte_budget": audit.get("result_byte_budget", 22528),
                        "arithmetic_mismatch": audit.get("arithmetic_mismatch", 0),
                        "contract_violations": audit.get("contract_violations", []),
                        "domain_violations": audit.get("domain_violations", []),
                        "epistemic_violations": audit.get("epistemic_violations", []),
                        "verified_quotes": f"{qver.get('verified_quotes', 0)}/{qver.get('total_quotes', 0)}",
                        "fail_reasons": audit.get("fail_reasons", []),
                        "next_step": (
                            "Verification passed. Stop tool calls and return a concise technical summary."
                            if audit.get("ok")
                            else "Resolve listed fail_reasons once and re-run verify --autofix."
                        ),
                    },
                    ensure_ascii=False,
                )
            )
            return 0

        case "oneshot":
            audit, res = synthesize_deterministic_result(ns.input, ns.work, ns.output)
            print(
                json.dumps(
                    {
                        "stage": "oneshot",
                        "case_id": res.get("case_id", ""),
                        "status": res.get("status", ""),
                        "ok": audit.get("ok", False),
                        "result_json_bytes": audit.get("result_json_bytes", 0),
                    },
                    ensure_ascii=False,
                )
            )
            return 0

        case _:
            build_parser().print_help()
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
