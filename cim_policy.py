"""Editable scores for options that have already passed city eligibility rules."""
from dataclasses import dataclass, fields
import json
from math import isfinite
from pathlib import Path


@dataclass(frozen=True)
class DecisionWeights:
    commute_travel: float = 1.0
    commute_car_minutes: float = 4.0
    commute_bus_minutes: float = 2.0
    commute_mode_change_minutes: float = 0.0
    parking_experience_minutes: float = 4.0
    parking_experience_cap_minutes: float = 8.0
    planned_walk_limit_minutes: float = 45.0
    leisure_minutes: float = 1.0
    leisure_travel: float = 1.0
    public_leisure_bonus: float = 29.0
    job_travel: float = 1.0
    job_quality_bonus: float = 0.0
    shopping_fill_fraction: float = 0.5
    market_travel: float = 1.0
    market_stock_bonus: float = 0.0
    service_travel: float = 1.0
    service_staff_bonus: float = 0.0
    housing_quality: float = 0.15
    housing_food_access: float = 0.4
    housing_work_access: float = 0.3
    housing_care_access: float = 0.15

    def __post_init__(self):
        for setting in fields(self):
            value = getattr(self, setting.name)
            if type(value) not in (int, float) or not isfinite(value) or value < 0:
                raise ValueError(f'{setting.name} must be a nonnegative finite number')
        if not 0 <= self.shopping_fill_fraction <= 1:
            raise ValueError('shopping_fill_fraction must be between 0 and 1')
        if self.planned_walk_limit_minutes <= 0:
            raise ValueError('planned_walk_limit_minutes must be positive')
        if not isfinite(sum(self.housing_weights)) or not any(self.housing_weights):
            raise ValueError('Housing weights need a finite positive total')

    @classmethod
    def load(cls, path=None):
        if path is None:
            return cls()
        raw = json.loads(Path(path).read_text())
        if not isinstance(raw, dict):
            raise ValueError('Civilian decision weights must be a JSON object')
        unknown = sorted(raw.keys() - {setting.name for setting in fields(cls)})
        if unknown:
            raise ValueError(f'Unknown civilian decision weights: {", ".join(unknown)}')
        return cls(**raw)

    def commute_score(self, kind, travel_minutes, current_mode, parking_count):
        remembered_parking = min(self.parking_experience_cap_minutes,
                                 parking_count * self.parking_experience_minutes)
        cost = travel_minutes * self.commute_travel
        cost += {'walk': 0, 'bus': self.commute_bus_minutes,
                 'car': self.commute_car_minutes + remembered_parking}[kind]
        if kind != current_mode:
            cost += self.commute_mode_change_minutes
        return cost

    def leisure_score(self, kind, duration, travel, likes_going_out):
        benefit = duration * self.leisure_minutes - travel * self.leisure_travel
        if kind == 'public' and likes_going_out:
            benefit += self.public_leisure_bonus
        return benefit

    @property
    def housing_weights(self):
        return self.housing_quality, self.housing_food_access, self.housing_work_access, self.housing_care_access

    def housing_score(self, quality, food_access, work_access, care_access):
        weights = self.housing_weights
        values = quality, food_access, work_access, care_access
        total = sum(weights)
        return sum(weight / total * value for weight, value in zip(weights, values))
