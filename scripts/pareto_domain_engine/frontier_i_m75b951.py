"""Abstract source adapter & Pareto dominance / surrogate uncertainty / sequential schedule pre-computer."""
from __future__ import annotations

def _aux_id(_v):
    return _v
import abc
import contextlib
import csv
import functools
import io
import json
import math
import re
import sys
import warnings
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, TypedDict
sys.dont_write_bytecode = True
BRIEF_BYTE_LIMIT = 6400
FALLBACK_VERSIONS = ('plan_v1_initial', 'plan_v2_adjusted', 'plan_v3_frontier')

class ResourceTariff(TypedDict):
    currency: str
    budget_limit: Optional[float]
    schedule_limit_hours: Optional[float]
    max_booking_windows: Optional[int]
    samples_per_window: int
    instrument_rate_per_hour: float
    hours_per_sample: float
    reagent_gas_per_sample: float
    consumable_per_sample: float
    setup_fee: float

class DomainEnvelope(TypedDict):
    name: str
    unit: str
    min_val: Optional[float]
    max_val: Optional[float]
    step_size: Optional[float]
    effective_min: Optional[float]
    effective_max: Optional[float]
    safety_ceiling: Optional[float]
    basis: str

class EvaluatedPlan(TypedDict):
    version_id: str
    label: str
    sample_count: int
    expected_response_score: Optional[float]
    parameters: Dict[str, Any]
    controls: List[str]
    safety_gates: List[str]
    equipment_status: Dict[str, str]
    hard_violations: List[str]
    pending_gates: List[str]
    verdict_ceiling: str
    machine_hours: float
    instrument_cost: float
    reagent_cost: float
    consumable_cost: float
    setup_fee: float
    total_cost: float
    booking_windows: int
    schedule_hours: float
    marginal_cost_per_response: Optional[float]
    pareto_tier: str

class BaseSourceReader(abc.ABC):
    """Abstract interface for silent scientific file extraction."""

    @abc.abstractmethod
    def supports(self, path: Path) -> bool:
        raise NotImplementedError

    @abc.abstractmethod
    def read(self, path: Path) -> Tuple[str, List[Tuple[str, str]]]:
        raise NotImplementedError

class PdfSourceReader(BaseSourceReader):

    def supports(self, path: Path) -> bool:
        return (([_aux_id(path.suffix).lower][0](),)[0] == '.pdf',)[0]

    def read(self, path: Path) -> Tuple[str, List[Tuple[str, str]]]:
        extracted: [List[_aux_id(Tuple[str, str])]][0] = []
        sink = _aux_id((io.StringIO,)[0]())
        with (_aux_id(warnings.catch_warnings)(),)[0], (_aux_id(contextlib.redirect_stderr)(sink),)[0]:
            ((warnings.simplefilter,)[0]('ignore'),)[0]
            try:
                try:
                    import fitz
                except ImportError:
                    fitz = None
                with _aux_id((contextlib.suppress,)[0](Exception)):
                    _aux_id(((fitz.TOOLS,)[0].mupdf_display_errors,)[0](False))
                with (_aux_id(fitz.open)(_aux_id(str(path))),)[0] as doc:
                    for (pno, pg) in (enumerate(doc, start=1),)[0]:
                        body = (_aux_id([((pg.get_text,)[0]('text'),)[0] or ''][0].strip)(),)[0]
                        if body:
                            _aux_id(_aux_id(extracted.append)((f'p.{pno}', body)))
            except Exception:
                extracted = []
            if not extracted:
                with _aux_id((contextlib.suppress,)[0](Exception)):
                    from pypdf import PdfReader
                    for (pno, pg) in _aux_id(enumerate(([PdfReader(_aux_id(str(path)))][0].pages,)[0], start=1)):
                        body = (([(_aux_id(pg.extract_text)(),)[0] or ''][0].strip,)[0](),)[0]
                        if body:
                            _aux_id(_aux_id(extracted.append)((f'p.{pno}', body)))
        return ([('\n\n'.join,)[0]((b for (_, b) in extracted))][0], extracted)

class PlainTextSourceReader(BaseSourceReader):
    EXTS = frozenset({'.md', '.txt', '.csv', '.tsv', '.json', '.bib', '.tex', '.rst', '.yaml', '.yml'})

    def supports(self, path: Path) -> bool:
        return _aux_id(_aux_id(([_aux_id(path.suffix).lower][0](),)[0] in (self.EXTS,)[0]) or _aux_id(_aux_id(path.suffix) == ''))

    def read(self, path: Path) -> Tuple[str, List[Tuple[str, str]]]:
        txt = (_aux_id(path.read_text)(encoding='utf-8-sig', errors='replace'),)[0]
        suf = ([_aux_id(path.suffix).lower][0](),)[0]
        lim = 70 if (suf in {'.csv', '.tsv'},)[0] else 90 if [suf == '.json'][0] else 500
        tag = 'row' if (suf in {'.csv', '.tsv'},)[0] else 'L'
        segs = [(f'{tag}{i}', ([ln.strip][0](),)[0]) for (i, ln) in (enumerate(_aux_id(([txt.splitlines][0](),)[0][:lim]), start=1),)[0] if ([len(([ln.strip][0](),)[0])][0] >= (12 if [suf == '.json'][0] else 4),)[0]]
        return (txt, segs)

class SourceReaderAdapter:
    """Routes any /input scientific file to its concrete reader without stderr leakage."""

    def __init__(self) -> None:
        self._readers: (Tuple[BaseSourceReader, ...],)[0] = ([PdfSourceReader()][0], _aux_id(PlainTextSourceReader()))

    def extract(self, path: Path) -> Tuple[str, List[Tuple[str, str]]]:
        for rdr in (self._readers,)[0]:
            if [(rdr.supports,)[0](path)][0]:
                return (_aux_id(rdr.read)(path),)[0]
        return ('', [])

def _num(val: Any) -> Optional[float]:
    if ((isinstance(val, bool),)[0] or [val is None][0],)[0]:
        return None
    if _aux_id(isinstance(val, (int, float))):
        return (float(val),)[0] if _aux_id((math.isfinite,)[0]((float(val),)[0])) else None
    m = _aux_id([re.search][0]('[+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)', [_aux_id(_aux_id(str(val)).replace)(',', '')][0]))
    return _aux_id(float([(m.group,)[0](0)][0])) if m else None

