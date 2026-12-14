from dataclasses import dataclass
from decimal import Decimal
from typing import Any

D = Decimal

@dataclass(frozen=True)
class RateEvent:
    metal: str
    purity: str
    rate_per_gram: Decimal
    effective_at: str

@dataclass(frozen=True)
class CatalogueItem:
    tag_id: str
    metal: str
    purity: str
    gross_weight: Decimal
    stone_weight: Decimal
    making_type: str
    making_value: Decimal
    wastage_percent: Decimal
    stone_value: Decimal
    huid: str
    handcrafted: bool

    @property
    def net_weight(self) -> Decimal:
        return self.gross_weight - self.stone_weight

def dec(value: Any, field: str = "value") -> Decimal:
    try:
        result = Decimal(str(value))
    except Exception as exc:
        raise ValueError(f"{field} must be a valid number") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result

def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))

def json_decimal(value: Decimal) -> str:
    return format(value, "f")
