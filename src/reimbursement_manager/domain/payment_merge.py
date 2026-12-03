from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json


@dataclass(frozen=True)
class MergeGroup:
    """Ordered SHA256s of the original screenshots in the two columns."""

    orders: tuple[str, ...]
    payments: tuple[str, ...]

    def as_dict(self) -> dict[str, list[str]]:
        return {"orders": list(self.orders), "payments": list(self.payments)}

    @classmethod
    def from_dict(cls, data: dict[str, list[str]]) -> MergeGroup:
        return cls(tuple(data["orders"]), tuple(data["payments"]))

    @property
    def key(self) -> str:
        return sha256(json.dumps(self.as_dict(), separators=(",", ":")).encode()).hexdigest()
