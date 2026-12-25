#!/usr/bin/env python3
"""Safe offline entry wrapper for three-state smoke tests and deterministic Harbor fallback."""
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

from param_frontier_lab import synthesize_deterministic_result  # noqa: E402


def _parse_flags(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="run_skill_safe.py",
        description="Three-state resilient entry for ParamFrontierLab; always writes valid result.json and exits 0.",
    )
    parser.add_argument("--case", type=Path, default=None, help="Path to case.json or case directory.")
    parser.add_argument("--input", type=Path, default=None, help="Case directory path (alias for --case).")
    parser.add_argument("--output", "--out", dest="output", type=Path, default=Path("/app/output/result.json"))
    parser.add_argument("--work", type=Path, default=None, help="Scratch directory.")
    ns, _ = parser.parse_known_args(list(argv))
    return ns


def _emergency_write(target: Path, reason: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "case_id": "fallback-case",
        "status": "failed",
        "summary": f"Emergency safe fallback triggered: {reason}",
        "sources": [],
        "uncertainties": [reason],
        "confirmation_items": ["Inspect input JSON syntax and file permissions."],
        "change_records": ["Emitted by run_skill_safe emergency handler."],
    }
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    ns = _parse_flags(sys.argv[1:] if argv is None else argv)
    raw_out = Path(ns.output)
    if raw_out.suffix.lower() == ".json":
        result_file = raw_out
        out_dir = raw_out.parent
    else:
        out_dir = raw_out
        result_file = out_dir / "result.json"

    work_dir = Path(ns.work) if ns.work is not None else (out_dir.parent / "work")
    source_target = ns.case if ns.case is not None else (ns.input if ns.input is not None else Path("/input/case.json"))

    try:
        audit, res = synthesize_deterministic_result(source_target, work_dir, out_dir, result_path=result_file)
        print(
            json.dumps(
                {
                    "wrapper": "run_skill_safe",
                    "result_path": str(result_file),
                    "case_id": res.get("case_id"),
                    "status": res.get("status"),
                    "ok": audit.get("ok"),
                    "bytes": result_file.stat().st_size if result_file.is_file() else 0,
                },
                ensure_ascii=False,
            )
        )
    except Exception as exc:
        _emergency_write(result_file, f"{type(exc).__name__}: {exc}")
        print(json.dumps({"wrapper": "run_skill_safe", "status": "failed", "error": str(exc)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
