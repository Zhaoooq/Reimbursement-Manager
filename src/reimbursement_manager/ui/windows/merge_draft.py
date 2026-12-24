"""Transient screenshot arrangement. Only the accepted result leaves the dialog."""
from __future__ import annotations

from itertools import zip_longest

from reimbursement_manager.domain.payment_merge import MergeGroup
from reimbursement_manager.services.payment_screenshot_merge_service import MergeInputs


def missing(group: MergeGroup) -> str:
    if not group.orders:
        return "缺订单图" if group.payments else "空组"
    return "" if group.payments else "缺支付图"


class MergeDraft:
    def __init__(self, inputs: MergeInputs) -> None:
        self.uploaded = inputs.combined_group()
        self.index = 0
        self.history: list[tuple[tuple[MergeGroup, ...], int]] = []
        # A stored plan can refer to removed files. Keep surviving originals
        # in their original column/order and include new uploads exactly once.
        orders, payments = set(self.uploaded.orders), set(self.uploaded.payments)
        groups = [MergeGroup(tuple(k for k in g.orders if k in orders),
                             tuple(k for k in g.payments if k in payments))
                  for g in inputs.saved_groups]
        assigned = {k for g in groups for k in (*g.orders, *g.payments)}
        extra = MergeGroup(tuple(k for k in self.uploaded.orders if k not in assigned),
                           tuple(k for k in self.uploaded.payments if k not in assigned))
        if extra.orders or extra.payments:
            if len(groups) == 1 and min(len(orders), len(payments)) == 1:
                saved = groups[0]
                groups[0] = MergeGroup(saved.orders + extra.orders, saved.payments + extra.payments)
            else:
                groups.append(extra)
        self.groups = tuple(groups) or (self.uploaded,)

    @property
    def current(self) -> MergeGroup:
        return self.groups[self.index]

    def _change(self, groups: tuple[MergeGroup, ...], index: int) -> None:
        if groups != self.groups:
            self.history.append((self.groups, self.index))
            self.groups = groups
        self.index = index

    def undo(self) -> None:
        if self.history:
            self.groups, self.index = self.history.pop()

    def add(self) -> None:
        self._change((*self.groups, MergeGroup((), ())), len(self.groups))

    def remove_empty(self) -> None:
        if len(self.groups) > 1 and not self.current.orders and not self.current.payments:
            self._change(self.groups[:self.index] + self.groups[self.index + 1:], max(0, self.index - 1))

    def combine(self) -> None:
        self._change((MergeGroup(tuple(k for g in self.groups for k in g.orders),
                                 tuple(k for g in self.groups for k in g.payments)),), 0)

    def pair(self) -> None:
        pairs = tuple(MergeGroup((left,) if left else (), (right,) if right else ())
                      for left, right in zip_longest(self.uploaded.orders, self.uploaded.payments))
        if pairs:
            self._change(pairs, 0)

    def move(self, key: str, target: int, position: int | None = None) -> None:
        """An item can change its position or group, never its material type."""
        groups = list(self.groups)
        if target == len(groups):
            groups.append(MergeGroup((), ()))
        if key not in self.current.orders + self.current.payments or not 0 <= target < len(groups):
            return
        order = key in self.current.orders
        source = self.current
        groups[self.index] = MergeGroup(tuple(k for k in source.orders if k != key),
                                        tuple(k for k in source.payments if k != key))
        dest = groups[target]
        keys = list(dest.orders if order else dest.payments)
        keys.insert(len(keys) if position is None else position, key)
        groups[target] = MergeGroup(tuple(keys), dest.payments) if order else MergeGroup(dest.orders, tuple(keys))
        self._change(tuple(groups), target)
