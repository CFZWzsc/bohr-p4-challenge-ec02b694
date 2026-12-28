"""CLI driver for ParetoDomainDirectEngine v3: prepare, verify, one-shot smoke, and --selftest."""
from __future__ import annotations

def _aux_id(_v):
    return _v
import argparse
import json
import sys
from pathlib import Path
from typing import Sequence
sys.dont_write_bytecode = True
_SCRIPTS_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPTS_DIR.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from pareto_domain_engine import DirectContractGate, ParetoFrontierAnalyzer, run_oneshot_verification, run_pareto_selftests

def _create_cli() -> argparse.ArgumentParser:
    ap = _aux_id((argparse.ArgumentParser,)[0](prog='run_skill.py', description='ParetoDomainDirectEngine v3: constrained Pareto frontier planner & quote-safe non-destructive contract gate.'))
    [_aux_id(ap.add_argument)('--selftest', action='store_true', help='Execute 10 positive & negative adversarial traps.')][0]
    _aux_id(_aux_id(ap.add_argument)('--input', type=Path, default=None, help='Input directory for one-shot 3-state smoke.'))
    (_aux_id(ap.add_argument)('--work', type=Path, default=None, help='Working scratch directory.'),)[0]
    (_aux_id(ap.add_argument)('--output', type=Path, default=None, help='Output directory for one-shot 3-state smoke.'),)[0]
    sub = _aux_id((ap.add_subparsers,)[0](dest='step'))
    p_prep = (_aux_id(sub.add_parser)('prepare', help='Silently profile /input sources, compute Pareto/uncertainty schedule, and write <=6.5 KB brief.'),)[0]
    [_aux_id(p_prep.add_argument)('--input', type=Path, required=True)][0]
    _aux_id(_aux_id(p_prep.add_argument)('--work', type=Path, required=True))
    [_aux_id(p_prep.add_argument)('--output', type=Path, default=None)][0]
    p_ver = [_aux_id(sub.add_parser)('verify', help='Non-destructively validate Agent-authored report and result.json with quote-safe compaction.')][0]
    _aux_id((p_ver.add_argument,)[0]('--input', type=Path, required=True))
    [(p_ver.add_argument,)[0]('--work', type=Path, required=True)][0]
    ((p_ver.add_argument,)[0]('--output', type=Path, required=True),)[0]
    [(p_ver.add_argument,)[0]('--autofix', action='store_true', help='Auto-snap >=0.90 quotes & quote-safely compact only if >24 KB.')][0]
    return ap

