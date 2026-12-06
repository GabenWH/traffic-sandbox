"""Typed, engine-owned contracts for CIM choices and ordered itineraries."""
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Callable


class PlannerMode(StrEnum):
    WEIGHTED = 'weighted'
    HYBRID = 'hybrid'
    MODEL_ALL = 'model-all'


class ItineraryActivity(StrEnum):
    STAY = 'stay'
    MEAL = 'meal'
    CARE = 'care'


@dataclass(frozen=True)
class CimAction:
    id: str
    kind: str
    details: str
    travel_minutes: float = 0
    relaxation_minutes: int = 0
    target: str | None = None
    step: int = 0
    activity: ItineraryActivity | None = None
    vehicle: str | None = None


@dataclass(frozen=True)
class DecisionContext:
    request_id: str
    decision: str
    participants: tuple[int, ...]
    clock: float
    facts: dict
    actions: tuple[CimAction, ...]
    weighted_plan: tuple[str, ...]
    special: bool = False
    model_required: bool = False

    def prompt(self):
        return asdict(self)


@dataclass(frozen=True)
class CimPlan:
    request_id: str
    actions: tuple[str, ...]

    def validate(self, context):
        if self.request_id != context.request_id:
            raise ValueError('Stale CIM decision request')
        if self.actions == () and context.model_required:
            return ()
        offered = {action.id: action for action in context.actions}
        if (len(self.actions) != len(context.weighted_plan)
                or len(set(self.actions)) != len(self.actions)
                or any(type(key) is not str or key not in offered for key in self.actions)):
            raise ValueError('Expected one offered action per plan step')
        selected = tuple(offered[key] for key in self.actions)
        if any(action.step != step for step, action in enumerate(selected)):
            raise ValueError('CIM actions must follow goal order')
        return selected


@dataclass
class PendingDecision:
    future: object
    finish: Callable
    started: float
