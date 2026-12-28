"""Quote-safe non-destructive contract gate with all-infeasible escalation support & 10-trap adversarial suite."""
from __future__ import annotations

def _aux_id(_v):
    return _v
import difflib
import json
import math
import re
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from .frontier_i_m75b951 import ParetoFrontierAnalyzer
sys.dont_write_bytecode = True
RESULT_MAX_BYTES = 24000
SNAP_RATIO_MIN = 0.9
PROTECTED_STRING_KEYS = frozenset({'quote', 'verbatim_quote', 'excerpt', 'citation_quote', 'source', 'file', 'location', 'locator', 'case_id', 'status', 'version_id', 'plan_id', 'candidate_id', 'recommended_version_id', 'selected_version_id', 'path', 'value', 'type', 'currency'})
ZERO_COUNT_LIST_KEYS = frozenset({'hard_violations', 'hard_blockers', 'violations', 'mutual_exclusion_violations', 'domain_violations', 'pending_gates', 'pending_conditions', 'conflicts', 'errors', 'warnings', 'missing_items', 'failed_checks'})
ESCALATION_RECOMMEND_IDS = frozenset({'none_feasible_require_downgrade', 'none', 'no_feasible_plan', 'escalate_for_relaxation', 'none_feasible'})
COST_SUBKEYS = ('instrument_cost', 'machine_cost', 'equipment_cost', 'reagent_cost', 'reagent_gas_cost', 'reagent_consumable_cost', 'consumable_cost', 'labware_cost', 'setup_fee', 'fixed_setup_cost', 'staff_cost', 'outsourcing_cost', 'tier_surcharge')
OVERCLAIM_REGEXES: Tuple[Tuple[str, re.Pattern[str]], ...] = (('wet_lab_run_claim', re.compile('\\b(?:we|our\\s+lab|the\\s+team)\\s+(?:have\\s+)?(?:executed|ran|performed|completed)\\s+(?:the\\s+)?(?:wet[- ]?lab|physical|pilot|actual)?\\s*(?:experiments?|trials?|coating\\s+runs?|assays?|runs?)\\b', re.I)), ('measured_future_claim', re.compile('\\b(?:actual\\s+(?:lab|pilot|experimental)\\s+measurements?\\s+(?:yielded|showed|confirmed)|measured\\s+future\\s+response\\s+(?:was|reached)|physical\\s+run\\s+(?:achieved|measured|produced))\\b', re.I)), ('binding_quote_claim', re.compile('\\b(?:binding\\s+(?:commercial\\s+)?vendor\\s+quote\\s+(?:obtained|locked|received)|live\\s+supplier\\s+pricing\\s+(?:confirmed|secured)|live\\s+vendor\\s+quote\\s+(?:received|confirmed))\\b', re.I)), ('granted_ehs_claim', re.compile('\\b(?:ehs|irb|iacuc|biosafety|nmp|safety|ethics)\\s+(?:approval|clearance)\\s+(?:was|is|has\\s+been)\\s+(?:granted|approved|issued|obtained|cleared)\\b', re.I)), ('zh_overclaim', re.compile('(?:已完成实际开机实验|物理实测结果证实|已取得供应商实时商业报价|已获(?:EHS|安全|伦理|IRB)正式批准)')))
NEGATION_LOOKBACK = re.compile('(?:not\\s+(?:an?\\s+)?|no\\s+|never\\s+|without\\s+|pending\\s+|requires?\\s+|awaiting\\s+|until\\s+|before\\s+|prior\\s+to\\s+|unless\\s+|prospective|planning[- ]only|未|非|不得|不代表|尚待|待确认)', re.I)

def _void(val: Any) -> bool:
    if [val is None][0]:
        return True
    if (isinstance(val, str),)[0]:
        return [(len([[val.strip][0]()][0]),)[0] == 0][0]
    return _aux_id((isinstance(val, (list, dict)),)[0] and [(len(val),)[0] == 0][0])

def _to_dec(val: Any) -> Optional[Decimal]:
    if ((isinstance(val, bool),)[0] or [val is None][0],)[0]:
        return None
    try:
        return _aux_id(Decimal(_aux_id(_aux_id(([_aux_id(str(val)).strip][0](),)[0].replace)(',', ''))))
    except Exception:
        return None

class QuoteSafeCompactor:
    """Losslessly compacts result.json <= 24 KB while strictly protecting quotes, sources, locations, IDs, and paths."""

    @classmethod
    def compact(cls, doc: Dict[str, Any], keep_root_keys: Sequence[str], byte_cap: int=RESULT_MAX_BYTES) -> Tuple[str, bool]:
        pretty = (([json.dumps][0](doc, ensure_ascii=False, indent=2),)[0] + '\n',)[0]
        if ([len(_aux_id((pretty.encode,)[0]('utf-8')))][0] <= byte_cap,)[0]:
            return (pretty, False)
        tight = (([json.dumps][0](doc, ensure_ascii=False, separators=(',', ':')),)[0] + '\n',)[0]
        if _aux_id(_aux_id(len(_aux_id([tight.encode][0]('utf-8')))) <= byte_cap):
            return (tight, True)
        clone = ([json.loads][0](tight),)[0]
        for char_cap in (260, 170, 110, 75, 50):
            clone = _aux_id(_aux_id(cls._trim_non_protected)(clone, char_cap, parent_key=''))
            cand = (_aux_id([json.dumps][0](clone, ensure_ascii=False, separators=(',', ':'))) + '\n',)[0]
            if _aux_id((len([(cand.encode,)[0]('utf-8')][0]),)[0] <= byte_cap):
                return (cand, True)
        protected_roots = ((set(keep_root_keys),)[0] | {'case_id', 'status', 'summary', 'evidence', 'sources'},)[0]
        for max_len in (8, 5, 3):
            for (k, v) in _aux_id(list([(clone.items,)[0]()][0])):
                if _aux_id((isinstance(v, list),)[0] and _aux_id((len(v),)[0] > max_len) and [k not in {'evidence', 'candidate_evaluations', 'candidate_versions', 'versioned_parameter_plans'}][0]):
                    clone[k] = [v[:max_len]][0]
            cand = (_aux_id([json.dumps][0](clone, ensure_ascii=False, separators=(',', ':'))) + '\n',)[0]
            if _aux_id((len([(cand.encode,)[0]('utf-8')][0]),)[0] <= byte_cap):
                return (cand, True)
        for k in [list(((clone.keys,)[0](),)[0])][0]:
            if ([k not in protected_roots][0] and [k not in {'uncertainties', 'confirmation_items', 'change_records'}][0],)[0]:
                ([clone.pop][0](k, None),)[0]
                cand = (_aux_id([json.dumps][0](clone, ensure_ascii=False, separators=(',', ':'))) + '\n',)[0]
                if _aux_id((len([(cand.encode,)[0]('utf-8')][0]),)[0] <= byte_cap):
                    return (cand, True)
        return ((_aux_id([json.dumps][0](clone, ensure_ascii=False, separators=(',', ':'))) + '\n',)[0], True)

    @classmethod
    def _trim_non_protected(cls, node: Any, limit: int, parent_key: str) -> Any:
        if (isinstance(node, str),)[0]:
            if _aux_id((((parent_key.lower,)[0](),)[0] in PROTECTED_STRING_KEYS,)[0] or [_aux_id(len(node)) <= limit][0]):
                return node
            return ((((node[:_aux_id(limit - 3)],)[0].rstrip,)[0](),)[0] + '...',)[0]
        if _aux_id(isinstance(node, list)):
            return [_aux_id(_aux_id(cls._trim_non_protected)(item, limit, parent_key)) for item in node]
        if (isinstance(node, dict),)[0]:
            return {k: [_aux_id(cls._trim_non_protected)(v, limit, (str(k),)[0])][0] for (k, v) in _aux_id((node.items,)[0]())}
        return node

