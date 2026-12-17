//! The canonical event consumed by the book.

/// Prices are fixed-point integers: `price / PRICE_SCALE` is the native price.
pub const PRICE_SCALE: i64 = 1_000_000_000;

/// What an event does.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Action {
    /// Insert a new order, or replace a side if the event is top-of-book.
    Add,
    /// Remove some or all of an order.
    Cancel,
    /// Change an order's price, size or both.
    Modify,
    /// Remove every order.
    Clear,
    /// An aggressing order traded. Does not change the book.
    Trade,
    /// A resting order was filled. Does not change the book.
    Fill,
    /// No action. Does not change the book.
    None,
}

/// A side of the book.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Side {
    /// Buy orders.
    Bid,
    /// Sell orders.
    Ask,
}

/// One order-level event.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Event {
    /// What the event does.
    pub action: Action,
    /// Which side it acts on. `None` is valid only for actions that do not
    /// change individual orders.
    pub side: Option<Side>,
    /// The order's ID, unique within one book.
    pub order_id: u64,
    /// Fixed-point price, or `None` if the venue sent none. A top-of-book add
    /// without a price means that side of the book is empty.
    pub price: Option<i64>,
    /// Order size, or the size removed by a cancel.
    pub size: u32,
    /// The instrument the event belongs to.
    pub instrument_id: u32,
    /// The venue that published the event.
    pub publisher_id: u32,
    /// A top-of-book update from a venue that does not publish individual
    /// orders. It replaces the whole side and is not counted as an order.
    pub is_tob: bool,
    /// The last event of an exchange event, after which the book is consistent.
    pub is_last: bool,
    /// Part of a replay of the book's state, not a new change.
    pub is_snapshot: bool,
}
