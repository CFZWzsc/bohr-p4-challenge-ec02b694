"""ParamFrontierLab — clean-room bounded experimental parameter optimization library."""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

from .contract_writer import (
    RESULT_BYTE_BUDGET,
    compact_json_quote_safe,
    run_selftest_suite,
    synthesize_deterministic_result,
    verify_deliverables,
)
from .grid_domain_parser import CaseIntakeBundle, IntakeHealth, ingest_case_directory
from .pareto_ranking_core import (
    assign_pareto_layers,
    fit_ridge_surrogate,
    plan_exploration_exploitation,
    run_prepare_pipeline,
)
from .safety_bounds_check import (
    audit_candidate_plans,
    build_feasible_lattice,
    evaluate_linear_rule,
)

__all__ = [
    "RESULT_BYTE_BUDGET",
    "CaseIntakeBundle",
    "IntakeHealth",
    "assign_pareto_layers",
    "audit_candidate_plans",
    "build_feasible_lattice",
    "compact_json_quote_safe",
    "evaluate_linear_rule",
    "fit_ridge_surrogate",
    "ingest_case_directory",
    "plan_exploration_exploitation",
    "run_prepare_pipeline",
    "run_selftest_suite",
    "synthesize_deterministic_result",
    "verify_deliverables",
]