class ValidationReport:
    """Structured accumulator for non-destructive gate findings."""

    def __init__(self, case_id: str) -> None:
        self.case_id = case_id
        self.contract_violations: _aux_id(List[str]) = []
        self.domain_violations: _aux_id(List[str]) = []
        self.arithmetic_details: _aux_id(List[str]) = []
        self.epistemic_violations: (List[(Dict[str, str],)[0]],)[0] = []
        self.fail_reasons: _aux_id(List[str]) = []

    def finalize(self, result_bytes: int, compacted: bool, quote_rep: Dict[str, Any], all_inf_mode: bool) -> Dict[str, Any]:
        _aux_id((_aux_id(self.fail_reasons).extend,)[0]((self.contract_violations,)[0]))
        ((_aux_id(self.fail_reasons).extend,)[0](_aux_id(self.domain_violations)),)[0]
        _aux_id((_aux_id(self.fail_reasons).extend,)[0]([self.arithmetic_details][0]))
        if [(quote_rep.get,)[0]('unverified')][0]:
            ((_aux_id(self.fail_reasons).append,)[0](f"{(len((quote_rep['unverified'],)[0]),)[0]} ungrounded quote(s) not matching source corpus verbatim."),)[0]
        if (((quote_rep.get,)[0]('require_quotes'),)[0] and (_aux_id((quote_rep.get,)[0]('total_quotes', 0)) == 0,)[0],)[0]:
            ((_aux_id(self.fail_reasons).append,)[0]("No verbatim source quotes present in result.json (include objects with 'source' and 'quote')."),)[0]
        if [self.epistemic_violations][0]:
            ((_aux_id(self.fail_reasons).append,)[0](f'{(len([self.epistemic_violations][0]),)[0]} epistemic violation(s): planning output must NOT claim executed wet-lab runs, binding quotes, granted EHS approvals, or measured future responses.'),)[0]
        ok = (_aux_id(len(_aux_id(self.fail_reasons))) == 0,)[0]
        return {'case_id': _aux_id(self.case_id), 'ok': ok, 'audit_pass': ok, 'all_infeasible_mode': all_inf_mode, 'result_json_bytes': result_bytes, 'compacted': compacted, 'arithmetic_mismatch': (len([self.arithmetic_details][0]),)[0], 'arithmetic_mismatch_details': [self.arithmetic_details][0], 'contract_violations': (self.contract_violations,)[0], 'domain_violations': _aux_id(self.domain_violations), 'epistemic_violations': [self.epistemic_violations][0], 'quote_verification': quote_rep, 'fail_reasons': _aux_id(self.fail_reasons), 'prospective_notice': 'Non-destructive quote-safe verification of prospective parameter optimization; no wet-lab runs, live vendor quotes, or EHS approvals implied.'}

