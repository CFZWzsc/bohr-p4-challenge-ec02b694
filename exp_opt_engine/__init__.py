"""Clean-room constrained experimental parameter optimization package."""

from .spec_models import (
    AxisGrid,
    BoundClause,
    CoupledInequality,
    ExclusionRule,
    ObjectiveSpec,
    ObservationPoint,
    PlanProposal,
    ResourceSchedule,
    StatusPalette,
    resolve_status_palette,
)

__all__ = [
    "AxisGrid",
    "BoundClause",
    "CoupledInequality",
    "ExclusionRule",
    "ObjectiveSpec",
    "ObservationPoint",
    "PlanProposal",
    "ResourceSchedule",
    "StatusPalette",
    "resolve_status_palette",
]
__version__ = "2.1.0"
