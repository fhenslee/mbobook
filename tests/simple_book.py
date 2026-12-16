"""A deliberately simple order book, used to check the real one.

It keeps one flat list of orders in priority order and recomputes every answer
from it. It is slow, and shares no code with ``mbobook.book``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from mbobook.event import MboEvent


class Rejected(Exception):
    """The event does not fit the book."""


@dataclass(frozen=True)
class Resting:
    order_id: int
    side: str
    price: int
    size: int
    is_tob: bool


class SimpleBook:
    def __init__(self) -> None:
        self.orders: list[Resting] = []  # oldest priority first
        self.replaced: set[int] = set()  # removed by a top-of-book update

    def copy(self) -> SimpleBook:
        new = SimpleBook()
        new.orders, new.replaced = list(self.orders), set(self.replaced)
        return new

    # ---- events ----------------------------------------------------------

    def apply(self, e: MboEvent) -> None:
        if e.action in "TFN":
            return
        if e.action == "R":
            self.orders, self.replaced = [], set()
            return
        if e.side not in ("A", "B"):
            raise Rejected("no side")
        if e.is_tob:
            self._top_of_book(e)
            return
        if e.price is None:
            raise Rejected("no price")
        if e.order_id in self.replaced:
            raise Rejected("order was replaced by a top-of-book update")
        old = self.find(e.order_id)
        new = Resting(e.order_id, e.side, e.price, e.size, False)
        if e.action == "A":
            if old is not None:
                raise Rejected("duplicate order")
            self.orders.append(new)
        elif e.action == "C":
            if old is None:
                raise Rejected("unknown order")
            if (old.side, old.price) != (e.side, e.price) or e.size > old.size:
                raise Rejected("cancel does not match the order")
            left = replace(old, size=old.size - e.size)
            self._swap(old, left if left.size else None)
        elif old is None:
            self.orders.append(new)
        elif old.side != e.side:
            raise Rejected("order changed side")
        elif old.price == e.price and e.size <= old.size:
            self._swap(old, new)
        else:
            self._swap(old, None)
            self.orders.append(new)

    def _top_of_book(self, e: MboEvent) -> None:
        if e.action != "A":
            raise Rejected("top-of-book updates are adds")
        gone = [o for o in self.orders if o.side == e.side]
        self.replaced |= {o.order_id for o in gone if not o.is_tob}
        self.orders = [o for o in self.orders if o.side != e.side]
        if e.price is not None:
            self.orders.append(Resting(e.order_id, e.side, e.price, e.size, True))

    def _swap(self, old: Resting, new: Resting | None) -> None:
        i = self.orders.index(old)
        self.orders[i : i + 1] = [] if new is None else [new]

    # ---- questions -------------------------------------------------------

    def find(self, order_id: int) -> Resting | None:
        for o in self.orders:
            if o.order_id == order_id and not o.is_tob:
                return o
        return None

    def queue(self, side: str, price: int) -> list[Resting]:
        return [o for o in self.orders if (o.side, o.price) == (side, price)]

    def levels(self, side: str) -> list[tuple[int, int, int]]:
        """(price, size, count), best first."""
        prices = {o.price for o in self.orders if o.side == side}
        return [
            (
                px,
                sum(o.size for o in self.queue(side, px)),
                sum(not o.is_tob for o in self.queue(side, px)),
            )
            for px in sorted(prices, reverse=side == "B")
        ]

    def size_ahead(self, order_id: int) -> int | None:
        order = self.find(order_id)
        if order is None:
            return None
        queue = self.queue(order.side, order.price)
        return sum(o.size for o in queue[: queue.index(order)])
