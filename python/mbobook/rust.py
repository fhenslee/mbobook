"""The Rust engine, for replaying many events at once.

It follows the same rules as :class:`mbobook.Market`, which remains the default
and the reference. Importing this module is an explicit choice: the rest of
mbobook never uses it, and nothing falls back from one engine to the other.

It needs numpy; install ``mbobook[rust]``.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import numpy as np
from numpy.typing import NDArray

from mbobook._rust import Market as _Market
from mbobook.batch import EventBatch
from mbobook.book import LevelPair, PriceLevel

__all__ = ["Levels", "Market", "Orders"]


class Levels(NamedTuple):
    """Levels recorded at the ``is_last`` rows of a batch.

    ``rows`` gives the batch row of each record. The other arrays have one row
    per record and one column per depth, best first. Where ``has_bid`` or
    ``has_ask`` is false the book is not that deep, and the values are zero.
    """

    rows: NDArray[np.uint64]
    has_bid: NDArray[np.bool_]
    bid_px: NDArray[np.int64]
    bid_sz: NDArray[np.uint64]
    bid_ct: NDArray[np.uint32]
    has_ask: NDArray[np.bool_]
    ask_px: NDArray[np.int64]
    ask_sz: NDArray[np.uint64]
    ask_ct: NDArray[np.uint32]


class Orders(NamedTuple):
    """Resting orders: bids then asks, best price first, in priority order.

    ``side`` holds character codes, as in :class:`~mbobook.batch.EventBatch`.
    """

    side: NDArray[np.uint8]
    price: NDArray[np.int64]
    order_id: NDArray[np.uint64]
    size: NDArray[np.uint32]
    is_tob: NDArray[np.bool_]


def _levels(recorded: tuple[Any, Any, Any]) -> Levels:
    rows, bids, asks = recorded
    return Levels(rows, *bids, *asks)


def _level(level: tuple[int, int, int] | None) -> PriceLevel | None:
    return None if level is None else PriceLevel(*level)


class Market:
    """Order books across instruments and publishers, updated in batches.

    Splitting a stream into batches of any size gives the same result. If an
    event does not fit its book, the batch stops there with a ``BookError``
    whose ``row`` attribute is the batch row. Earlier rows stay applied, the
    bad row changes nothing, and any levels being recorded are lost.
    """

    def __init__(self) -> None:
        self._market = _Market()

    def apply(self, batch: EventBatch) -> None:
        """Apply every event in ``batch``."""
        self._market.apply(batch)

    def apply_levels(self, batch: EventBatch, depth: int = 1) -> Levels:
        """Apply ``batch`` and record levels at every ``is_last`` row.

        Each record holds the top ``depth`` levels of the one book, for that
        instrument and publisher, that the row belongs to.
        """
        if depth < 1:
            raise ValueError(f"depth must be >= 1, got {depth}")
        return _levels(self._market.apply_levels(batch, depth))

    def apply_bbo(self, batch: EventBatch) -> Levels:
        """Apply ``batch`` and record the best bid and ask at ``is_last`` rows.

        Each record combines all publishers of the row's instrument, like
        :meth:`aggregated_bbo`.
        """
        return _levels(self._market.apply_bbo(batch))

    def publishers(self, instrument_id: int) -> list[int]:
        """Publishers with a book for the instrument, in order of first event."""
        return self._market.publishers(instrument_id)

    def aggregated_bbo(
        self, instrument_id: int
    ) -> tuple[PriceLevel | None, PriceLevel | None]:
        """Best bid and ask across publishers, summed at the best price."""
        bid, ask = self._market.aggregated_bbo(instrument_id)
        return _level(bid), _level(ask)

    def get_snapshot(
        self, instrument_id: int, publisher_id: int, level_count: int = 1
    ) -> list[LevelPair]:
        """The top levels of one book, best first."""
        pairs = self._market.snapshot(instrument_id, publisher_id, level_count)
        if pairs is None:
            return [LevelPair() for _ in range(level_count)]
        return [
            LevelPair(*(bid or (None, 0, 0)), *(ask or (None, 0, 0)))
            for bid, ask in pairs
        ]

    def get_orders(self, instrument_id: int, publisher_id: int) -> Orders | None:
        """Every resting order in one book, or ``None`` if there is no book."""
        orders = self._market.orders(instrument_id, publisher_id)
        return None if orders is None else Orders(*orders)

    def get_queue_pos(
        self, instrument_id: int, publisher_id: int, order_id: int
    ) -> int | None:
        """Size ahead of an order at its price, or ``None`` if it is not there."""
        return self._market.queue_position(instrument_id, publisher_id, order_id)
