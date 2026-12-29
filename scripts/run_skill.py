#!/usr/bin/env python3
"""Thin CLI entrypoint for bounded-param-opt-contract-studio (param_opt_forge)."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import warnings
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
warnings.filterwarnings("ignore")

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from param_opt_forge.bounded_grid_solver import BoundedGridSolver  # noqa: E402
from param_opt_forge.bundle_reader import BundleReader, write_intake_work_files  # noqa: E402
from param_opt_forge.deliverable_packager import DeliverablePackager  # noqa: E402
from param_opt_forge.design_honesty_auditor import DesignHonestyAuditor  # noqa: E402
from param_opt_forge.forge_selftest import run_all_selftests  # noqa: E402

MAX_STDOUT_BYTES = 2000


def _emit_compact_json(payload: dict[str, Any]) -> None:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode("utf-8")) > MAX_STDOUT_BYTES:
        slim = {
            "ok": payload.get("ok"),
            "mode": payload.get("mode"),
            "case_id": payload.get("case_id"),
            "status": payload.get("status"),
            "recommended_version_id": payload.get("recommended_version_id"),
            "audit_passed": payload.get("audit_passed"),
            "result_bytes": payload.get("result_bytes"),
            "issue_count": payload.get("issue_count", 0),
        }
        raw = json.dumps(slim, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write(raw + "\n")


def _resolve_output_targets(output_arg: Path | None) -> tuple[Path, Path]:
    if output_arg is None:
        out_dir = Path("/app/output")
        return out_dir, out_dir / "result.json"
    if output_arg.suffix.lower() == ".json":
        return output_arg.parent, output_arg
    return output_arg, output_arg / "result.json"


def _execute_mode(
    mode: str,
    input_dir: Path | None,
    case_file: Path | None,
    work_dir: Path,
    output_arg: Path | None,
    autofix: bool = False,
) -> int:
    out_dir, result_path = _resolve_output_targets(output_arg)
    bundle = BundleReader(input_dir=input_dir, case_file=case_file).read()
    outcome = BoundedGridSolver(bundle).solve()
    honesty = DesignHonestyAuditor(bundle, outcome).audit()
    work_files = write_intake_work_files(
        bundle,
        work_dir,
        solver_summary=outcome.to_summary_dict(),
        honesty_summary=honesty.to_dict(),
    )
    packager = DeliverablePackager(bundle, outcome, honesty, out_dir, result_path=result_path)

    if mode == "intake":
        # Strictly pre-render CSV + sequential-search-schedule.json WITHOUT writing result.json or .md report
        companions = packager.materialize_intake_companions() if bundle.input_state == "valid" else ()
        gc = outcome.grid_cardinality
        _emit_compact_json(
            {
                "ok": True,
                "mode": "intake",
                "case_id": bundle.case_id,
                "input_state": bundle.input_state,
                "domain_rigor_profile": honesty.domain_rigor_profile,
                "sources_count": len(bundle.sources_manifest),
                "axes_count": len(bundle.axes),
                "plans_count": len(bundle.plans),
                "recommended_version_id": outcome.recommended_version_id,
                "grid_cardinality": {
                    "raw": gc.raw_grid_points,
                    "excluded": gc.excluded_by_mutual_exclusion,
                    "admissible": gc.admissible_grid_points,
                },
                "pre_rendered_companions": list(companions),
                "result_json_written": False,
                "brief": work_files["intake_brief_md"],
            }
        )
        return 0

    if mode == "audit" and not autofix:
        result, audit = packager.run_audit_and_package(write_outputs=False, allow_compact=False)
        _emit_compact_json(
            {
                "ok": audit.audit_passed,
                "mode": "audit",
                "case_id": bundle.case_id,
                "status": result.get("status"),
                "recommended_version_id": outcome.recommended_version_id,
                "audit_passed": audit.audit_passed,
                "result_bytes": audit.result_bytes,
                "missing_paths": list(audit.missing_paths),
                "issue_count": len(audit.issues),
                "issues": list(audit.issues)[:4],
            }
        )
        return 0 if audit.audit_passed else 2

    # oneshot, finalize, or audit --autofix
    effective_mode = "audit_autofix" if (mode == "audit" and autofix) else mode
    result, audit = packager.run_audit_and_package(write_outputs=True, allow_compact=True)
    _emit_compact_json(
        {
            "ok": audit.audit_passed,
            "mode": effective_mode,
            "case_id": bundle.case_id,
            "status": result.get("status"),
            "recommended_version_id": outcome.recommended_version_id,
            "feasible_count": len(outcome.feasible_version_ids),
            "domain_rigor_profile": honesty.domain_rigor_profile,
            "admissible_grid_points": outcome.grid_cardinality.admissible_grid_points,
            "audit_passed": audit.audit_passed,
            "result_bytes": audit.result_bytes,
            "compaction_stage": audit.compaction_stage,
            "quotes_snapped": audit.quotes_snapped,
            "materialized_paths": list(audit.materialized_paths),
            "issue_count": len(audit.issues),
            "issues": list(audit.issues)[:3],
        }
    )
    if bundle.input_state in {"missing_input", "empty_input"}:
        return 0
    return 0 if audit.audit_passed else 2


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Bounded parameter optimization studio CLI")
    ap.add_argument("command", nargs="?", choices=["intake", "audit", "finalize", "oneshot"], default=None)
    ap.add_argument("--selftest", action="store_true", help="Run 6-scenario adversarial self-test suite")
    ap.add_argument("--autofix", action="store_true", help="Enable non-destructive quote snap, path check & compaction during audit")
    ap.add_argument("--input", type=Path, default=None, help="Input directory containing case.json and materials")
    ap.add_argument("--case", type=Path, default=None, help="Explicit path to case.json")
    ap.add_argument("--work", type=Path, default=None, help="Scratch/work directory for intake artifacts")
    ap.add_argument("--output", type=Path, default=None, help="Output directory or result.json path")
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)

    if args.selftest:
        report = run_all_selftests()
        _emit_compact_json({"ok": report["selftest_ok"], "mode": "selftest", **report})
        return 0 if report["selftest_ok"] else 1

    mode = args.command or "oneshot"
    if args.work is not None:
        work_dir = args.work
    elif Path("/app/work").parent.is_dir():
        work_dir = Path("/app/work")
    else:
        work_dir = Path(tempfile.gettempdir()) / "param_opt_forge_work"
    return _execute_mode(
        mode=mode,
        input_dir=args.input,
        case_file=args.case,
        work_dir=work_dir,
        output_arg=args.output,
        autofix=bool(args.autofix),
    )


if __name__ == "__main__":
    raise SystemExit(main())