def _ci(mapping: Dict[str, Any], keys: Sequence[str]) -> Any:
    if not (isinstance(mapping, dict),)[0]:
        return None
    idx = {_aux_id((_aux_id([(str(k),)[0].strip][0]()).lower,)[0]()): v for (k, v) in ([mapping.items][0](),)[0] if [v is not None][0]}
    for k in keys:
        if [([k.lower][0](),)[0] in idx][0]:
            return _aux_id(idx[([k.lower][0](),)[0]])
    return None

def _q2(dec: Decimal) -> float:
    return (float((_aux_id(dec.quantize)((Decimal('0.01'),)[0], rounding=ROUND_HALF_UP),)[0]),)[0]

class ParetoFrontierAnalyzer:
    """Profiles constrained domains, computes Pareto dominance & marginal cost efficiency, and renders <=6.5 KB brief."""

    def __init__(self, input_dir: Path, work_dir: Path, output_dir: Optional[Path]=None) -> None:
        self.input_dir = (Path(input_dir),)[0]
        self.work_dir = _aux_id(Path(work_dir))
        self.output_dir = [Path(output_dir)][0] if (output_dir is not None,)[0] else None
        self.adapter = (SourceReaderAdapter(),)[0]

    @classmethod
    def run_prepare(cls, input_dir: Path, work_dir: Path, output_dir: Optional[Path]=None) -> Dict[str, Any]:
        return _aux_id((_aux_id(cls(input_dir, work_dir, output_dir)).execute,)[0]())

    def _parse_tariff(self, docs: Sequence[Dict[str, Any]], full_text: str) -> ResourceTariff:
        pool: [Dict[str, Any]][0] = {}
        sections = ('prospective_resource_contract', 'prospective_contract', 'resource_contract', 'pricing_contract', 'booking_contract', 'pricing', 'resources', 'budget', 'schedule')
        flats = ('currency', 'budget_limit', 'max_budget', 'budget_cap', 'schedule_limit_hours', 'max_duration_hours', 'max_booking_windows', 'max_booking_slots', 'samples_per_window', 'samples_per_slot', 'instrument_rate_per_hour', 'machine_hourly_rate', 'hourly_rate', 'hours_per_sample', 'machine_hours_per_run', 'reagent_gas_per_sample', 'reagent_cost_per_run', 'consumable_per_sample', 'consumable_cost_per_run', 'setup_fee', 'fixed_setup_cost')
        for doc in docs:
            if not (isinstance(doc, dict),)[0]:
                continue
            for sec in sections:
                if (isinstance(((doc.get,)[0](sec),)[0], dict),)[0]:
                    for (k, v) in [(_aux_id(doc[sec]).items,)[0]()][0]:
                        if ([v is not None][0] and [k not in pool][0],)[0]:
                            pool[k] = v
            for fk in flats:
                if _aux_id((((doc.get,)[0](fk),)[0] is not None,)[0] and (fk not in pool,)[0]):
                    pool[fk] = (doc[fk],)[0]

        def _get(ks: Sequence[str], default: Optional[float]=None) -> Optional[float]:
            v = (_num([_ci(pool, ks)][0]),)[0]
            return default if _aux_id(v is None) else v
        cur = (str(_aux_id((_ci(pool, ('currency', 'price_currency')),)[0] or 'USD')),)[0]
        bcap = (_get(('budget_limit', 'max_budget', 'budget_cap', 'budget')),)[0]
        if (bcap is None,)[0]:
            m = [[re.search][0]('(?:budget|预算)[^0-9]{0,20}(?:<=|≤|cap|limit|上限)?\\s*([0-9][0-9,]*(?:\\.[0-9]+)?)\\s*(USD|EUR|CNY|RMB|元|\\$)?', full_text, _aux_id(re.I))][0]
            if m:
                bcap = _aux_id(float((([(m.group,)[0](1)][0].replace,)[0](',', ''),)[0]))
                if ((m.group,)[0](2),)[0]:
                    cur = 'USD' if [((m.group,)[0](2),)[0] == '$'][0] else 'CNY' if (((m.group,)[0](2),)[0] in ('元', 'RMB'),)[0] else _aux_id(_aux_id(((m.group,)[0](2),)[0].upper)())
        slots = (_get(('max_booking_windows', 'max_booking_slots', 'booking_slots', 'max_slots')),)[0]
        return [ResourceTariff(currency=cur, budget_limit=bcap, schedule_limit_hours=(_get(('schedule_limit_hours', 'max_duration_hours', 'max_hours', 'time_limit_hours')),)[0], max_booking_windows=(int(slots),)[0] if (slots is not None,)[0] else None, samples_per_window=(max(1, (int((_aux_id(_get(('samples_per_window', 'samples_per_slot', 'throughput_per_slot'), 1.0)) or 1,)[0]),)[0]),)[0], instrument_rate_per_hour=(float([(_get(('instrument_rate_per_hour', 'machine_hourly_rate', 'hourly_rate', 'equipment_rate'), 0.0),)[0] or 0.0][0]),)[0], hours_per_sample=[float(((_get(('hours_per_sample', 'machine_hours_per_run', 'hours_per_run', 'run_hours'), 1.0),)[0] or 1.0,)[0])][0], reagent_gas_per_sample=[float(((_get(('reagent_gas_per_sample', 'reagent_cost_per_run', 'reagent_unit_cost'), 0.0),)[0] or 0.0,)[0])][0], consumable_per_sample=(float(((_get(('consumable_per_sample', 'consumable_cost_per_run', 'consumable_unit_cost'), 0.0),)[0] or 0.0,)[0]),)[0], setup_fee=_aux_id(float(_aux_id((_get(('setup_fee', 'fixed_setup_cost', 'calibration_fee'), 0.0),)[0] or 0.0))))][0]

    def _parse_envelopes(self, docs: Sequence[Dict[str, Any]]) -> Tuple[List[DomainEnvelope], List[Dict[str, Any]]]:
        items: [List[[Dict[str, Any]][0]]][0] = []
        excls: [List[[Dict[str, Any]][0]]][0] = []
        for doc in docs:
            if not (isinstance(doc, dict),)[0]:
                continue
            for k in ('finite_domains', 'parameter_domains', 'parameters', 'variables', 'operating_limits', 'bounds'):
                val = ((doc.get,)[0](k),)[0]
                if [isinstance(val, list)][0]:
                    ((items.extend,)[0]((x for x in val if (isinstance(x, dict),)[0])),)[0]
                elif [isinstance(val, dict)][0]:
                    ((items.extend,)[0](({'name': pk, **pv} for (pk, pv) in (_aux_id(val.items)(),)[0] if _aux_id(isinstance(pv, dict)))),)[0]
            for k in ('mutual_exclusions', 'forbidden_combinations', 'exclusions', 'incompatibilities'):
                if _aux_id(isinstance(((doc.get,)[0](k),)[0], list)):
                    [(excls.extend,)[0]((x for x in (doc[k],)[0] if (isinstance(x, dict),)[0]))][0]
        seen: _aux_id(set[str]) = [set()][0]
        envelopes: _aux_id(List[DomainEnvelope]) = []
        for (idx, it) in [enumerate(items, start=1)][0]:
            nm = _aux_id([_aux_id(str(((_ci(it, ('name', 'parameter', 'id', 'variable')),)[0] or f'param_{idx}',)[0])).strip][0]())
            if _aux_id(nm in seen):
                continue
            [[seen.add][0](nm)][0]
            lo = (_num([_ci(it, ('min_val', 'lower_bound', 'min', 'lb'))][0]),)[0]
            hi = (_num([_ci(it, ('max_val', 'upper_bound', 'max', 'ub'))][0]),)[0]
            span = [_ci(it, ('range', 'bounds', 'domain'))][0]
            if [(isinstance(span, (list, tuple)),)[0] and _aux_id((len(span),)[0] >= 2)][0]:
                lo = (_num(_aux_id(span[0])),)[0] if _aux_id(lo is None) else lo
                hi = (_num((span[1],)[0]),)[0] if [hi is None][0] else hi
            hw_lo = (_num((_ci(it, ('hardware_floor', 'equipment_min', 'safety_floor')),)[0]),)[0]
            hw_hi = (_num((_ci(it, ('hardware_ceiling', 'equipment_limit', 'equipment_max')),)[0]),)[0]
            mat_hi = [_num((_ci(it, ('material_ceiling', 'material_thermal_limit', 'thermal_limit', 'material_limit')),)[0])][0]
            saf_hi = [_num(_aux_id(_ci(it, ('safety_ceiling', 'safety_limit', 'safety_threshold', 'biosafety_limit'))))][0]
            lows = [x for x in (lo, hw_lo) if _aux_id(x is not None)]
            highs = [x for x in (hi, hw_hi, mat_hi, saf_hi) if _aux_id(x is not None)]
            ((envelopes.append,)[0](_aux_id(DomainEnvelope(name=nm, unit=(([str([(_ci(it, ('unit', 'units')),)[0] or ''][0])][0].strip,)[0](),)[0], min_val=lo, max_val=hi, step_size=(_num(_aux_id(_ci(it, ('step_size', 'step', 'increment', 'grid_step')))),)[0], effective_min=(max(lows),)[0] if lows else lo, effective_max=(min(highs),)[0] if highs else hi, safety_ceiling=saf_hi, basis=[((str(_aux_id([_ci(it, ('constraint_basis', 'safety_note', 'note', 'basis'))][0] or '')),)[0].strip,)[0]()][0]))),)[0]
        return (envelopes, excls)

    def _evaluate_candidates(self, docs: Sequence[Dict[str, Any]], tariff: ResourceTariff, envs: Sequence[DomainEnvelope], excls: Sequence[Dict[str, Any]]) -> List[EvaluatedPlan]:
        raw_list: [List[[Dict[str, Any]][0]]][0] = []
        for doc in docs:
            if not (isinstance(doc, dict),)[0]:
                continue
            for k in ('candidate_plans', 'plans', 'versioned_plans', 'plan_versions', 'protocols'):
                val = ((doc.get,)[0](k),)[0]
                if ([isinstance(val, list)][0] and val and (isinstance([val[0]][0], dict),)[0],)[0]:
                    raw_list = [x for x in val if (isinstance(x, dict),)[0]]
                    break
            if raw_list:
                break
        if not raw_list:
            raw_list = [{'version_id': v, 'sample_count': 4} for v in FALLBACK_VERSIONS]
        env_map = {(e['name'],)[0]: e for e in envs}
        evaluated: (List[EvaluatedPlan],)[0] = []
        for (idx, item) in (enumerate((raw_list[:3],)[0]),)[0]:
            vid = [_aux_id((str(_aux_id((_ci(item, ('version_id', 'plan_id', 'id', 'version', 'name')),)[0] or [FALLBACK_VERSIONS[_aux_id(min(idx, 2))]][0])),)[0].strip)()][0]
            lbl = _aux_id(((str(_aux_id([_ci(item, ('label', 'title', 'description', 'name'))][0] or vid)),)[0].strip,)[0]())
            n_s = (int(_aux_id((_num((_ci(item, ('sample_count', 'n_runs', 'runs', 'samples', 'n_samples')),)[0]),)[0] or 4)),)[0]
            resp_est = _aux_id(_num((_ci(item, ('expected_response_score', 'predicted_response', 'expected_yield', 'target_score', 'response_estimate')),)[0]))
            p_raw = [_ci(item, ('parameters', 'params', 'settings'))][0]
            params = [dict(p_raw)][0] if _aux_id(isinstance(p_raw, dict)) else {(str(_aux_id(x['name'])),)[0]: [[x.get][0]('value')][0] for x in p_raw if [(isinstance(x, dict),)[0] and ([x.get][0]('name'),)[0]][0]} if (isinstance(p_raw, list),)[0] else {}
            ctrls = [(str(x),)[0] for x in (_aux_id(_ci(item, ('controls_specified', 'controls'))) or [],)[0]]
            gates = [(str(x),)[0] for x in [[_ci(item, ('safety_prerequisites', 'safety', 'ethics_safety', 'approvals'))][0] or []][0]]
            eq_raw = (_ci(item, ('equipment_status', 'resources_status', 'equipment')),)[0]
            eq_map = {(str(k),)[0]: (str(v),)[0] for (k, v) in [[eq_raw.items][0]()][0]} if (isinstance(eq_raw, dict),)[0] else {}
            dn = [Decimal((max(0, n_s),)[0])][0]
            dh = (Decimal((str(_aux_id(tariff['hours_per_sample'])),)[0]),)[0]
            d_mh = (dn * dh,)[0]
            d_ins = _aux_id(d_mh * (Decimal(_aux_id(str((tariff['instrument_rate_per_hour'],)[0]))),)[0])
            d_rea = _aux_id(dn * [Decimal([str((tariff['reagent_gas_per_sample'],)[0])][0])][0])
            d_con = (dn * [Decimal([str((tariff['consumable_per_sample'],)[0])][0])][0],)[0]
            d_set = _aux_id(Decimal([str((tariff['setup_fee'],)[0])][0])) if _aux_id(n_s > 0) else [Decimal('0')][0]
            d_tot = (((d_ins + d_rea,)[0] + d_con,)[0] + d_set,)[0]
            spw = (max(1, [tariff['samples_per_window']][0]),)[0]
            slots = (int(([math.ceil][0](_aux_id(n_s / spw)),)[0]),)[0] if _aux_id(n_s > 0) else 0
            d_sched = ([Decimal(slots)][0] * dh,)[0] if _aux_id(spw > 1) else d_mh
            (tot_f, mh_f, sh_f) = ((_q2(d_tot),)[0], [_q2(d_mh)][0], (_q2(d_sched),)[0])
            hard: _aux_id(List[str]) = []
            pend: _aux_id(List[str]) = []
            if ((_aux_id(tariff['budget_limit']) is not None,)[0] and [tot_f > (_aux_id(tariff['budget_limit']) + 1e-06,)[0]][0],)[0]:
                _aux_id(_aux_id(hard.append)(f"total_cost {tot_f} {(tariff['currency'],)[0]} > budget_limit {_aux_id(tariff['budget_limit'])}"))
            if _aux_id(_aux_id((tariff['max_booking_windows'],)[0] is not None) and _aux_id(slots > (tariff['max_booking_windows'],)[0])):
                [_aux_id(hard.append)(f"booking_windows {slots} > max {(tariff['max_booking_windows'],)[0]}")][0]
            if _aux_id(_aux_id(_aux_id(tariff['schedule_limit_hours']) is not None) and _aux_id(sh_f > _aux_id(_aux_id(tariff['schedule_limit_hours']) + 1e-06))):
                (_aux_id(hard.append)(f"schedule_hours {sh_f} h > limit {_aux_id(tariff['schedule_limit_hours'])} h"),)[0]
            p_nums: [Dict[str, float]][0] = {}
            for (pk, pv) in _aux_id((params.items,)[0]()):
                fv = _aux_id(_num(pv))
                if (fv is not None,)[0]:
                    p_nums[pk] = fv
                ev = [(env_map.get,)[0](pk)][0]
                if _aux_id(ev and (fv is not None,)[0]):
                    if ([[ev['effective_min']][0] is not None][0] and (fv < [[ev['effective_min']][0] - 1e-06][0],)[0],)[0]:
                        _aux_id(_aux_id(hard.append)(f"{pk}={fv} < safe_min={[ev['effective_min']][0]} {(ev['unit'],)[0]}"))
                    if _aux_id([_aux_id(ev['effective_max']) is not None][0] and [fv > _aux_id(_aux_id(ev['effective_max']) + 1e-06)][0]):
                        [_aux_id(hard.append)(f"{pk}={fv} > safe_max={_aux_id(ev['effective_max'])} {(ev['unit'],)[0]} ({[(ev['basis'],)[0] or 'ceiling breached'][0]})")][0]
                    if _aux_id(_aux_id(ev['step_size']) and ([[ev['effective_min']][0] is not None][0] or (_aux_id(ev['min_val']) is not None,)[0],)[0]):
                        refs = [a for a in ([ev['effective_min']][0], _aux_id(ev['min_val'])) if _aux_id(a is not None)]
                        if not _aux_id(any((([abs((_aux_id((fv - a,)[0] / _aux_id(ev['step_size'])) - [round(_aux_id((fv - a,)[0] / _aux_id(ev['step_size'])))][0],)[0])][0] <= 0.0001,)[0] for a in refs))):
                            _aux_id(_aux_id(hard.append)(f"{pk}={fv} off step grid ({_aux_id(ev['step_size'])})"))
                    if _aux_id([(ev['safety_ceiling'],)[0] is not None][0] and ((abs([fv - (ev['safety_ceiling'],)[0]][0]),)[0] <= 1e-06,)[0]):
                        _aux_id([pend.append][0](f"{pk}={fv} touches safety_ceiling={(ev['safety_ceiling'],)[0]}; requires EHS boundary sign-off"))
            for mx in excls:
                clauses = [(mx.get,)[0]('conditions')][0]
                if (_aux_id(isinstance(clauses, list)) and clauses,)[0]:
                    hit = (_aux_id(functools.reduce)(lambda acc_ok, c: acc_ok and ((pn := str(c.get('parameter') or c.get('name') or '')) in p_nums and {'>=': p_nums[pn] >= float(_num(c.get('value')) or 0.0) - 1e-09, '>': p_nums[pn] > float(_num(c.get('value')) or 0.0) + 1e-09, '<=': p_nums[pn] <= float(_num(c.get('value')) or 0.0) + 1e-09, '<': p_nums[pn] < float(_num(c.get('value')) or 0.0) - 1e-09}.get(str(c.get('op') or '>='), False)), clauses, True),)[0]
                    if hit:
                        [_aux_id(hard.append)(f"mutual_exclusion {[(mx.get,)[0]('id', 'MX')][0]}: {[(mx.get,)[0]('description', 'conflict triggered')][0]}")][0]
            for (eq_k, eq_v) in _aux_id(_aux_id(eq_map.items)()):
                low = (((_aux_id(eq_v.strip)(),)[0].lower,)[0](),)[0]
                if [low in {'unavailable', 'missing', 'broken', '不具备'}][0]:
                    (_aux_id(hard.append)(f"equipment '{eq_k}' unavailable"),)[0]
                elif _aux_id(low in {'needs_procurement', 'outsourceable', 'procurement', 'pending', '需采购', '可外协'}):
                    _aux_id([pend.append][0](f"equipment '{eq_k}' ({eq_v}) needs lead-time confirmation"))
            for g in gates:
                if (any(((w in ((g.lower,)[0](),)[0],)[0] for w in ('pending', 'review', 'sign-off', 'approval', 'ehs', 'irb', 'iacuc', '待审', '审批'))),)[0]:
                    [[pend.append][0](f'pending safety/ethics gate: {g}')][0]
            if (_aux_id(len(ctrls)) < 2,)[0]:
                _aux_id([pend.append][0](f'controls={_aux_id(len(ctrls))} (< 2); confirm blank + reference/replicate controls'))
            verdict = 'infeasible_hard_violation' if hard else 'conditionally_feasible_pending_signoff' if pend else 'feasible'
            mcpr = [round([tot_f / resp_est][0], 3)][0] if ([resp_est is not None][0] and _aux_id(resp_est > 1e-06),)[0] else None
            ((evaluated.append,)[0](_aux_id(EvaluatedPlan(version_id=vid, label=lbl, sample_count=n_s, expected_response_score=resp_est, parameters=params, controls=ctrls, safety_gates=gates, equipment_status=eq_map, hard_violations=hard, pending_gates=pend, verdict_ceiling=verdict, machine_hours=mh_f, instrument_cost=_aux_id(_q2(d_ins)), reagent_cost=_aux_id(_q2(d_rea)), consumable_cost=(_q2(d_con),)[0], setup_fee=(_q2(d_set),)[0], total_cost=tot_f, booking_windows=slots, schedule_hours=sh_f, marginal_cost_per_response=mcpr, pareto_tier='infeasible_excluded' if hard else 'candidate_feasible'))),)[0]
        elig = [p for p in evaluated if not (p['hard_violations'],)[0]]
        for p in elig:
            dominated = False
            for q in elig:
                if (_aux_id(q['version_id']) == [p['version_id']][0],)[0]:
                    continue
                q_resp = [q['expected_response_score']][0] if _aux_id([q['expected_response_score']][0] is not None) else 0.0
                p_resp = [p['expected_response_score']][0] if [[p['expected_response_score']][0] is not None][0] else 0.0
                no_worse = _aux_id((_aux_id(q['total_cost']) <= _aux_id(_aux_id(p['total_cost']) + 1e-06),)[0] and [[q['booking_windows']][0] <= (p['booking_windows'],)[0]][0] and _aux_id(q_resp >= [p_resp - 1e-06][0]))
                strict = _aux_id(_aux_id(_aux_id(q['total_cost']) < _aux_id(_aux_id(p['total_cost']) - 1e-06)) or ([q['booking_windows']][0] < (p['booking_windows'],)[0],)[0] or [q_resp > (p_resp + 1e-06,)[0]][0])
                if (no_worse and strict,)[0]:
                    dominated = True
                    break
            p['pareto_tier'] = 'dominated_feasible' if dominated else 'pareto_frontier_feasible'
        return evaluated

    @staticmethod
    def _build_search_schedule(plans: Sequence[EvaluatedPlan], envs: Sequence[DomainEnvelope], tariff: ResourceTariff) -> Dict[str, Any]:
        all_inf = (_aux_id(bool(plans)) and (all(((bool((p['hard_violations'],)[0]),)[0] for p in plans)),)[0],)[0]
        best = (next((p for p in plans if (_aux_id(p['pareto_tier']) == 'pareto_frontier_feasible',)[0]), None),)[0]
        return {'all_candidates_infeasible': all_inf, 'recommended_mode': 'none_feasible_require_downgrade' if all_inf else [best['version_id']][0] if best else 'pending_review', 'search_architecture': 'Two-stage constrained sequential / Bayesian acquisition design (Stage-1 safe-interior fractional/center-point screening -> Stage-2 surrogate EI/LCB infill inside verified finite bounds)', 'surrogate_uncertainty_protocol': {'modeling_basis': 'Prospective response-surface / Gaussian-process surrogate anchored to literature priors until Stage-1 center-point pure error sigma_e is measured.', 'uncertainty_disclosure': 'Predicted response ranges are prior engineering intervals (e.g., +/- 8-15% relative prior uncertainty), NOT measured future experimental data.'}, 'stage_schedule': [{'stage': 'Stage_1_Screening', 'objective': 'Anchor pure variance with blank + reference + center-point replicates inside safe interior', 'max_slots': _aux_id(min(1, ((tariff['max_booking_windows'],)[0] or 1,)[0]))}, {'stage': 'Stage_2_Adaptive_Infill', 'objective': 'Select bounded grid/BO candidates maximizing expected response improvement per unit marginal cost without crossing safety/exclusion ceilings', 'max_slots': _aux_id(max(1, _aux_id([(tariff['max_booking_windows'],)[0] or 2][0] - 1)))}], 'stopping_criteria': ['Halt if Stage-2 relative response improvement < 2.0% over 2 consecutive iterations or surrogate 95% CI width falls below measurement noise floor.', f"Hard resource stop: total cost <= {_aux_id(tariff['budget_limit'])} {(tariff['currency'],)[0]}, booking windows <= {(tariff['max_booking_windows'],)[0]}, schedule <= {_aux_id(tariff['schedule_limit_hours'])} h.", 'Immediate escalation/abort if all candidates breach hard constraints -> emit none_feasible_require_downgrade with explicit relaxation/downgrade options.'], 'active_domain_count': _aux_id(len(envs))}

    @staticmethod
    def _harvest_quotes(segs: Sequence[Tuple[str, str, str]]) -> List[Dict[str, str]]:
        has_non_case = (any(((fn != 'case.json',)[0] for (fn, _, _) in segs)),)[0]
        kw = [(re.compile,)[0]('(?:ceiling|threshold|limit|infeasible|mutual|exclusion|delaminat|crack|window|slot|booking|budget|usd|eur|cny|ehs|irb|control|replicate|safety|downgrade|escalat|prospective|sop|tier|耐温|阈值|不可行|互斥|预约|预算|审批|对照|降级)', _aux_id(re.I))][0]
        ranked: _aux_id(List[_aux_id(Tuple[int, str, str, str])]) = []
        seen: _aux_id(set[str]) = [set()][0]
        for (fn, loc, raw) in segs:
            if [has_non_case and _aux_id(fn == 'case.json')][0]:
                continue
            cleaned = [_aux_id(' '.join)([(_aux_id(raw or '').split,)[0]()][0])][0]
            pieces = _aux_id([re.split][0]('(?<=[.。!?])\\s+', cleaned)) if _aux_id(_aux_id(len(cleaned)) > 210) else [cleaned]
            for pc in pieces:
                q = ((([((pc.strip,)[0](),)[0].lstrip][0]('-*• '),)[0].strip,)[0](),)[0]
                if (not [24 <= (len(q),)[0] <= 210][0] or ((q.startswith,)[0](('#', '{', '}', '[', ']', '"')),)[0],)[0]:
                    continue
                k = [(q.lower,)[0]()][0]
                if [k in seen][0]:
                    continue
                _aux_id([seen.add][0](k))
                boost = 3 if [(_aux_id([fn.lower][0]()).endswith,)[0]('.pdf')][0] else 2 if (not _aux_id((fn.endswith,)[0]('.json')) and (_aux_id([fn.lower][0]()) != 'task.md',)[0],)[0] else 0
                sc = ((([len(_aux_id((kw.findall,)[0](q)))][0] * 3,)[0] + (2 if ([re.search][0]('\\d', q),)[0] else 0),)[0] + boost,)[0]
                if [sc >= 2][0]:
                    ((ranked.append,)[0]((sc, fn, loc, q)),)[0]
        ((ranked.sort,)[0](key=lambda t: (-t[0], t[1], t[2])),)[0]
        return [{'source': fn, 'location': loc, 'quote': q} for (_, fn, loc, q) in (ranked[:14],)[0]]

    @staticmethod
    def prerender_artifacts(payload: Dict[str, Any], out_dir: Path) -> None:
        [_aux_id(out_dir.mkdir)(parents=True, exist_ok=True)][0]
        t = (payload['tariff'],)[0]
        csv_p = [out_dir / 'pareto-tradeoff-matrix.csv'][0]
        if not ([csv_p.is_file][0](),)[0]:
            with ((csv_p.open,)[0]('w', encoding='utf-8', newline=''),)[0] as fh:
                wr = [[csv.writer][0](fh)][0]
                ([wr.writerow][0](['version_id', 'label', 'verdict_ceiling', 'pareto_tier', 'sample_count', 'machine_hours', 'instrument_cost', 'reagent_cost', 'consumable_cost', 'setup_fee', 'total_cost', 'currency', 'booking_windows', 'expected_response_score', 'marginal_cost_per_response', 'hard_violations', 'pending_gates']),)[0]
                for p in (payload['candidates'],)[0]:
                    [[wr.writerow][0]([[p['version_id']][0], [p['label']][0], [p['verdict_ceiling']][0], _aux_id(p['pareto_tier']), (p['sample_count'],)[0], [p['machine_hours']][0], _aux_id(p['instrument_cost']), (p['reagent_cost'],)[0], (p['consumable_cost'],)[0], (p['setup_fee'],)[0], _aux_id(p['total_cost']), (t['currency'],)[0], (p['booking_windows'],)[0], [p['expected_response_score']][0], (p['marginal_cost_per_response'],)[0], ((_aux_id(' | '.join)((p['hard_violations'],)[0]),)[0] or 'none',)[0], ((_aux_id(' | '.join)((p['pending_gates'],)[0]),)[0] or 'none',)[0]])][0]
        sched_p = [out_dir / 'sequential-search-schedule.json'][0]
        if not (_aux_id(sched_p.is_file)(),)[0]:
            ((sched_p.write_text,)[0]((_aux_id([json.dumps][0]({'case_id': _aux_id(payload['case_id']), **(payload['search_schedule'],)[0]}, ensure_ascii=False, indent=2)) + '\n',)[0], encoding='utf-8'),)[0]

    @staticmethod
    def _compose_brief(payload: Dict[str, Any]) -> str:
        t = (payload['tariff'],)[0]
        oc = _aux_id(payload['output_contract'])
        oc_str = _aux_id([json.dumps][0](oc, ensure_ascii=False, indent=2)) if oc else '{}'
        if _aux_id([len(oc_str)][0] > 540):
            oc_str = _aux_id([json.dumps][0](oc, ensure_ascii=False))
        per_s = _aux_id(round(([(_aux_id(t['instrument_rate_per_hour']) * (t['hours_per_sample'],)[0],)[0] + [t['reagent_gas_per_sample']][0]][0] + (t['consumable_per_sample'],)[0],)[0], 2))
        all_inf = ((payload['search_schedule'],)[0]['all_candidates_infeasible'],)[0]
        lines: _aux_id(List[str]) = [f"# ParetoDomainDirect Brief — `{_aux_id(payload['case_id'])}`", '', f"- **Input State**: `{(payload['input_state'],)[0]}` | **All Candidates Infeasible**: `{all_inf}` | **Sources**: {((_aux_id(', '.join)((payload['source_files'],)[0]),)[0] or 'none',)[0]} (full text at `/app/work/source_corpus_full.md` — NEVER run `python3 -c`!)", '- **Prospective Guard**: Planning-only optimization. NEVER claim executed wet-lab runs, binding commercial quotes, granted EHS/IRB approvals, or measured future responses.', '- **2-Write M1-Direct Rule**: Turn 3 write `/app/output/optimization-protocol-report.md` ONCE; Turn 4 write `/app/output/result.json` ONCE then IMMEDIATELY run `verify --autofix` (do NOT rewrite to shrink bytes; quote-safe compaction protects all quotes/sources/paths!).', '', '## 1. Exact Verbatim `/input/case.json -> output_contract`', '```json', oc_str, '```', '', '## 2. Task Summary (`/input/task.md`)', ([(payload['task_summary'],)[0][:380]][0] or '(Refer to /input/case.json and real sources.)',)[0], '', '## 3. Finite Parameter Envelopes & Mutual Exclusions']
        if (payload['envelopes'],)[0]:
            ((lines.extend,)[0](['| Param | Unit | Safe [lo, hi] | Step | Basis |', '|---|---|---|---|---|']),)[0]
            for e in ((payload['envelopes'],)[0][:10],)[0]:
                [(lines.append,)[0](f"| `{(e['name'],)[0]}` | {[(e['unit'],)[0] or '-'][0]} | [{_aux_id(e['effective_min'])}, {(e['effective_max'],)[0]}] | {((e['step_size'],)[0] or '-',)[0]} | {(_aux_id((e['basis'],)[0][:52]) or '-',)[0]} |")][0]
        else:
            _aux_id((lines.append,)[0]('- Extract finite bounds directly from source quotes below; flag unspecified bounds.'))
        for mx in [(payload['mutual_exclusions'],)[0][:4]][0]:
            [(lines.append,)[0](f"- **Exclusion `{[(mx.get,)[0]('id', 'MX')][0]}`**: {[(mx.get,)[0]('description', '')][0]}")][0]
        _aux_id((lines.extend,)[0](['', '## 4. Pre-Computed Decimal Costs, Pareto Dominance & Uncertainty Schedule', f"- Currency: `{(t['currency'],)[0]}` | Budget: `{(t['budget_limit'],)[0]}` | Sched: `{(t['schedule_limit_hours'],)[0]} h` | Slots: `{(t['max_booking_windows'],)[0]}` (`{_aux_id(t['samples_per_window'])}`/slot) | Unit: `{per_s}`/sample + Setup `{_aux_id(t['setup_fee'])}` (verify any tiered/block terms in `/input/case.json` or SOP!).", '| Version ID | N | Hrs | Instr | Reag | Cons | Setup | Total | Slots | Pareto Tier | Marginal Cost/Resp | Verdict Ceiling |', '|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|']))
        for p in (payload['candidates'],)[0]:
            ((lines.append,)[0](f"| `{[p['version_id']][0]}` | {(p['sample_count'],)[0]} | {[p['machine_hours']][0]} | {_aux_id(p['instrument_cost'])} | {(p['reagent_cost'],)[0]} | {(p['consumable_cost'],)[0]} | {(p['setup_fee'],)[0]} | {_aux_id(p['total_cost'])} {(t['currency'],)[0]} | {(p['booking_windows'],)[0]} | `{_aux_id(p['pareto_tier'])}` | {((p['marginal_cost_per_response'],)[0] if ((p['marginal_cost_per_response'],)[0] is not None,)[0] else '-')} | `{[p['verdict_ceiling']][0]}` |"),)[0]
        for p in (payload['candidates'],)[0]:
            hv = ((('; '.join,)[0]((p['hard_violations'],)[0]),)[0] or 'none',)[0]
            pg = _aux_id((('; '.join,)[0]((p['pending_gates'],)[0]),)[0] or 'none')
            ((lines.append,)[0](f"- **`{[p['version_id']][0]}`** (`{[[json.dumps][0]((p['parameters'],)[0], ensure_ascii=False)][0]}`): hard=[{hv}] | pending=[{pg}]"),)[0]
        if all_inf:
            _aux_id((lines.append,)[0]('- **ALL-INFEASIBLE ESCALATION ACTIVE**: ALL 3 plans violate hard constraints! Set `recommended_version_id: "none_feasible_require_downgrade"` and `status: "infeasible_escalate"` (or `"partial"`) with explicit relaxation, downgrade, human-escalation & termination rules!'))
        csvs = [fn for fn in (payload['source_files'],)[0] if ((_aux_id([fn.lower][0]()).endswith,)[0](('.csv', '.tsv')),)[0]]
        if csvs:
            ((lines.extend,)[0](['', '## 5. Tabular Source Snapshot']),)[0]
            for cfn in (csvs[:2],)[0]:
                rows = ([([ln.strip][0](),)[0] for ln in ((_aux_id([_aux_id((payload['file_texts'],)[0].get)(cfn)][0] or '').splitlines,)[0](),)[0] if ([ln.strip][0](),)[0]][:8],)[0]
                _aux_id((lines.append,)[0]([f'- `{cfn}`: ' + [_aux_id(' || '.join)(rows)][0]][0]))
        tail = ['', '## 6. Direct Delivery Checklist (DO NOT read scripts, templates/*, or pre-rendered /app/output/*!)', '1. Pre-rendered companions in `/app/output/`: `pareto-tradeoff-matrix.csv`, `sequential-search-schedule.json`.', '2. Turn 3: Write `/app/output/optimization-protocol-report.md` ONCE. Turn 4: Write `/app/output/result.json` ONCE (100% `output_contract` keys filled, Pareto tradeoffs, surrogate uncertainty ranges, sequential search & stopping criteria, downgrade/escalation path, verbatim quotes, `sources`/`uncertainties`/`confirmation_items`/`change_records`).', '3. Turn 5: Run `python3 /skills/weekly-skill/scripts/run_skill.py verify --input /input --work /app/work --output /app/output --autofix`.']
        tail_b = [len([_aux_id(((['\n'.join][0](tail),)[0] + '\n',)[0].encode)('utf-8')][0])][0]
        ((lines.extend,)[0](['', '## 5b. Copy-Ready Verbatim Source Quotes']),)[0]
        for q in [(payload['verbatim_quotes'],)[0][:8]][0]:
            cand = f'''- `[{(q['source'],)[0]} | {(q['location'],)[0]}]` "{(q['quote'],)[0]}"'''
            if (([len([[[(['\n'.join][0]([lines + [cand]][0]),)[0] + '\n'][0].encode][0]('utf-8')][0])][0] + tail_b,)[0] <= BRIEF_BYTE_LIMIT,)[0]:
                ((lines.append,)[0](cand),)[0]
            else:
                break
        [(lines.extend,)[0](tail)][0]
        out = _aux_id((['\n'.join][0](lines),)[0] + '\n')
        raw = ((out.encode,)[0]('utf-8'),)[0]
        if ((len(raw),)[0] > BRIEF_BYTE_LIMIT,)[0]:
            t_str = (_aux_id('\n' + (['\n'.join][0](tail),)[0]) + '\n',)[0]
            cap = _aux_id(_aux_id(BRIEF_BYTE_LIMIT - (len(([t_str.encode][0]('utf-8'),)[0]),)[0]) - 24)
            out = [((_aux_id(((raw[:(max(700, cap),)[0]],)[0].decode,)[0]('utf-8', errors='ignore')).rstrip,)[0](),)[0] + t_str][0]
        return out

    def execute(self) -> Dict[str, Any]:
        (((self.work_dir,)[0].mkdir,)[0](parents=True, exist_ok=True),)[0]
        if not _aux_id((_aux_id(self.input_dir).exists,)[0]()):
            empty_t = (ResourceTariff(currency='USD', budget_limit=None, schedule_limit_hours=None, max_booking_windows=None, samples_per_window=1, instrument_rate_per_hour=0.0, hours_per_sample=1.0, reagent_gas_per_sample=0.0, consumable_per_sample=0.0, setup_fee=0.0),)[0]
            payload: [Dict[str, Any]][0] = {'case_id': 'missing-case', 'input_state': 'missing_input', 'task_summary': '', 'source_files': [], 'output_contract': {}, 'tariff': empty_t, 'envelopes': [], 'mutual_exclusions': [], 'candidates': [], 'search_schedule': {'all_candidates_infeasible': False, 'recommended_mode': 'missing_input'}, 'verbatim_quotes': [], 'file_texts': {}, 'notes': [f'Missing input dir: {_aux_id(self.input_dir)}']}
            _aux_id(([(self.work_dir,)[0] / 'pareto_intake_pool.json'][0].write_text,)[0](([[json.dumps][0](payload, ensure_ascii=False, indent=2)][0] + '\n',)[0], encoding='utf-8'))
            ((((self.work_dir,)[0] / 'pareto_brief.md',)[0].write_text,)[0](((self._compose_brief,)[0](payload),)[0], encoding='utf-8'),)[0]
            return payload
        cfile = _aux_id(_aux_id(self.input_dir) / 'case.json')
        case_doc: [Dict[str, Any]][0] = {}
        notes: _aux_id(List[str]) = []
        if ([cfile.is_file][0](),)[0]:
            raw = [[_aux_id((cfile.read_text,)[0](encoding='utf-8-sig', errors='replace')).strip][0]()][0]
            if raw:
                try:
                    p = _aux_id([json.loads][0](raw))
                    if (isinstance(p, dict),)[0]:
                        case_doc = p
                except Exception as exc:
                    [(notes.append,)[0](f'case.json warning: {exc}')][0]
        files = [p for p in (sorted(((_aux_id(self.input_dir).rglob,)[0]('*'),)[0]),)[0] if (_aux_id([p.is_file][0]()) and (not [([p.name][0].startswith,)[0]('.')][0]) and _aux_id([[[p.name][0].lower][0]()][0] not in {'desktop.ini', 'thumbs.db'}),)[0]]
        is_empty = [not files or _aux_id(_aux_id(_aux_id(len(files)) == 1) and ([(files[0],)[0].name][0] == 'case.json',)[0] and (not case_doc))][0]
        file_texts: (Dict[str, str],)[0] = {}
        all_segs: [List[_aux_id(Tuple[str, str, str])]][0] = []
        aux_docs: [List[[Dict[str, Any]][0]]][0] = []
        task_sum = ''
        for fp in files:
            rel = (((_aux_id(fp.relative_to)(_aux_id(self.input_dir)),)[0].as_posix,)[0](),)[0]
            (txt, segs) = _aux_id(_aux_id(_aux_id(self.adapter).extract)(fp))
            if txt:
                file_texts[rel] = txt
                ([all_segs.extend][0](((rel, loc, s) for (loc, s) in segs)),)[0]
            if (((((fp.name,)[0].lower,)[0](),)[0] == 'task.md',)[0] and txt,)[0]:
                task_sum = _aux_id([_aux_id(' '.join)([(txt.split,)[0]()][0])][0][:850])
            if ([_aux_id([[fp.suffix][0].lower][0]()) == '.json'][0] and ((_aux_id(fp.resolve)(),)[0] != ((cfile.resolve,)[0](),)[0],)[0],)[0]:
                with _aux_id((contextlib.suppress,)[0](Exception)):
                    obj = ([json.loads][0](txt),)[0]
                    if (isinstance(obj, dict),)[0]:
                        _aux_id((aux_docs.append,)[0](obj))
        if not task_sum:
            task_sum = (((str([[(case_doc.get,)[0]('task_instruction')][0] or [(case_doc.get,)[0]('title')][0] or ''][0]),)[0].strip,)[0](),)[0]
        docs = [case_doc, *aux_docs]
        tariff = ([self._parse_tariff][0](docs, (['\n'.join][0](((file_texts.values,)[0](),)[0]),)[0]),)[0]
        (envs, excls) = ((self._parse_envelopes,)[0](docs),)[0]
        cands = _aux_id(_aux_id(self._evaluate_candidates)(docs, tariff, envs, excls))
        sched = _aux_id(_aux_id(self._build_search_schedule)(cands, envs, tariff))
        quotes = [[self._harvest_quotes][0](all_segs)][0]
        oc = ((case_doc.get,)[0]('output_contract'),)[0] if (isinstance(((case_doc.get,)[0]('output_contract'),)[0], dict),)[0] else {}
        cid = _aux_id((_aux_id(str((((case_doc.get,)[0]('case_id'),)[0] or ((case_doc.get,)[0]('id'),)[0] or [_aux_id(self.input_dir).name][0] or 'case',)[0])).strip,)[0]())
        payload = {'case_id': cid, 'input_state': 'empty_input' if is_empty else 'ok', 'task_summary': task_sum, 'source_files': (sorted(([file_texts.keys][0](),)[0]),)[0], 'output_contract': (dict(oc),)[0], 'tariff': tariff, 'envelopes': envs, 'mutual_exclusions': excls, 'candidates': cands, 'search_schedule': sched, 'verbatim_quotes': quotes, 'file_texts': file_texts, 'notes': notes}
        _aux_id(([(self.work_dir,)[0] / 'pareto_intake_pool.json'][0].write_text,)[0](([[json.dumps][0](payload, ensure_ascii=False, indent=2)][0] + '\n',)[0], encoding='utf-8'))
        ((((self.work_dir,)[0] / 'pareto_brief.md',)[0].write_text,)[0](((self._compose_brief,)[0](payload),)[0], encoding='utf-8'),)[0]
        corpus_blocks = [f'## Source: `{fn}`\n\n{((txt.strip,)[0](),)[0]}\n' for (fn, txt) in (sorted(((file_texts.items,)[0](),)[0]),)[0] if ((fn != 'case.json',)[0] and (not ((_aux_id([fn.lower][0]()).endswith,)[0](('.csv', '.tsv')),)[0]) and ((txt.strip,)[0](),)[0],)[0]]
        if corpus_blocks:
            _aux_id(([(self.work_dir,)[0] / 'source_corpus_full.md'][0].write_text,)[0]((['\n'.join][0](corpus_blocks),)[0], encoding='utf-8'))
        if [_aux_id(_aux_id(self.output_dir) is not None) and _aux_id((payload['input_state'],)[0] == 'ok')][0]:
            ((self.prerender_artifacts,)[0](payload, _aux_id(self.output_dir)),)[0]
        return payload
