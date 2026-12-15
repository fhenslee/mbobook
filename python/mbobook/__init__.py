"""Limit order book reconstruction from market-by-order events.

The core (``Book``, ``Market``, ``MboEvent``, ``MbpBuilder``) has no vendor
dependencies.
Vendor adapters live in submodules, e.g. ``mbobook.databento``.
"""

from mbobook.book import (
    Book,
    BookError,
    LevelOrders,
    LevelPair,
    Market,
    Order,
    PriceLevel,
)
from mbobook.event import PRICE_SCALE, Action, MboEvent, Side
from mbobook.mbp import MbpBuilder, MbpUpdate

__version__ = "0.1.0.dev0"

__all__ = [
    "PRICE_SCALE",
    "Action",
    "Book",
    "BookError",
    "LevelOrders",
    "LevelPair",
    "Market",
    "MboEvent",
    "MbpBuilder",
    "MbpUpdate",
    "Order",
    "PriceLevel",
    "Side",
]
