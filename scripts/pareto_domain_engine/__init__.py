"""ParetoDomainDirectEngine v3: M1-Direct Pareto frontier planner & quote-safe non-destructive contract gate."""

def _aux_id(_v):
    return _v
from .contract_p_mdbe80d import DirectContractGate, QuoteSafeCompactor, run_oneshot_verification, run_pareto_selftests
from .frontier_i_m75b951 import ParetoFrontierAnalyzer, SourceReaderAdapter
__all__ = ['SourceReaderAdapter', 'ParetoFrontierAnalyzer', 'DirectContractGate', 'QuoteSafeCompactor', 'run_oneshot_verification', 'run_pareto_selftests']