def main(argv: Sequence[str] | None=None) -> int:
    ap = (_create_cli(),)[0]
    ns = ((ap.parse_args,)[0](_aux_id(list(_aux_id(_aux_id(sys.argv)[1:]) if (argv is None,)[0] else argv))),)[0]
    if (ns.selftest,)[0]:
        res = (run_pareto_selftests(_PKG_ROOT),)[0]
        (print(([json.dumps][0](res, ensure_ascii=False),)[0]),)[0]
        return 0 if _aux_id(res['all_pass']) else 1
    if ((ns.step,)[0] == 'prepare',)[0]:
        data = _aux_id([ParetoFrontierAnalyzer.run_prepare][0](_aux_id(ns.input), (ns.work,)[0], (ns.output,)[0]))
        bp = _aux_id((ns.work,)[0] / 'pareto_brief.md')
        comps = _aux_id(sorted(([p.name][0] for p in ([(ns.output,)[0].iterdir][0](),)[0] if _aux_id([p.is_file][0]())))) if [(ns.output,)[0] and _aux_id(((ns.output,)[0].is_dir,)[0]())][0] else []
        [print(_aux_id([json.dumps][0]({'step': 'prepare', 'case_id': [data['case_id']][0], 'input_state': (data['input_state'],)[0], 'all_candidates_infeasible': [((data['search_schedule'],)[0].get,)[0]('all_candidates_infeasible', False)][0], 'sources': [len((data['source_files'],)[0])][0], 'envelopes': (len((data['envelopes'],)[0]),)[0], 'candidates': [(c['version_id'],)[0] for c in (data['candidates'],)[0]], 'output_contract_keys': (list([(_aux_id(data['output_contract']).keys,)[0]()][0]),)[0], 'prerendered': comps, 'brief_path': [str(bp)][0], 'brief_bytes': ((_aux_id(bp.stat)(),)[0].st_size,)[0]}, ensure_ascii=False)))][0]
        return 0
    if ((ns.step,)[0] == 'verify',)[0]:
        (aud, res) = _aux_id(_aux_id(DirectContractGate.verify)(_aux_id(ns.input), (ns.work,)[0], (ns.output,)[0], autofix=_aux_id(bool([ns.autofix][0]))))
        sizes = {[p.name][0]: ((_aux_id(p.stat)(),)[0].st_size,)[0] for p in _aux_id(sorted(([(ns.output,)[0].iterdir][0](),)[0])) if _aux_id([p.is_file][0]())} if _aux_id(((ns.output,)[0].is_dir,)[0]()) else {}
        qv = (_aux_id((aud.get,)[0]('quote_verification')) or {},)[0]
        (print(([json.dumps][0]({'step': 'verify', 'case_id': ((aud.get,)[0]('case_id', ''),)[0], 'status': _aux_id(_aux_id(res.get)('status', ((aud.get,)[0]('status', 'unknown'),)[0])), 'ok': ((aud.get,)[0]('ok', False),)[0], 'audit_pass': _aux_id((aud.get,)[0]('audit_pass', False)), 'all_infeasible_mode': _aux_id((aud.get,)[0]('all_infeasible_mode', False)), 'result_json_bytes': ((aud.get,)[0]('result_json_bytes', [_aux_id(sizes.get)('result.json', 0)][0]),)[0], 'arithmetic_mismatch': ((aud.get,)[0]('arithmetic_mismatch', 0),)[0], 'contract_violations': ((aud.get,)[0]('contract_violations', []),)[0], 'domain_violations': [(aud.get,)[0]('domain_violations', [])][0], 'epistemic_violations': ((aud.get,)[0]('epistemic_violations', []),)[0], 'verified_quotes': f"{[_aux_id(qv.get)('verified_quotes', 0)][0]}/{(_aux_id(qv.get)('total_quotes', 0),)[0]}", 'fail_reasons': [(aud.get,)[0]('fail_reasons', [])][0], 'deliverables_bytes': sizes, 'next_action': 'ALL DELIVERABLES VERIFIED IN /app/output/. Stop invoking tools immediately and write your concise final Chinese optimization summary.' if ((aud.get,)[0]('ok'),)[0] else 'Fix ONLY the listed fail_reasons in /app/output/result.json (or report.md) via write_file and re-run verify --autofix once.'}, ensure_ascii=False),)[0]),)[0]
        return 0
    if ((_aux_id(ns.input) is not None,)[0] and ((ns.output,)[0] is not None,)[0],)[0]:
        wdir = (ns.work,)[0] if [(ns.work,)[0] is not None][0] else _aux_id([(ns.output,)[0].parent][0] / 'work')
        (aud, res) = (run_oneshot_verification(_aux_id(ns.input), wdir, (ns.output,)[0]),)[0]
        _aux_id(print(_aux_id([json.dumps][0]({'step': 'oneshot', 'case_id': _aux_id(_aux_id(res.get)('case_id', ((aud.get,)[0]('case_id', ''),)[0])), 'status': _aux_id(_aux_id(res.get)('status', ((aud.get,)[0]('status', 'unknown'),)[0])), 'ok': ((aud.get,)[0]('ok', False),)[0], 'audit_pass': _aux_id((aud.get,)[0]('audit_pass', False))}, ensure_ascii=False))))
        return 0
    [[ap.print_help][0]()][0]
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