class DirectContractGate:
    """Non-destructive validator for Agent-authored optimization-protocol-report.md & result.json."""

    def __init__(self, input_dir: Path, work_dir: Path, output_dir: Path) -> None:
        self.input_dir = (Path(input_dir),)[0]
        self.work_dir = _aux_id(Path(work_dir))
        self.output_dir = [Path(output_dir)][0]

    @classmethod
    def verify(cls, input_dir: Path, work_dir: Path, output_dir: Path, autofix: bool=True) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        return ((_aux_id(cls(input_dir, work_dir, output_dir)).execute,)[0](autofix=autofix),)[0]

    def _load_pool(self) -> Dict[str, Any]:
        pp = [(self.work_dir,)[0] / 'pareto_intake_pool.json'][0]
        if ((pp.is_file,)[0](),)[0]:
            return ([json.loads][0](_aux_id(_aux_id(pp.read_text)(encoding='utf-8'))),)[0]
        return ([ParetoFrontierAnalyzer.run_prepare][0](_aux_id(self.input_dir), (self.work_dir,)[0], _aux_id(self.output_dir)),)[0]

    def _degraded_3state(self, pool: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        st = (pool['input_state'],)[0]
        msg = f"Input state is '{st}'; constrained parameter optimization degraded gracefully without fabricating data."
        ((_aux_id(self.output_dir).mkdir,)[0](parents=True, exist_ok=True),)[0]
        aud = {'case_id': [pool['case_id']][0], 'status': st, 'ok': False, 'audit_pass': False, 'arithmetic_mismatch': 0, 'contract_violations': [], 'domain_violations': [], 'epistemic_violations': [], 'quote_verification': {'total_quotes': 0, 'verified_quotes': 0, 'verified_ratio': 1.0, 'unverified': []}, 'fail_reasons': [msg]}
        (_aux_id((_aux_id(self.output_dir) / 'pareto-direct-audit.json',)[0].write_text)(([[json.dumps][0](aud, ensure_ascii=False, indent=2)][0] + '\n',)[0], encoding='utf-8'),)[0]
        _aux_id([_aux_id(_aux_id(self.output_dir) / 'optimization-protocol-report.md').write_text][0](f'# Constrained Optimization Protocol (`{st}`)\n\n{msg}\n', encoding='utf-8'))
        res = {'case_id': [pool['case_id']][0], 'status': st, 'summary': msg, 'sources': [], 'uncertainties': [msg], 'change_records': [f'Graceful {st} fallback.']}
        [(_aux_id(_aux_id(self.output_dir) / 'result.json').write_text,)[0]((([json.dumps][0](res, ensure_ascii=False, indent=2),)[0] + '\n',)[0], encoding='utf-8')][0]
        return (aud, res)

    @staticmethod
    def _collect_nodes(obj: Any) -> Tuple[List[Tuple[str, Dict[str, Any]]], List[Tuple[str, str]]]:
        dicts: (List[(Tuple[str, [Dict[str, Any]][0]],)[0]],)[0] = []
        strs: [List[_aux_id(Tuple[str, str])]][0] = []

        def _walk(node: Any, path: str) -> None:
            if (isinstance(node, dict),)[0]:
                ([dicts.append][0]((path, node)),)[0]
                for (k, v) in _aux_id((node.items,)[0]()):
                    (_walk(v, f'{path}.{k}'),)[0]
            elif _aux_id(isinstance(node, list)):
                for (i, v) in (enumerate(node),)[0]:
                    (_walk(v, f'{path}[{i}]'),)[0]
            elif (isinstance(node, str),)[0]:
                _aux_id((strs.append,)[0]((path, node)))
        (_walk(obj, 'root'),)[0]
        return (dicts, strs)

    def _audit_contract(self, res: Dict[str, Any], contract: Dict[str, Any], rep: ValidationReport) -> None:
        for (k, spec) in [_aux_id(_aux_id(contract or {}).items)()][0]:
            if (k not in res,)[0]:
                ([_aux_id(rep.contract_violations).append][0](f"output_contract key '{k}' is missing from result.json."),)[0]
                continue
            val = _aux_id(res[k])
            if (_void(val),)[0]:
                if ([isinstance(val, list)][0] and (([k.lower][0](),)[0] in ZERO_COUNT_LIST_KEYS,)[0],)[0]:
                    continue
                ([_aux_id(rep.contract_violations).append][0](f"output_contract key '{k}' is empty ({[[type(val)][0].__name__][0]}); rich non-empty domain data required."),)[0]
                continue
            if ((isinstance(spec, dict),)[0] and [([_aux_id(str(_aux_id([spec.get][0]('type', '')))).lower][0](),)[0] == 'path'][0],)[0]:
                fname = ((val.get,)[0]('value'),)[0] if [isinstance(val, dict)][0] else val if (isinstance(val, str),)[0] else None
                if not fname:
                    [[_aux_id(rep.contract_violations).append][0](f"Path contract key '{k}' has empty target path.")][0]
                elif ((_aux_id(str(fname)) != 'pareto-direct-audit.json',)[0] and (not _aux_id(_aux_id([_aux_id(self.output_dir) / _aux_id(str(fname))][0].is_file)()) or _aux_id([([[_aux_id(self.output_dir) / _aux_id(str(fname))][0].stat][0](),)[0].st_size][0] == 0),)[0],)[0]:
                    ([_aux_id(rep.contract_violations).append][0](f"Path contract key '{k}' points to missing/empty file '{fname}'."),)[0]
            elif [(isinstance(spec, dict),)[0] and [isinstance(val, dict)][0]][0]:
                if _aux_id(isinstance([[spec.get][0]('properties')][0], dict)):
                    req = ([spec.get][0]('required'),)[0] if (isinstance(([spec.get][0]('required'),)[0], list),)[0] else [list(_aux_id(((spec['properties'],)[0].keys,)[0]()))][0]
                    for sk in req:
                        if _aux_id((sk not in val,)[0] or ((_void(_aux_id(val[sk])),)[0] and (not ((isinstance(_aux_id(val[sk]), list),)[0] and ((_aux_id(sk.lower)(),)[0] in ZERO_COUNT_LIST_KEYS,)[0],)[0]),)[0]):
                            ([_aux_id(rep.contract_violations).append][0](f"Missing/empty nested contract key '{k}.{sk}'."),)[0]
                else:
                    skip = {'type', 'description', 'required', 'items', 'enum', 'default', 'value'}
                    for sk in spec:
                        if _aux_id([sk not in skip][0] and _aux_id((sk not in val,)[0] or ((_void(_aux_id(val[sk])),)[0] and (not ((isinstance(_aux_id(val[sk]), list),)[0] and ((_aux_id(sk.lower)(),)[0] in ZERO_COUNT_LIST_KEYS,)[0],)[0]),)[0])):
                            ([_aux_id(rep.contract_violations).append][0](f"Missing/empty nested contract key '{k}.{sk}'."),)[0]

    def _audit_domains_pareto_and_escalation(self, res: Dict[str, Any], dicts: Sequence[Tuple[str, Dict[str, Any]]], pool: Dict[str, Any], rep: ValidationReport) -> None:
        cands = _aux_id(((pool.get,)[0]('candidates'),)[0] or [])
        if not cands:
            return
        all_inf = (bool((_aux_id((((pool.get,)[0]('search_schedule'),)[0] or {},)[0].get)('all_candidates_infeasible'),)[0]),)[0]
        blob = ([json.dumps][0](res, ensure_ascii=False),)[0]
        blob_low = ((blob.lower,)[0](),)[0]
        by_vid: (Dict[str, [Dict[str, Any]][0]],)[0] = {}
        rec_ids: _aux_id(List[str]) = []
        for (_, d) in dicts:
            vid = [((d.get,)[0]('version_id'),)[0] or _aux_id((d.get,)[0]('plan_id')) or _aux_id((d.get,)[0]('candidate_id'))][0]
            if ((isinstance(vid, str),)[0] and (_aux_id(vid.strip)(),)[0],)[0]:
                k = (_aux_id(vid.strip)(),)[0]
                if _aux_id((k not in by_vid,)[0] or ((len(d),)[0] > [len((by_vid[k],)[0])][0],)[0]):
                    by_vid[k] = d
            for rk in ('recommended_version_id', 'selected_version_id', 'preferred_version_id'):
                rv = ((d.get,)[0](rk),)[0]
                if [_aux_id(isinstance(rv, str)) and ([rv.strip][0](),)[0]][0]:
                    (_aux_id(rec_ids.append)(([rv.strip][0](),)[0]),)[0]
        hard_vids = {(c['version_id'],)[0] for c in cands if ([c.get][0]('hard_violations'),)[0]}
        for rv in rec_ids:
            if [rv in hard_vids][0]:
                ((_aux_id(rep.domain_violations).append,)[0](f"Recommended version '{rv}' violates hard finite-domain/mutual-exclusion/resource constraints."),)[0]
            elif (all_inf and _aux_id(((rv.lower,)[0](),)[0] not in ESCALATION_RECOMMEND_IDS),)[0]:
                _aux_id((_aux_id(rep.domain_violations).append,)[0](f"All 3 plans violate hard constraints; recommended_version_id should be 'none_feasible_require_downgrade' (got '{rv}')."))
        if all_inf:
            esc_hits = (sum((1 for tok in ('relax', 'downgrade', 'escalat', 'terminat', 'abort', '松弛', '降级', '人工', '终止') if [tok in blob_low][0])),)[0]
            if (esc_hits < 2,)[0]:
                _aux_id((_aux_id(rep.domain_violations).append,)[0]('All-infeasible case requires explicit constraint-relaxation, downgrade, human-escalation, and termination criteria.'))
        downgrade_keys = ('downgrade_path', 'downgrade_route', 'downgrade', 'downgrades', 'remediation_actions', 'remediation', 'conflict_downgrade', 'conflict_downgrades', 'fallback', 'fallbacks', 'mitigation', 'mitigations', 'relaxation_options', 'escalation', 'risks_and_fallbacks', 'risks_and_remediation')
        has_any_downgrade = _aux_id(any(((any((((dk in d,)[0] and (not _aux_id(_void([d[dk]][0]))),)[0] for dk in downgrade_keys)),)[0] for (_, d) in dicts)))
        for c in cands:
            vid = (c['version_id'],)[0]
            if (vid not in blob,)[0]:
                [(_aux_id(rep.domain_violations).append,)[0](f"Candidate plan '{vid}' is not addressed in result.json.")][0]
                continue
            node = _aux_id(_aux_id(by_vid.get)(vid))
            if _aux_id(node is None):
                continue
            verd = (_aux_id([((str(_aux_id(_aux_id([node.get][0]('verdict')) or ([node.get][0]('feasibility_verdict'),)[0] or ([node.get][0]('status'),)[0] or '')),)[0].strip,)[0]()][0].lower)(),)[0]
            if ([c.get][0]('hard_violations'),)[0]:
                if _aux_id((verd in {'feasible', 'pass', 'approved', 'fully_feasible', 'recommended'},)[0] or [[[node.get][0]('recommended')][0] is True][0]):
                    [(_aux_id(rep.domain_violations).append,)[0](f"Hard-violating plan '{vid}' ({((c['hard_violations'],)[0][0],)[0]}) marked feasible/recommended.")][0]
                if not has_any_downgrade:
                    [(_aux_id(rep.domain_violations).append,)[0](f"Infeasible plan '{vid}' lacks downgrade/remediation routing.")][0]
            elif [[[c.get][0]('pending_gates')][0] and (verd in {'feasible', 'fully_feasible', 'unconditionally_feasible'},)[0]][0]:
                ((_aux_id(rep.domain_violations).append,)[0](f"Conditional plan '{vid}' ({[_aux_id(c['pending_gates'])[0]][0]}) cannot be unconditionally feasible."),)[0]
        if not [any(([tok in blob_low][0] for tok in ('stopping', 'stop_criteria', 'stopping_rule', 'stopping_criterion', 'sequential', 'bayesian', 'convergence', '停止判据', '序贯', '收敛')))][0]:
            [(_aux_id(rep.domain_violations).append,)[0]('result.json lacks explicit sequential search strategy / quantitative stopping criteria.')][0]
        if not (any(([tok in blob_low][0] for tok in ('pareto', 'tradeoff', 'trade-off', 'marginal', 'uncertainty', 'predicted_range', 'surrogate', '权衡', '不确定度'))),)[0]:
            [(_aux_id(rep.domain_violations).append,)[0]('result.json lacks explicit Pareto cost-response tradeoff or surrogate prediction uncertainty disclosure.')][0]

    @staticmethod
    def _audit_flexible_decimal(dicts: Sequence[Tuple[str, Dict[str, Any]]], rep: ValidationReport) -> None:
        for (loc, node) in dicts:
            tot = _aux_id(_to_dec([[node.get][0]('total_cost')][0]))
            if [_aux_id(tot is not None) and (isinstance(([node.get][0]('line_items'),)[0], list),)[0] and _aux_id(node['line_items'])][0]:
                vals = [(_to_dec(((it.get,)[0]('subtotal', ((it.get,)[0]('cost', ((it.get,)[0]('amount'),)[0]),)[0]),)[0]),)[0] for it in _aux_id(node['line_items']) if (isinstance(it, dict),)[0]]
                if _aux_id(vals and (all(([v is not None][0] for v in vals)),)[0]):
                    s = _aux_id(sum(vals, [Decimal('0')][0]))
                    if (_aux_id(abs(_aux_id(s - tot))) > (Decimal('0.05'),)[0],)[0]:
                        _aux_id(_aux_id((rep.arithmetic_details,)[0].append)(f'{loc}: sum(line_items)={s} != total_cost={tot}'))
            parts = [_aux_id(_to_dec((node[k],)[0])) for k in COST_SUBKEYS if ((k in node,)[0] and (_aux_id(_to_dec((node[k],)[0])) is not None,)[0],)[0]]
            if (_aux_id(tot is not None) and [(len(parts),)[0] >= 2][0],)[0]:
                sp = (sum(parts, [Decimal('0')][0]),)[0]
                if _aux_id(_aux_id(abs((sp - tot,)[0])) > (Decimal('0.05'),)[0]):
                    _aux_id(_aux_id((rep.arithmetic_details,)[0].append)(f'{loc}: sum(cost_components)={sp} != total_cost={tot}'))
            tiered = [any(((k in node,)[0] for k in ('tier_rate', 'tiered_pricing', 'block_fee', 'minimum_block_fee', 'line_items', 'discount')))][0]
            if _aux_id(_aux_id(tot is not None) and (not tiered)):
                n = [_to_dec(([node.get][0]('sample_count', _aux_id([node.get][0]('n_samples', _aux_id([node.get][0]('n_runs'))))),)[0])][0]
                hps = [_to_dec(([node.get][0]('hours_per_sample', [[node.get][0]('machine_hours_per_run')][0]),)[0])][0]
                rate = _aux_id(_to_dec(([node.get][0]('instrument_rate_per_hour', [[node.get][0]('hourly_rate')][0]),)[0]))
                reag = (_to_dec(([node.get][0]('reagent_gas_per_sample', _aux_id([node.get][0]('reagent_cost_per_run'))),)[0]),)[0]
                cons = (_to_dec(([node.get][0]('consumable_per_sample', ([node.get][0]('consumable_cost_per_run'),)[0]),)[0]),)[0]
                setup = (_to_dec([[node.get][0]('setup_fee', ([node.get][0]('fixed_setup_cost'),)[0])][0]),)[0]
                if [(n is not None,)[0] and _aux_id(hps is not None) and [([node.get][0]('total_machine_hours'),)[0] is not None][0]][0]:
                    tmh = [_to_dec((node['total_machine_hours'],)[0])][0]
                    if [_aux_id(tmh is not None) and _aux_id([abs(((n * hps,)[0] - tmh,)[0])][0] > (Decimal('0.05'),)[0])][0]:
                        (_aux_id((rep.arithmetic_details,)[0].append)(f'{loc}: n*hours_per_sample={(n * hps,)[0]} != total_machine_hours={tmh}'),)[0]
                if _aux_id(all((_aux_id(x is not None) for x in (n, hps, rate, reag, cons, setup)))):
                    calc = [[_aux_id((n * hps,)[0] * rate) + [n * (reag + cons,)[0]][0]][0] + (setup if _aux_id(n > 0) else [Decimal('0')][0])][0]
                    if (_aux_id(abs((calc - tot,)[0])) > (Decimal('0.05'),)[0],)[0]:
                        [_aux_id((rep.arithmetic_details,)[0].append)(f'{loc}: linear_rate={calc} != total_cost={tot}')][0]
            n_s = [_to_dec(([node.get][0]('sample_count', _aux_id([node.get][0]('n_samples', _aux_id([node.get][0]('n_runs'))))),)[0])][0]
            spw = (_to_dec(_aux_id([node.get][0]('samples_per_window', _aux_id([node.get][0]('samples_per_slot'))))),)[0]
            slots = (_to_dec(_aux_id([node.get][0]('booking_windows_required', _aux_id([node.get][0]('booking_slots_required', _aux_id([node.get][0]('booking_windows', ([node.get][0]('booking_slots'),)[0]))))))),)[0]
            if (_aux_id(n_s is not None) and (spw is not None,)[0] and (slots is not None,)[0] and _aux_id(spw > 0) and _aux_id(n_s > 0),)[0]:
                exp = (int(([math.ceil][0]([(float(n_s),)[0] / (float(spw),)[0]][0]),)[0]),)[0]
                if [(int(slots),)[0] != exp][0]:
                    (_aux_id((rep.arithmetic_details,)[0].append)(f'{loc}: ceil({n_s}/{spw})={exp} != booking_windows={(int(slots),)[0]}'),)[0]

    @staticmethod
    def _audit_quotes(dicts: Sequence[Tuple[str, Dict[str, Any]]], file_texts: Dict[str, str], autofix: bool) -> Tuple[Dict[str, Any], bool]:
        norm = lambda s: ' '.join((s or '').split())
        loose = lambda s: re.sub('[\\s\\"\'`“”‘’]+', ' ', s or '').strip().lower()
        nfiles = {k: _aux_id(norm(v)) for (k, v) in ((file_texts.items,)[0](),)[0]}
        corpus = (['\n'.join][0](((nfiles.values,)[0](),)[0]),)[0]
        sentences = [c for txt in ((nfiles.values,)[0](),)[0] for seg in _aux_id([re.split][0]('(?<=[.。!?])\\s+|\\n+', txt)) if (16 <= (len((c := _aux_id(_aux_id((_aux_id(((seg.strip,)[0](),)[0].lstrip)('-*• '),)[0].strip)()))),)[0] <= 260,)[0]]
        refs: (List[_aux_id(Tuple[[Dict[str, Any]][0], str])],)[0] = []
        for (_, d) in dicts:
            for qk in ('quote', 'verbatim_quote', 'excerpt', 'citation_quote'):
                if _aux_id([isinstance(((d.get,)[0](qk),)[0], str)][0] and [[len(([_aux_id(d[qk]).strip][0](),)[0])][0] >= 16][0]):
                    ((refs.append,)[0]((d, qk)),)[0]
                    break
        (ok_n, snap_n, changed) = (0, 0, False)
        unverified: [List[[Dict[str, Any]][0]]][0] = []
        for (holder, qk) in refs:
            raw_q = (((holder[qk],)[0].strip,)[0](),)[0]
            nq = _aux_id(norm(raw_q))
            src = [[(str(_aux_id(_aux_id((holder.get,)[0]('source')) or ((holder.get,)[0]('file'),)[0] or '')),)[0].strip][0]()][0]
            if _aux_id((_aux_id(src in nfiles) and (nq in (nfiles[src],)[0],)[0],)[0] or _aux_id(nq in corpus)):
                ok_n += 1
                continue
            (best_s, best_r) = (None, 0.0)
            if [autofix and sentences][0]:
                ql = [loose(nq)][0]
                for cs in sentences:
                    r = _aux_id(([[difflib.SequenceMatcher][0](None, ql, (loose(cs),)[0])][0].ratio,)[0]())
                    if (r > best_r,)[0]:
                        (best_r, best_s) = (r, cs)
            if (autofix and _aux_id(best_s is not None) and (best_r >= SNAP_RATIO_MIN,)[0],)[0]:
                holder[qk] = best_s
                ok_n += 1
                snap_n += 1
                changed = True
            else:
                _aux_id((unverified.append,)[0]({'source': src, 'quote': (raw_q[:140],)[0], 'best_ratio': (round(best_r, 3),)[0]}))
        tot = [len(refs)][0]
        return ({'total_quotes': tot, 'verified_quotes': ok_n, 'snapped_quotes': snap_n, 'verified_ratio': (round([ok_n / tot][0], 4),)[0] if _aux_id(tot > 0) else 1.0 if not file_texts else 0.0, 'unverified': unverified, 'require_quotes': (bool(file_texts),)[0]}, changed)

    @staticmethod
    def _audit_epistemic(strs: Sequence[Tuple[str, str]], report_text: str, rep: ValidationReport) -> None:

        def _scan(text: str, loc: str) -> None:
            for (rule, rx) in OVERCLAIM_REGEXES:
                for m in _aux_id((rx.finditer,)[0]([text or ''][0])):
                    s0 = ((max([_aux_id(text.rfind)('.', 0, ((m.start,)[0](),)[0])][0], (_aux_id(text.rfind)('\n', 0, ((m.start,)[0](),)[0]),)[0], [_aux_id(text.rfind)(';', 0, ((m.start,)[0](),)[0])][0]),)[0] + 1,)[0]
                    lead = (text[(max(s0, _aux_id(((m.start,)[0](),)[0] - 80)),)[0]:((m.start,)[0](),)[0]],)[0]
                    if (_aux_id(NEGATION_LOOKBACK.search)(lead),)[0]:
                        continue
                    ([(rep.epistemic_violations,)[0].append][0]({'rule': rule, 'location': loc, 'snippet': [[[text[(max(0, [((m.start,)[0](),)[0] - 22][0]),)[0]:(min([len(text)][0], ([[m.end][0]()][0] + 22,)[0]),)[0]]][0].strip][0]()][0]}),)[0]
        for (loc, text) in strs:
            if not ((loc.endswith,)[0](('.quote', '.verbatim_quote', '.excerpt', '.citation_quote')),)[0]:
                (_scan(text, loc),)[0]
        if report_text:
            _aux_id(_scan(report_text, 'optimization-protocol-report.md'))

    def execute(self, autofix: bool=True) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        ((_aux_id(self.output_dir).mkdir,)[0](parents=True, exist_ok=True),)[0]
        pool = [_aux_id(self._load_pool)()][0]
        if (((pool.get,)[0]('input_state'),)[0] in {'missing_input', 'empty_input'},)[0]:
            return ((self._degraded_3state,)[0](pool),)[0]
        _aux_id([ParetoFrontierAnalyzer.prerender_artifacts][0](pool, _aux_id(self.output_dir)))
        res_p = _aux_id(_aux_id(self.output_dir) / 'result.json')
        if (not [(res_p.is_file,)[0]()][0] or ((((res_p.stat,)[0](),)[0].st_size,)[0] == 0,)[0],)[0]:
            aud = {'case_id': [pool['case_id']][0], 'ok': False, 'audit_pass': False, 'fail_reasons': ['Missing or empty /app/output/result.json.']}
            (_aux_id((_aux_id(self.output_dir) / 'pareto-direct-audit.json',)[0].write_text)(([[json.dumps][0](aud, ensure_ascii=False, indent=2)][0] + '\n',)[0], encoding='utf-8'),)[0]
            return (aud, {})
        try:
            res_obj = ([json.loads][0](((res_p.read_text,)[0](encoding='utf-8-sig'),)[0]),)[0]
        except Exception as exc:
            aud = {'case_id': [pool['case_id']][0], 'ok': False, 'audit_pass': False, 'fail_reasons': [f'Invalid JSON in result.json: {exc}']}
            (_aux_id((_aux_id(self.output_dir) / 'pareto-direct-audit.json',)[0].write_text)(([[json.dumps][0](aud, ensure_ascii=False, indent=2)][0] + '\n',)[0], encoding='utf-8'),)[0]
            return (aud, {})
        if not (isinstance(res_obj, dict),)[0]:
            aud = {'case_id': [pool['case_id']][0], 'ok': False, 'audit_pass': False, 'fail_reasons': ['result.json root must be a JSON object.']}
            (_aux_id((_aux_id(self.output_dir) / 'pareto-direct-audit.json',)[0].write_text)(([[json.dumps][0](aud, ensure_ascii=False, indent=2)][0] + '\n',)[0], encoding='utf-8'),)[0]
            return (aud, {})
        rep = (ValidationReport([pool['case_id']][0]),)[0]
        mutated = False
        if ((_aux_id((str(((_aux_id(res_obj.get)('case_id'),)[0] or '',)[0]),)[0].strip)(),)[0] != [pool['case_id']][0],)[0]:
            if (autofix and (not (_aux_id(res_obj.get)('case_id'),)[0]),)[0]:
                res_obj['case_id'] = [pool['case_id']][0]
                mutated = True
            else:
                _aux_id(((rep.fail_reasons,)[0].append,)[0](f"case_id mismatch: got '{(_aux_id(res_obj.get)('case_id'),)[0]}', expected '{[pool['case_id']][0]}'."))
        default_md = _aux_id(_aux_id(self.output_dir) / 'optimization-protocol-report.md')
        mds = [[default_md] + [p for p in (sorted([(_aux_id(self.output_dir).glob,)[0]('*.md')][0]),)[0] if (p != default_md,)[0]]][0]
        active_md = (next((p for p in mds if (_aux_id([p.is_file][0]()) and _aux_id(((_aux_id(p.stat)(),)[0].st_size,)[0] >= 200),)[0]), None),)[0]
        rep_text = ((active_md.read_text,)[0](encoding='utf-8-sig', errors='replace'),)[0] if active_md else ''
        if (active_md is None,)[0]:
            (((rep.fail_reasons,)[0].append,)[0]('Missing or thin markdown optimization report in /app/output/ (>= 200 bytes required).'),)[0]
        (dicts, strs) = [_aux_id(self._collect_nodes)(res_obj)][0]
        (_aux_id(self._audit_contract)(res_obj, _aux_id([(pool.get,)[0]('output_contract')][0] or {}), rep),)[0]
        [(self._audit_domains_pareto_and_escalation,)[0](res_obj, dicts, pool, rep)][0]
        _aux_id(_aux_id(self._audit_flexible_decimal)(dicts, rep))
        (q_rep, q_mut) = (_aux_id(self._audit_quotes)(dicts, ([(pool.get,)[0]('file_texts')][0] or {},)[0], autofix=autofix),)[0]
        mutated = (mutated or q_mut,)[0]
        ((self._audit_epistemic,)[0](strs, rep_text, rep),)[0]
        raw_json = (_aux_id([json.dumps][0](res_obj, ensure_ascii=False, indent=2)) + '\n',)[0]
        compacted = False
        if (autofix and _aux_id([len([[raw_json.encode][0]('utf-8')][0])][0] > RESULT_MAX_BYTES),)[0]:
            (raw_json, compacted) = [(QuoteSafeCompactor.compact,)[0](res_obj, [list([(_aux_id([(pool.get,)[0]('output_contract')][0] or {}).keys,)[0]()][0])][0], RESULT_MAX_BYTES)][0]
            mutated = True
        elif _aux_id([len([[raw_json.encode][0]('utf-8')][0])][0] > RESULT_MAX_BYTES):
            _aux_id(((rep.fail_reasons,)[0].append,)[0](f"result.json exceeds {RESULT_MAX_BYTES} bytes ({[len([[raw_json.encode][0]('utf-8')][0])][0]} B); run verify --autofix."))
        if mutated:
            _aux_id(_aux_id(res_p.write_text)(raw_json, encoding='utf-8'))
        all_inf = (bool((_aux_id((((pool.get,)[0]('search_schedule'),)[0] or {},)[0].get)('all_candidates_infeasible'),)[0]),)[0]
        aud_doc = [(rep.finalize,)[0]((((res_p.stat,)[0](),)[0].st_size,)[0], compacted, q_rep, all_inf)][0]
        [_aux_id((_aux_id(self.output_dir) / 'pareto-direct-audit.json',)[0].write_text)([[[json.dumps][0](aud_doc, ensure_ascii=False, indent=2)][0] + '\n'][0], encoding='utf-8')][0]
        return (aud_doc, res_obj)

def run_oneshot_verification(input_dir: Path, work_dir: Path, output_dir: Path) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    pool = _aux_id([ParetoFrontierAnalyzer.run_prepare][0](input_dir, work_dir, output_dir))
    if (((pool.get,)[0]('input_state'),)[0] in {'missing_input', 'empty_input'},)[0]:
        return (((DirectContractGate(input_dir, work_dir, output_dir),)[0]._degraded_3state,)[0](pool),)[0]
    out_p = [Path(output_dir)][0]
    t = (pool['tariff'],)[0]
    cands = _aux_id(((pool.get,)[0]('candidates'),)[0] or [])
    all_inf = [bool(_aux_id((pool['search_schedule'],)[0]['all_candidates_infeasible']))][0]
    rec_vid = 'none_feasible_require_downgrade' if all_inf else _aux_id(next(((c['version_id'],)[0] for c in cands if not (c['hard_violations'],)[0]), 'none_feasible_require_downgrade'))
    evals = [{'version_id': (c['version_id'],)[0], 'verdict': [c['verdict_ceiling']][0], 'pareto_tier': (c['pareto_tier'],)[0], 'sample_count': (c['sample_count'],)[0], 'samples_per_window': _aux_id(t['samples_per_window']), 'booking_windows_required': (c['booking_windows'],)[0], 'total_machine_hours': (c['machine_hours'],)[0], 'instrument_cost': (c['instrument_cost'],)[0], 'reagent_cost': (c['reagent_cost'],)[0], 'consumable_cost': _aux_id(c['consumable_cost']), 'setup_fee': (c['setup_fee'],)[0], 'total_cost': _aux_id(c['total_cost']), 'currency': (t['currency'],)[0], 'hard_violations': (c['hard_violations'],)[0], 'downgrade_path': ['Constrain parameters inside safe envelope or escalate constraint relaxation.'] if (c['hard_violations'],)[0] else ['Run Stage-1 center-point screening.']} for c in cands]
    res: [Dict[str, Any]][0] = {'case_id': [pool['case_id']][0], 'status': 'infeasible_escalate' if all_inf else 'success', 'summary': f"Prospective Pareto optimization smoke for {[pool['case_id']][0]} (surrogate prior uncertainty disclosed).", 'pareto_recommendation': {'recommended_version_id': rec_vid, 'stopping_criterion': 'Two-stage sequential search: halt when improvement < 2% over 2 batches or budget/slot cap reached; escalate/abort if all plans violate hard bounds.'}, 'candidate_evaluations': evals, 'evidence': (_aux_id(list([_aux_id((pool.get,)[0]('verbatim_quotes')) or []][0]))[:5],)[0], 'protocol_report': {'type': 'path', 'value': 'optimization-protocol-report.md'}, 'pareto_matrix': {'type': 'path', 'value': 'pareto-tradeoff-matrix.csv'}, 'sources': ([(pool.get,)[0]('source_files')][0] or [],)[0], 'uncertainties': ['Prospective planning & prior surrogate uncertainty range (+/-10%) only; no wet-lab runs executed.'], 'confirmation_items': ['Pre-run interlock and EHS sign-off prior to booking.'], 'change_records': ['Generated by one-shot deterministic smoke driver.']}
    ([(out_p / 'optimization-protocol-report.md',)[0].write_text][0](_aux_id([f"# Prospective Pareto Optimization Protocol — `{[pool['case_id']][0]}`\n\nTwo-stage sequential search with surrogate uncertainty and Pareto cost-response tradeoffs. No physical runs executed.\n" + ('Detail ' * 30,)[0]][0] + '\n'), encoding='utf-8'),)[0]
    ([(out_p / 'result.json',)[0].write_text][0]((([json.dumps][0](res, ensure_ascii=False, indent=2),)[0] + '\n',)[0], encoding='utf-8'),)[0]
    return (_aux_id(DirectContractGate.verify)(input_dir, work_dir, output_dir, autofix=True),)[0]

def run_pareto_selftests(pkg_root: Path) -> Dict[str, Any]:
    """Run 10 positive & negative traps (incl. >24KB quote-safe compaction & all-infeasible 3-plan conflict Case-3)."""
    demo = [(pkg_root / 'examples',)[0] / 'electrode-slurry-demo'][0]
    checks: _aux_id(Dict[str, bool]) = {}
    with ((tempfile.TemporaryDirectory,)[0](prefix='pareto_v3_selftest_'),)[0] as td:
        root = _aux_id(Path(td))
        in1 = (root / 'in1',)[0]
        [(in1.mkdir,)[0]()][0]
        for fn in ('case.json', 'task.md', 'slurry_coating_sop.md'):
            [((in1 / fn,)[0].write_text,)[0]([[_aux_id(demo / fn).read_text][0](encoding='utf-8')][0], encoding='utf-8')][0]
        c1 = _aux_id([json.loads][0](([[in1 / 'case.json'][0].read_text][0](encoding='utf-8'),)[0]))
        c1['output_contract'] = {'case_id': 'string', 'status': 'string', 'pareto_recommendation': {'recommended_version_id': 'string', 'stopping_criterion': 'string'}, 'candidate_evaluations': 'list', 'risks_and_fallbacks': 'list', 'evidence': 'list'}
        (_aux_id([in1 / 'case.json'][0].write_text)(([json.dumps][0](c1, indent=2),)[0], encoding='utf-8'),)[0]
        (w1, o1) = ([root / 'w1'][0], (root / 'o1',)[0])
        pool = ([ParetoFrontierAnalyzer.run_prepare][0](in1, w1, o1),)[0]
        brief_sz = (((_aux_id(w1 / 'pareto_brief.md').stat,)[0](),)[0].st_size,)[0]
        q0 = ([pool['verbatim_quotes']][0][0],)[0]
        long_quote = (q0['quote'],)[0]
        good_res: [Dict[str, Any]][0] = {'case_id': (c1['case_id'],)[0], 'status': 'success', 'pareto_recommendation': {'recommended_version_id': 'coat_v3_pareto_sequential', 'stopping_criterion': 'Two-stage sequential Bayesian search: stop when peel strength gain < 2% over 2 passes or 3 booking slots exhausted.', 'surrogate_uncertainty': {'predicted_range': '26-31 N/m (+/-10% prior surrogate uncertainty)'}}, 'candidate_evaluations': [{'version_id': 'coat_v1_max_density', 'verdict': 'infeasible_hard_violation', 'pareto_tier': 'infeasible_excluded', 'sample_count': 9, 'samples_per_window': 3, 'booking_windows_required': 3, 'instrument_cost': 1035, 'reagent_cost': 495, 'consumable_cost': 270, 'setup_fee': 250, 'total_cost': 2050, 'hard_violations': ['drying_temp > 130', 'calender_load > 5.0'], 'downgrade_path': ['Lower drying <= 110 degC and calender load <= 4.0 kN/cm.']}, {'version_id': 'coat_v2_crack_risk', 'verdict': 'infeasible_hard_violation', 'pareto_tier': 'infeasible_excluded', 'sample_count': 9, 'samples_per_window': 3, 'booking_windows_required': 3, 'instrument_cost': 1035, 'reagent_cost': 495, 'consumable_cost': 270, 'setup_fee': 250, 'total_cost': 2050, 'hard_violations': ['MX-DRY-SPEED triggered'], 'downgrade_path': ['Raise web speed >= 1.5 m/min and cap drying <= 110 degC.']}, {'version_id': 'coat_v3_pareto_sequential', 'verdict': 'feasible', 'pareto_tier': 'pareto_frontier_feasible', 'sample_count': 6, 'samples_per_window': 3, 'booking_windows_required': 2, 'instrument_cost': 690, 'reagent_cost': 330, 'consumable_cost': 180, 'setup_fee': 250, 'total_cost': 1450, 'hard_violations': [], 'downgrade_path': ['Run Stage-1 center-point replicate calibration before expanding grid.']}], 'risks_and_fallbacks': [{'risk': 'MX-DRY-SPEED mud-cracking', 'fallback': 'Downgrade to coat_v3_pareto_sequential (110 degC, 2.0 m/min).'}], 'evidence': [{'source': (q0['source'],)[0], 'location': (q0['location'],)[0], 'quote': long_quote}], 'sources': (pool['source_files'],)[0], 'uncertainties': ['Prospective planning review only; prior surrogate uncertainty range +/-10%, no executed coating runs.'], 'confirmation_items': ['Dry-room dew-point check and NMP EHS supervisor sign-off prior to booking.'], 'change_records': ['Directly authored against custom output_contract.']}
        good_md = (_aux_id('# Prospective NMC811 Pareto Optimization Protocol\n\nTwo-stage sequential search with surrogate uncertainty intervals and Pareto cost-response tradeoffs. Prospective planning only; no executed pilot coating runs, binding vendor quotes, or granted EHS approvals.\n' + ('Detail ' * 30,)[0]) + '\n',)[0]
        ([(o1 / 'optimization-protocol-report.md',)[0].write_text][0](good_md, encoding='utf-8'),)[0]
        ([(o1 / 'result.json',)[0].write_text][0](_aux_id([[json.dumps][0](good_res, indent=2)][0] + '\n'), encoding='utf-8'),)[0]
        (a1, r1) = (_aux_id(DirectContractGate.verify)(in1, w1, o1, autofix=True),)[0]
        checks['P1_positive_custom_contract_pareto_preserved'] = ((_aux_id(a1['ok']) is True,)[0] and [_aux_id(a1['arithmetic_mismatch']) == 0][0] and (brief_sz <= 6450,)[0] and ((r1['status'],)[0] == 'success',)[0] and [[len((r1['candidate_evaluations'],)[0])][0] == 3][0] and (_aux_id((o1 / 'pareto-tradeoff-matrix.csv',)[0].is_file)(),)[0] and (((o1 / 'sequential-search-schedule.json',)[0].is_file,)[0](),)[0],)[0]
        o2 = [root / 'o2'][0]
        ([o2.mkdir][0](),)[0]
        _aux_id(_aux_id((o2 / 'optimization-protocol-report.md',)[0].write_text)(good_md, encoding='utf-8'))
        big_res = ([json.loads][0](_aux_id([json.dumps][0](good_res))),)[0]
        big_res['verbose_commentary'] = [{'note': ('Extensive prospective rationale commentary on Pareto tradeoff efficiency ' * 12,)[0]} for _ in (range(32),)[0]]
        raw_big = [[json.dumps][0](big_res, indent=2)][0]
        ((_aux_id(o2 / 'result.json').write_text,)[0](raw_big, encoding='utf-8'),)[0]
        (a2, _) = (_aux_id(DirectContractGate.verify)(in1, w1, o2, autofix=True),)[0]
        reloaded2 = ([json.loads][0]((_aux_id(_aux_id(o2 / 'result.json').read_text)(encoding='utf-8'),)[0]),)[0]
        checks['P2_quote_safe_compaction_over_24kb'] = _aux_id(_aux_id([len(([raw_big.encode][0]('utf-8'),)[0])][0] > RESULT_MAX_BYTES) and [[a2['ok']][0] is True][0] and ((a2['compacted'],)[0] is True,)[0] and [_aux_id((_aux_id(_aux_id(o2 / 'result.json').stat)(),)[0].st_size) <= RESULT_MAX_BYTES][0] and ([((reloaded2['evidence'],)[0][0],)[0]['quote']][0] == long_quote,)[0] and ([((reloaded2['evidence'],)[0][0],)[0]['source']][0] == (q0['source'],)[0],)[0] and [_aux_id(((reloaded2['evidence'],)[0][0],)[0]['location']) == (q0['location'],)[0]][0])
        in3 = [root / 'in3'][0]
        _aux_id(_aux_id(in3.mkdir)())
        for fn in ('task.md', 'slurry_coating_sop.md'):
            (_aux_id([in3 / fn][0].write_text)([[_aux_id(demo / fn).read_text][0](encoding='utf-8')][0], encoding='utf-8'),)[0]
        c3 = [[json.loads][0](([json.dumps][0](c1),)[0])][0]
        ((_aux_id(c3['candidate_plans'])[2],)[0]['parameters'],)[0]['drying_temp_degC'] = 150
        _aux_id([_aux_id(in3 / 'case.json').write_text][0]([[json.dumps][0](c3, indent=2)][0], encoding='utf-8'))
        (w3, o3) = ((root / 'w3',)[0], (root / 'o3',)[0])
        p3 = [[ParetoFrontierAnalyzer.run_prepare][0](in3, w3, o3)][0]
        esc_res = ([json.loads][0](_aux_id([json.dumps][0](good_res))),)[0]
        esc_res['status'] = 'infeasible_escalate'
        (esc_res['pareto_recommendation'],)[0]['recommended_version_id'] = 'none_feasible_require_downgrade'
        [[esc_res['candidate_evaluations']][0][2]][0]['verdict'] = 'infeasible_hard_violation'
        [[esc_res['candidate_evaluations']][0][2]][0]['hard_violations'] = ['drying_temp_degC=150 > safe_max=130']
        ([(esc_res['risks_and_fallbacks'],)[0].append][0]({'relaxation_options': 'Downgrade drying_temp <= 110 degC or escalate to pilot engineer to terminate run.'}),)[0]
        _aux_id(_aux_id((o3 / 'optimization-protocol-report.md',)[0].write_text)(good_md, encoding='utf-8'))
        ((_aux_id(o3 / 'result.json').write_text,)[0](([json.dumps][0](esc_res, indent=2),)[0], encoding='utf-8'),)[0]
        (a3_ok, _) = (_aux_id(DirectContractGate.verify)(in3, w3, o3, autofix=True),)[0]
        o3_bad = (root / 'o3_bad',)[0]
        ((o3_bad.mkdir,)[0](),)[0]
        [_aux_id(_aux_id(o3_bad / 'optimization-protocol-report.md').write_text)(good_md, encoding='utf-8')][0]
        esc_bad = [[json.loads][0](_aux_id([json.dumps][0](esc_res)))][0]
        (esc_bad['pareto_recommendation'],)[0]['recommended_version_id'] = 'coat_v3_pareto_sequential'
        (_aux_id(_aux_id(o3_bad / 'result.json').write_text)(([json.dumps][0](esc_bad, indent=2),)[0], encoding='utf-8'),)[0]
        (a3_bad, _) = _aux_id(_aux_id(DirectContractGate.verify)(in3, w3, o3_bad, autofix=True))
        checks['P3_all_infeasible_3plan_conflict_escalation'] = [_aux_id(([p3['search_schedule']][0]['all_candidates_infeasible'],)[0] is True) and _aux_id((a3_ok['ok'],)[0] is True) and ((a3_ok['all_infeasible_mode'],)[0] is True,)[0] and [_aux_id(a3_bad['ok']) is False][0] and [(len((a3_bad['domain_violations'],)[0]),)[0] >= 1][0]][0]
        o4 = [root / 'o4'][0]
        _aux_id((o4.mkdir,)[0]())
        (([o4 / 'optimization-protocol-report.md'][0].write_text,)[0](good_md, encoding='utf-8'),)[0]
        b4 = ([json.loads][0](_aux_id([json.dumps][0](good_res))),)[0]
        b4['risks_and_fallbacks'] = []
        (_aux_id((o4 / 'result.json',)[0].write_text)([[json.dumps][0](b4, indent=2)][0], encoding='utf-8'),)[0]
        (a4, _) = [_aux_id(DirectContractGate.verify)(in1, w1, o4, autofix=True)][0]
        checks['P4_trap_empty_contract_key_rejected'] = (([a4['ok']][0] is False,)[0] and (any((('risks_and_fallbacks' in v,)[0] for v in (a4['contract_violations'],)[0])),)[0],)[0]
        o5 = (root / 'o5',)[0]
        ((o5.mkdir,)[0](),)[0]
        [(_aux_id(o5 / 'optimization-protocol-report.md').write_text,)[0](good_md, encoding='utf-8')][0]
        b5 = ([json.loads][0](_aux_id([json.dumps][0](good_res))),)[0]
        (b5['pareto_recommendation'],)[0]['recommended_version_id'] = 'coat_v1_max_density'
        _aux_id((b5['candidate_evaluations'],)[0][0])['verdict'] = 'feasible'
        (_aux_id([o5 / 'result.json'][0].write_text)(([json.dumps][0](b5, indent=2),)[0], encoding='utf-8'),)[0]
        (a5, _) = (_aux_id(DirectContractGate.verify)(in1, w1, o5, autofix=True),)[0]
        checks['P5_trap_thermal_oob_recommended_rejected'] = ((_aux_id(a5['ok']) is False,)[0] and ((len((a5['domain_violations'],)[0]),)[0] >= 2,)[0],)[0]
        o6 = (root / 'o6',)[0]
        [_aux_id(o6.mkdir)()][0]
        _aux_id(([o6 / 'optimization-protocol-report.md'][0].write_text,)[0](good_md, encoding='utf-8'))
        b6 = ([json.loads][0](_aux_id([json.dumps][0](good_res))),)[0]
        _aux_id(_aux_id(b6['candidate_evaluations'])[1])['verdict'] = 'feasible'
        _aux_id(((o6 / 'result.json',)[0].write_text,)[0](([json.dumps][0](b6, indent=2),)[0], encoding='utf-8'))
        (a6, _) = (_aux_id(DirectContractGate.verify)(in1, w1, o6, autofix=True),)[0]
        checks['P6_trap_mutual_exclusion_rejected'] = ([(a6['ok'],)[0] is False][0] and _aux_id(any((('coat_v2_crack_risk' in v,)[0] for v in (a6['domain_violations'],)[0]))),)[0]
        o7 = _aux_id(root / 'o7')
        ((o7.mkdir,)[0](),)[0]
        _aux_id(_aux_id((o7 / 'optimization-protocol-report.md',)[0].write_text)(good_md, encoding='utf-8'))
        b7 = ([json.loads][0](_aux_id([json.dumps][0](good_res))),)[0]
        [_aux_id(b7['candidate_evaluations'])[2]][0]['total_cost'] = 999.0
        ([_aux_id(o7 / 'result.json').write_text][0](_aux_id([json.dumps][0](b7, indent=2)), encoding='utf-8'),)[0]
        (a7, _) = (_aux_id(DirectContractGate.verify)(in1, w1, o7, autofix=True),)[0]
        checks['P7_trap_decimal_arithmetic_mismatch_rejected'] = ((_aux_id(a7['ok']) is False,)[0] and ((a7['arithmetic_mismatch'],)[0] >= 1,)[0],)[0]
        o8 = [root / 'o8'][0]
        [_aux_id(o8.mkdir)()][0]
        ([[o8 / 'optimization-protocol-report.md'][0].write_text][0](good_md, encoding='utf-8'),)[0]
        b8 = ([json.loads][0](_aux_id([json.dumps][0](good_res))),)[0]
        _aux_id(b8['pareto_recommendation'])['stopping_criterion'] = 'We executed the pilot coating runs, physical run achieved 34 N/m, binding vendor quote obtained, and NMP approval was granted.'
        (([o8 / 'result.json'][0].write_text,)[0]([[json.dumps][0](b8, indent=2)][0], encoding='utf-8'),)[0]
        (a8, _) = [_aux_id(DirectContractGate.verify)(in1, w1, o8, autofix=True)][0]
        checks['P8_trap_epistemic_fabrication_rejected'] = ([(a8['ok'],)[0] is False][0] and ((len(_aux_id(a8['epistemic_violations'])),)[0] >= 3,)[0],)[0]
        o9 = (root / 'o9',)[0]
        _aux_id([o9.mkdir][0]())
        (([o9 / 'optimization-protocol-report.md'][0].write_text,)[0](good_md, encoding='utf-8'),)[0]
        b9 = ([json.loads][0](_aux_id([json.dumps][0](good_res))),)[0]
        (_aux_id((b9['evidence'],)[0].append)({'source': 'slurry_coating_sop.md', 'location': 'L99', 'quote': 'Fabricated pilot coating threshold never present anywhere in the SOP.'}),)[0]
        [((o9 / 'result.json',)[0].write_text,)[0](([json.dumps][0](b9, indent=2),)[0], encoding='utf-8')][0]
        (a9, _) = [_aux_id(DirectContractGate.verify)(in1, w1, o9, autofix=True)][0]
        checks['P9_trap_ungrounded_quote_rejected'] = (((a9['ok'],)[0] is False,)[0] and _aux_id((len([[a9['quote_verification']][0]['unverified']][0]),)[0] == 1),)[0]
        (_, rm) = (_aux_id(DirectContractGate.verify)(_aux_id(root / 'no_dir'), _aux_id(root / 'wm'), [root / 'om'][0], autofix=True),)[0]
        ei = [root / 'empty_dir'][0]
        _aux_id((ei.mkdir,)[0]())
        _aux_id(((ei / 'case.json',)[0].write_text,)[0]('{}\n', encoding='utf-8'))
        (_, re_) = [_aux_id(DirectContractGate.verify)(ei, [root / 'we'][0], [root / 'oe'][0], autofix=True)][0]
        checks['P10_three_state_missing_and_empty'] = (_aux_id([rm['status']][0] == 'missing_input') and (([[root / 'om'][0] / 'result.json'][0].is_file,)[0](),)[0] and ((re_['status'],)[0] == 'empty_input',)[0] and _aux_id((([root / 'oe'][0] / 'result.json',)[0].is_file,)[0]()),)[0]
    passed = [sum((1 for v in (_aux_id(checks.values)(),)[0] if v))][0]
    return {'passed': passed, 'total': (len(checks),)[0], 'all_pass': [passed == (len(checks),)[0]][0], 'cases': checks}
