---
name: param-frontier-lab
description: Constrained experimental parameter optimization workflow for finite parameter domains, equipment and safety envelopes, coupled inequalities, multi-objective Pareto cost-response trade-offs, surrogate uncertainty bounds, and sequential search planning. Use when given case.json, task briefs, lab SOPs, historical pilot trials, or prospective resource/booking contracts to audit versioned recipes and recommend bounded, verifiable next experiments.
---

# ParamFrontierLab — Bounded Experimental Parameter Optimization

## 1. Activation Scope & Non-Triggers

**Trigger this workflow when the task supplies:**
- Finite or discretizable experimental parameter axes (`min/max/step` or explicit levels, with units and provenance).
- Physical, material, hardware, coupled-inequality, or mutual-exclusion operating ceilings.
- Prospective resource, pricing, throughput, or booking-window constraints and/or versioned candidate recipes (`3` or more plans).
- Optional historical trial records (`observations` or CSV/TSV logs) for surrogate modeling and next-batch acquisition design.

**Do NOT use this workflow for:**
- Pure literature summarization, manuscript editing, or open-ended molecule/formulation invention without numeric bounds.
- Unbounded continuous theoretical derivations where no equipment limits, cost schedule, or decision criteria exist.
- Fabricating missing safety limits, vendor quotes, wet-lab measurements, or ethics/EHS clearances.

## 2. Progressive-Disclosure Reference Map

Load reference modules **only on demand** when the active case requires deeper detail; do not read Python source code under `param_frontier_lab/` or `bin/`:
- `references/pareto_domains_and_surrogates.md` — Finite lattice slicing, coupled inequality rules, Ridge/OLS LOOCV surrogate uncertainty, Pareto front layering, and exploration-vs-exploitation acquisition rules.
- `references/budget_safety_and_escalation.md` — Exact `Decimal` cost & booking-window arithmetic, safety/control gates, and the all-infeasible conflict-witness escalation protocol.
- `references/contract_honesty_and_audit.md` — Exact `output_contract` key binding, `22,528 B` (`22 KB`) quote-preserving compaction, verbatim citation alignment, and prospective epistemic rules.

## 3. Standard Four-Stage Execution Pipeline

Execute strictly in `/app/work` and place all final deliverables in `/app/output`. **Strict Tool Discipline**: Do NOT run `list_dir`, `ls`, `cat`, `tail`, `wc`, `stat`, or ad-hoc `python3 -c` scripts, and do NOT read `SUBMISSION.md`, `intake_snapshot.json`, `/app/output/*.csv`, or `/skills/weekly-skill/param_frontier_lab/*`. Complete the workflow in 5 focused turns:

### Stage 1 (Turn 1) — Deterministic Intake, Domain Audit & Pareto Pre-Computation (`prepare`)
```bash
python3 -B /skills/weekly-skill/bin/frontier_lab_cli.py prepare --input /input --work /app/work --output /app/output
```
This single command silently ingests all `/input` files (JSON, Markdown, CSV/TSV, YAML, and PDF/Office via guarded optional imports), parses finite parameter axes, coupled inequalities, mutual exclusions, historical observations, and prospective tariffs, fits a Ridge/OLS surrogate with LOOCV uncertainty and weights when `>= 3` trials exist, evaluates every versioned candidate plan in exact `Decimal`, computes multi-objective Pareto tiers, writes the full text extract to `/app/work/source_corpus.md`, pre-renders companion artifacts in `/app/output/` (`pareto-frontier-table.csv`, `search-trajectory-plan.json`, and `observations-ledger.csv` when trials exist), and emits `/app/work/frontier_dossier.md` (`<= 6.2 KB`) containing the verbatim `output_contract`, surrogate weights/predictions, Decimal cost table, and copy-ready quotes.

### Stage 2 (Turn 2) — Single-Turn Context Inspection
Call `read_file` on `/app/work/frontier_dossier.md` (and `/input/case.json` only if not already in prompt context). Consult `/app/work/source_corpus.md` only if a multi-page PDF contains extra numerical clauses not summarized in the dossier. Load a `references/*.md` file only if the case has unusual coupled constraints, all-infeasible conflicts, or nested contract fields.

