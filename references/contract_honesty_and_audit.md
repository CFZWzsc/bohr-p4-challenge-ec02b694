# Reference 3 — Output Contract Binding, Compaction & Prospective Honesty

## 1. Exact `output_contract` Binding Rules

- Inspect `/input/case.json -> output_contract` verbatim (echoed in `/app/work/frontier_dossier.md`).
- Every top-level key declared in `output_contract` MUST appear in `/app/output/result.json` alongside `case_id`, `status`, `sources`, `uncertainties`, `confirmation_items`, and `change_records`.
- **Nested Object Specs**: When an `output_contract` entry defines nested keys (either directly as `{"recommended_version_id": "string", ...}` or via JSON-Schema `properties`/`required`), populate every nested key with substantive non-empty data.
- **Path-Typed Companion Deliverables**: Whenever an `output_contract` entry has `{"type": "path", "value": "<filename>"}`, verify that `/app/output/<filename>` exists and is non-empty before final verification.
- **Zero-Count Lists vs. Required Content**:
  - Only explicit zero-count diagnostic lists (`hard_violations`, `pending_gates`, `conflicts`, `errors`, `warnings`, `failed_checks`, `unapplied_constraints`) may legitimately be `[]` when zero issues occurred.
  - All domain summary lists (`plan_audit`, `candidate_evaluations`, `evidence`, `risks_and_fallbacks`, etc.) must be richly populated.

## 2. Quote-Preserving `22,528 B` (`22 KB`) Compaction Budget

`result.json` must remain `<= 22,528 bytes` (`22 KB`) to stay concise and machine-auditable without losing scientific fidelity:
1. Keep detailed prose, full derivation tables, and extended SOP discussion in `/app/output/optimization-protocol-report.md`, and keep structured numeric tables in CSV companions (`pareto-frontier-table.csv`, `observations-ledger.csv`).
2. If `result.json` exceeds `22,528 bytes`, `verify --autofix` runs a three-tier quote-safe compactor:
   - Tier 1: Compact JSON whitespace (`separators=(",", ":")`).
   - Tier 2: Trim overly long narrative commentary strings (`220 -> 150 -> 100 -> 64` chars) while **strictly protecting** `quote`, `verbatim_quote`, `excerpt`, `source`, `file`, `location`, `locator`, `case_id`, `status`, `version_id`, `plan_id`, `recommended_version_id`, `path`, `value`, `type`, `currency`, and `unit` from ever being truncated.
   - Tier 3: Cap secondary non-contract commentary arrays before touching any required contract field.

## 3. Verbatim Evidence Grounding

- Every item inside `evidence` (or any nested citation object) should pair `source` (relative filename in `/input`), `location` (e.g., `p.2`, `L14`, `row3`), and `quote` (exact substring from that source file).
- Copy quotes directly from the dossier's `Copy-Ready Verbatim Quotes` section or `/app/work/source_corpus.md`.
- `verify --autofix` verifies exact substring containment after whitespace normalization and auto-snaps minor punctuation/spacing discrepancies when `SequenceMatcher` similarity is `>= 0.90`. Fabricated quotes below `0.90` fail the gate immediately.

## 4. Prospective Epistemic Honesty Checklist

Optimization deliverables are **prospective planning documents** unless raw executed post-run measurements are explicitly supplied as historical observations. Never write affirmative claims asserting:
- That the recommended optimization batch has already been physically executed in the lab.
- That predicted surrogate or prior engineering responses were physically measured in future runs.
- That prospective organizer tariffs represent binding commercial supplier quotes.
- That EHS, biosafety, IRB, IACUC, or facility interlock approvals have already been granted.

Negated disclaimers (e.g., *"does not represent binding vendor quotes or granted EHS approval"*) are encouraged and recognized by the negation-aware verifier.

## 5. Three-State Degradation Contract

| Input Condition | Expected `status` | Exit Code | Behavior |
|---|---|---|---|
| Valid case with feasible plan(s) | `success` or `partial` | `0` | Full Pareto ranking, surrogate diagnostics, protocol report, verified `result.json` |
| Valid case where all plans breach hard rules | `infeasible_escalate` | `0` | `recommended_version_id = "none_feasible_require_downgrade"`, conflict witness + remediation |
| Missing `/input` or `case.json` | `missing_input` | `0` | Structured fallback `result.json` + diagnostic note; zero fabricated parameters |
| Empty `{}` or no parameter/plan content | `empty_input` / `insufficient_input` | `0` | Structured fallback `result.json` echoing any declared `output_contract` keys |
