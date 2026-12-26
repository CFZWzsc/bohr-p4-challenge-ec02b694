#!/usr/bin/env python3
"""Offline deterministic safe runner shim for three-state smoke tests and direct execution.

Supports both `--case <file> --output <result.json>` and `--input <dir> --output <dir>`.
Always writes valid <=22,528 B JSON, never prints host absolute paths, and always exits 0.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from exp_opt_engine.deliverable_gate import OptimizationOrchestrator  # noqa: E402


def _resolve_targets(raw_in: str, raw_out: str, raw_work: str | None) -> tuple[Path, Path, Path, Path]:
    in_path = Path(raw_in)
    out_raw = Path(raw_out)
    if out_raw.suffix.lower() == ".json":
        res_file = out_raw
        out_dir = out_raw.parent
    else:
        out_dir = out_raw
        res_file = out_raw / "result.json"
    work_dir = Path(raw_work) if raw_work else (out_dir.parent / "work")
    return in_path, work_dir, out_dir, res_file


def _emergency_write(res_file: Path, reason: str) -> None:
    res_file.parent.mkdir(parents=True, exist_ok=True)
    stub = {
        "case_id": None,
        "status": "insufficient_evidence",
        "summary": f"输入读取或执行受限（{reason}），已按降级协议输出空安全结构，未编造任何参数或成本。",
        "uncertainties": [reason],
        "confirmation_items": [{"category": "input_check", "item": "请核实输入路径及 case.json 格式。", "status": "pending_human_confirmation"}],
    }
    res_file.write_text(json.dumps(stub, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Safe offline entry for constrained parameter optimization")
    ap.add_argument("--case", "--input", dest="input_target", default="/input/case.json")
    ap.add_argument("--output", "--out", dest="output_target", default="/app/output/result.json")
    ap.add_argument("--work", dest="work_target", default=None)
    args, _ = ap.parse_known_args(argv)

    in_path, work_dir, out_dir, res_file = _resolve_targets(args.input_target, args.output_target, args.work_target)
    try:
        orch = OptimizationOrchestrator()
        report = orch.run_finalize(in_path, work_dir, out_dir, autofix=True, standalone_build=True)
        # If caller requested a custom json filename other than result.json, copy cleanly
        default_res = out_dir / "result.json"
        if res_file.name != "result.json" and default_res.is_file():
            res_file.write_bytes(default_res.read_bytes())
        sys.stdout.write(
            json.dumps(
                {
                    "ok": report.get("ok", True),
                    "case_id": report.get("case_id"),
                    "status": report.get("status"),
                    "result_json_bytes": report.get("result_json_bytes"),
                },
                ensure_ascii=False,
            )
            + "\n"
        )
    except Exception as exc:
        _emergency_write(res_file, f"{type(exc).__name__}: {exc}")
        sys.stdout.write(json.dumps({"ok": False, "status": "insufficient_evidence"}, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