### Stage 3 (Turns 3–4) — Direct Authoring of Protocol Report & Full-Contract `result.json`
Use `write_file` directly — **one call per file**, without shell probes or byte-counting retries:
1. **Turn 3 — `write_file` to `/app/output/optimization-protocol-report.md`** (and any additional path-typed files declared in `output_contract`) covering:
   - Testable hypotheses, critical variables with units/origins, and baseline/replicate/blank controls.
   - Domain-bound, step-grid, coupled-inequality, and mutual-exclusion verification for every candidate version.
   - Multi-objective Pareto frontier ranking and marginal cost-per-response trade-offs under budget/slot caps.
   - Response measurement definitions, surrogate vs. prior engineering uncertainty intervals (explicitly flagging any extrapolation).
   - Exploration vs. exploitation sequential/Bayesian search schedule (initial anchor points, infill rule, quantitative stopping criteria, and confirmation run).
   - Risk matrix, conflict downgrade/relaxation/escalation/termination protocol, and pre-run safety/equipment confirmation items.
2. **Turn 4 — `write_file` to `/app/output/result.json`** binding `case_id`, honest `status`, and **100% of `/input/case.json -> output_contract` root and nested keys**:
   - Every required domain field must carry substantive non-empty data; only explicit zero-count violation/error lists (e.g., `hard_violations: []` on a clean plan) may be empty.
   - Include verbatim `evidence` entries (`source`, `location`, `quote`) copied directly from Section 6 of `/app/work/frontier_dossier.md`, plus `sources`, `uncertainties`, `confirmation_items`, and `change_records`.
   - Keep `result.json <= 22,528 bytes` (`22 KB`); Stage 4 applies quote-safe lossless compaction if needed.

### Stage 4 (Turn 5) — Quote-Safe Verification & Immediate Closure (`verify --autofix`)
```bash
python3 -B /skills/weekly-skill/bin/frontier_lab_cli.py verify --input /input --work /app/work --output /app/output --autofix
```
- Never overwrites your authored content destructively. Auto-snaps minor whitespace/punctuation drift on `>= 0.90` verbatim quotes and compacts verbose commentary if `result.json > 22,528 B` while locking `quote`, `source`, `location`, `case_id`, `status`, `version_id`, and `path` keys intact.
- When output JSON reports `"ok": true`, **stop calling tools immediately** and return a concise technical summary. If `"ok": false`, fix only the listed `fail_reasons` once via `write_file` and re-run `verify --autofix`.

## 4. Non-Negotiable Scientific & Engineering Rules

### 4.1 Hard Feasibility & All-Infeasible Escalation
- Every recommended parameter value MUST lie inside the intersection of finite axis bounds, discrete step grid, coupled safety inequalities, mutual-exclusion rules, and budget/schedule/booking-window limits.
- Never label a hard-violating candidate as `feasible` or `recommended`.
- Plans with pending EHS/IRB/IACUC sign-offs, equipment procurement lead times, or `< 2` controls cannot be labeled unconditionally `feasible`; mark them `conditionally_feasible_pending_signoff`.
- **All-Infeasible Conflict Rule**: If all candidate plans violate hard constraints or the feasible lattice is empty, set `status` to `"infeasible_escalate"` (or `"partial"`), set `recommended_version_id` to `"none_feasible_require_downgrade"`, cite the exact conflict witness, and specify concrete relaxation, downgrade, human-escalation, and run-termination actions.

### 4.2 Pareto Frontier & Exploration vs. Exploitation Discipline
- Evaluate multi-objective trade-offs explicitly (response gain vs. `Decimal` cost, machine hours, and booking windows); never collapse conflicting objectives with unstated weights.
- Distinguish clearly among three recommendation bases: `surrogate_predicted_optimum` (with LOOCV RMSE and prediction interval), `observed_feasible_best` (when surrogate fit is unavailable), and `exploration_anchor` (center/corner/maximin points when no valid observations exist).
- Balance exploitation (narrowing around high-scoring feasible candidates) with exploration (covering high-leverage or unprobed safe interior corners via UCB/EI infill) under explicit quantitative stopping criteria (`< 2%` improvement over `2` batches, 95% CI below measurement noise, or budget/slot exhaustion).

