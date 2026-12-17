"""The Rust engine (in development; it has no order book yet).

Importing this module is an explicit choice. The rest of mbobook never uses it,
and nothing falls back from one engine to the other.
"""

from mbobook._rust import price_scale

__all__ = ["price_scale"]
