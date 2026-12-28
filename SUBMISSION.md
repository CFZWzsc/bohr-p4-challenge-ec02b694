## 好任务

This Skill package solves a concrete engineering problem: producing a defensible, constraint-aware experimental parameter optimization deliverable when candidate designs are governed by hard limits (equipment capability, material availability, safety ceilings, mutual exclusivity) and by competing cost and response objectives. It is applicable to laboratory and pilot-scale process parameter studies where several candidate configurations must be compared, scheduled, and documented before any wet-lab work begins.

Typical inputs are `/input/case.json` plus supporting materials under `/input` (PDF, CSV, MD, and JSON files such as equipment specifications, safety limits, supplier quotations, and prior study notes). `case.json` defines the case identity, candidate versions, parameter value domains and step grids, constraints, and an `output_contract` whose keys must be mirrored exactly.

Expected deliverables are:

- `/app/output/result.json`, matching the `output_contract` root and nested keys, with versions, itemized costs, booking windows, Pareto trade-off, uncertainty intervals, sequential search schedule, conflict downgrade route, evidence, sources, uncertainties, `confirmation_items`, and `change_records`.
- `/app/output/optimization-protocol-report.md`, the human-readable protocol covering hypotheses, variables, controls, replication, measurement, search stages, stopping criteria, and safety confirmations.
- `/app/output/pareto-tradeoff-matrix.csv` and `/app/output/sequential-search-schedule.json`, generated during preprocessing.

Out of scope: the package never claims that wet-lab runs were started, that future responses were measured, that quotations are binding, or that EHS or ethics approval has been granted. Genuine unknowns belong in `confirmation_items`. Missing or empty input is not an error condition and terminates cleanly with exit code 0.

This matters because optimization proposals in constrained experimental settings are frequently rejected for exactly these reasons: unverifiable citations, costs recomputed inconsistently, feasibility flags applied to constraint-violating configurations, and open questions buried instead of explicitly listed.

## 好作品

The package separates mechanical computation from authored judgment across four code and document surfaces.

`SKILL.md` carries the protocol: the role division table, the prepare → parallel read → report write → `result.json` write → `verify --autofix` stage order, the byte budget, the permitted `status` literals (`"success"`, `"infeasible_escalate"`, `"partial"`), and the rule that a fully infeasible case yields `recommended_version_id: "none_feasible_require_downgrade"` with no constraint-violating version marked `feasible`.

The Python package does the deterministic work. `scripts/pareto_domain_engine/__init__.py` exposes the engine entry points; `scripts/pareto_domain_engine/contract_p_mdbe80d.py` handles `output_contract` extraction, key mirroring checks, and schema validation; `scripts/pareto_domain_engine/frontier_i_m75b951.py` computes Decimal itemized costs, booking windows, Pareto dominance relations, marginal cost-response efficiency, and the sequential search schedule; `scripts/run_skill.py` is the CLI dispatcher that wires the engine to the `prepare` and `verify` subcommands.

Pipeline stages: parse every source under `/input`; dump non-tabular prose into `/app/work/source_corpus_full.md`; extract finite parameter domains and step grids, equipment, material, safety and exclusivity constraints; precompute the three versions with exact Decimal costs and windows, Pareto dominance, and the ordered search schedule; emit `pareto-tradeoff-matrix.csv`, `sequential-search-schedule.json`, and the compact `/app/work/pareto_brief.md` (≤ 6.5 KB) with the embedded `output_contract`. The authoring agent then reads `/app/work/pareto_brief.md` and `/input/case.json` and writes the report and `result.json` directly, quoting precomputed numbers instead of recalculating them.

Validation and judgment rules are enforced by `verify --autofix`: root and nested `output_contract` key mirroring, allowed `status` values, non-empty domain objects and arrays except violation lists (which use `[]`), feasibility consistency against hard constraints, and verbatim quote alignment against source text at ≥ 0.90 after stripping whitespace and punctuation.

Runtime distinguishes three failure modes. Missing materials are a normal outcome handled neutrally by the prepare stage, which still emits a minimal brief and lets the author surface gaps in `confirmation_items`. Insufficient evidence is a content judgement: the author records it in `uncertainties` and marks the affected deliverable `partial` rather than inventing support. Execution failure surfaces as a non-zero exit from the script itself, separate from any contract failure returned through the `verify` result payload.

CLI invocation:

```bash
python3 /skills/weekly-skill/scripts/run_skill.py prepare --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/run_skill.py verify --input /input --work /app/work --output /app/output --autofix
```

## 好效果

Quality controls are built into the package rather than left to convention. The schema layer checks that `result.json` mirrors `output_contract` exactly at root and nested keys, that `status` is one of the three permitted literals, and that version records carry itemized costs, booking windows, exclusivity checks, and coherent `feasible` flags.

Evidence integrity is verified mechanically: each `evidence` entry's `quote` is aligned against the recorded `source` and `location`, with a stripped-alignment threshold of 0.90. Protected fields — `quote`, `verbatim_quote`, `source`, `location`, `path`, `case_id`, `version_id` — are never truncated by the compression pass, so shrinking a file cannot silently damage traceability.

Byte-budget control keeps `result.json` compact: introductory prose is trimmed when the file exceeds the review threshold, while the hard ceiling and the protected-field rule make the outcome predictable. Compression is limited to narrative text and never alters structured findings.

Execution is deterministic and offline. The precompute stage runs from local sources only, with Decimal arithmetic for costs and windows so repeated runs agree exactly. When a source is unreadable or absent, the script degrades gracefully instead of failing the run: it proceeds with the remaining inputs, records the gap, and leaves the author to reflect it in `uncertainties` and `confirmation_items`.

Local verification behavior on provided sample inputs includes a full prepare run, a subsequent `verify --autofix` self-check confirming the contract mirror, `status` enum membership, feasibility consistency, quote alignment, and the byte budget, plus replay of the same inputs to confirm identical outputs. The final reply after `"ok": true` is a short Chinese conclusion summarizing the recommended configuration; no further tool calls follow.