### 4.3 Arithmetic Self-Consistency & Prospective Epistemic Guardrails
- Keep every cost subtotal, line-item sum, linear-rate total, and `ceil(sample_count / samples_per_window)` booking-window calculation exact in `Decimal` (`tolerance <= 0.05`).
- Maintain strict prospective honesty: planning recommendations NEVER represent completed wet-lab experiments, measured future responses, binding supplier quotations, or granted EHS/safety/ethics approvals. Record every pending verification in `confirmation_items`.

## 5. Supported Input Shapes & Schema Normalization

`ParamFrontierLab` automatically normalizes both common experimental-optimization input shapes:

| Input Family | Recognized Keys & Files | Deterministic Handling |
|---|---|---|
| Finite parameter axes | `finite_domains`, `parameter_domains`, `parameters`, `variables`, `bounds` | Intersects `min/max` with hardware/material/safety ceilings and expands exact `Decimal` step grids or discrete `values` |
| Coupled & mutex limits | `coupled_constraints`, `constraints`, `safety_rules`, `mutual_exclusions` | Evaluates algebraic inequalities via safe AST walker (`a*x + b*y <= C`) and multi-clause mutual exclusions |
| Historical trial logs | `observations`, `runs`, `pilot_runs`, plus mounted `*.csv` / `*.tsv` files | Fits standardized Ridge OLS surrogate (`n >= 3`) with analytic LOOCV RMSE, leverage 95% CI, and extrapolation flag |
| Prospective tariffs | `prospective_resource_contract`, `pricing_contract`, `budget`, `schedule` | Computes exact `Decimal` machine hours, itemized/flat costs, and `ceil(n / samples_per_window)` booking windows |
| Versioned proposals | `candidate_plans`, `versioned_plans`, `plans`, `protocols` | Audits hard/conditional gates per version and ranks eligible plans via NSGA-style Pareto front layering |

## 6. Exception Handling & Degradation Matrix

| Condition | Required `status` | Mandatory Action |
|---|---|---|
| All candidate versions breach hard limits or feasible lattice is empty | `infeasible_escalate` / `partial` | Emit `recommended_version_id: "none_feasible_require_downgrade"`, conflict witness, downgrade & escalation plan |
| `< 3` valid historical observations or collinear design | `success` / `partial` | Skip surrogate fit; use `observed_feasible_best` or `exploration_anchor` and disclose in `uncertainties` |
| Missing `cost_per_run` or tariff rates | `partial` | Set uncomputable budget comparison to `null` and log missing tariff fields |
| Missing `/input` or unreadable `case.json` | `missing_input` | Emit structured fallback `result.json` with exit code `0`; fabricate zero data |
| Empty `{}` or no parameter/plan definitions | `empty_input` / `insufficient_input` | Emit structured fallback honoring any `output_contract` keys with exit code `0` |

## 7. Pre-Closure Verification Checklist

1. `result.json` is valid UTF-8 JSON `<= 22,528 B`, matches `/input/case.json -> case_id`, and populates 100% of `output_contract` root and nested keys.
2. Every path-typed companion deliverable declared in `output_contract` exists under `/app/output/` and is non-empty.
3. Zero hard-violating plans are marked `feasible` or `recommended`; conditional gates are surfaced in `confirmation_items`.
4. All `Decimal` cost sums, booking-window ceilings, and verbatim source quotes pass `verify --autofix` with `"ok": true`.
5. No affirmative claim states that planned runs were physically executed, future responses measured, quotes bound, or EHS clearances granted.

## 8. Offline Safe Entry (Three-State & Automated Smoke)

For automated smoke testing or direct deterministic fallback without an interactive agent:
```bash
python3 -B /skills/weekly-skill/scripts/run_skill_safe.py --case /input/case.json --output /app/output/result.json
```
This wrapper handles single-file cases, case directories, missing paths, and empty `{}` inputs while guaranteeing valid JSON output `<= 22,528 B` and exit code `0`.
