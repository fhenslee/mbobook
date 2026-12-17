//! Limit order book reconstruction from market-by-order events.
//!
//! This crate has no Python dependency and knows no vendor formats. The Python
//! bindings live in `mbobook-py`. The behaviour matches the Python engine in
//! `python/mbobook/book.py`, which is the reference.
//!
//! ```
//! use mbobook_core::{Action, Event, Market, Side};
//!
//! let mut market = Market::new();
//! market.apply(&Event {
//!     action: Action::Add,
//!     side: Some(Side::Bid),
//!     order_id: 1,
//!     price: Some(100),
//!     size: 5,
//!     instrument_id: 7,
//!     publisher_id: 1,
//!     is_tob: false,
//!     is_last: true,
//!     is_snapshot: false,
//! })?;
//! let (bid, ask) = market.aggregated_bbo(7);
//! assert_eq!(bid.map(|level| (level.price, level.size)), Some((100, 5)));
//! assert!(ask.is_none());
//! # Ok::<(), mbobook_core::BookError>(())
//! ```

mod book;
mod event;
mod market;
mod mbp;

pub use book::{Book, BookError, LevelPair, Order, PriceLevel};
pub use event::{Action, Event, PRICE_SCALE, Side};
pub use market::Market;
pub use mbp::{MbpBuilder, MbpUpdate};
