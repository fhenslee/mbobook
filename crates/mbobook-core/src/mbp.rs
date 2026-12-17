//! Market-by-price updates generated from market-by-order events.
//!
//! This is a port of `python/mbobook/mbp.py`, whose module documentation states
//! the emission rules and how they were found. The rules are observed vendor
//! behaviour, not a published specification, and known to be incomplete for
//! closing records.

use std::collections::HashMap;

use crate::book::{Book, BookError, LevelPair};
use crate::event::{Action, Event, Side};
use crate::market::Market;

/// Levels that must be unchanged for a closing record, whatever the depth.
const CLOSING_DEPTH: usize = 10;

/// One market-by-price record.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct MbpUpdate<'a> {
    /// The action of the event the record describes.
    pub action: Action,
    /// The side that changed, or `None` if both or neither did.
    pub side: Option<Side>,
    /// The price of the event the record describes.
    pub price: Option<i64>,
    /// The size of the event the record describes.
    pub size: u32,
    /// Index of the shallowest level that changed.
    pub depth: usize,
    /// The top levels, best first.
    pub levels: &'a [LevelPair],
}

/// How the top levels compare with the reference state.
enum Change {
    /// There is no reference yet.
    First,
    Same,
    /// The shallowest changed level, and the side that changed there.
    At(usize, Option<Side>),
}

/// What the builder remembers about one book.
#[derive(Debug, Clone, Default)]
struct State {
    /// The reference: the top levels at the last end of event or trade.
    last: Option<Vec<LevelPair>>,
    /// Spare buffer, swapped with `last` so that nothing is allocated.
    spare: Vec<LevelPair>,
    /// The latest order or fill event not marked `is_last`. It is kept across
    /// events.
    held: Option<Event>,
    /// Whether the event in progress contains a trade.
    traded: bool,
    /// The top [`CLOSING_DEPTH`] levels at that trade.
    at_trade: Vec<LevelPair>,
}

impl State {
    /// Makes the book's top levels the new reference and compares it with the
    /// old one.
    fn advance(&mut self, book: &Book, depth: usize) -> Change {
        let mut now = std::mem::take(&mut self.spare);
        now.clear();
        now.extend(book.pairs(depth));
        let change = self.last.as_ref().map_or(Change::First, |last| {
            let mut levels = last.iter().zip(&now);
            match levels.position(|(old, new)| old != new) {
                None => Change::Same,
                Some(i) => {
                    let side = match (last[i].bid != now[i].bid, last[i].ask != now[i].ask) {
                        (true, false) => Some(Side::Bid),
                        (false, true) => Some(Side::Ask),
                        _ => None,
                    };
                    Change::At(i, side)
                }
            }
        });
        self.spare = self.last.replace(now).unwrap_or_default();
        change
    }

    fn update(&self, event: &Event, side: Option<Side>, depth: usize) -> MbpUpdate<'_> {
        MbpUpdate {
            action: event.action,
            side,
            price: event.price,
            size: event.size,
            depth,
            levels: self.last.as_deref().unwrap_or_default(),
        }
    }

    /// Whether an end-of-event marker that changed nothing still publishes.
    ///
    /// This is the one rule known to differ between vendor files, so it is kept
    /// apart from the others.
    fn closes(&self, marker: &Event, traded: bool, book: &Book) -> bool {
        marker.action == Action::None
            && traded
            && book.pairs(CLOSING_DEPTH).eq(self.at_trade.iter().copied())
    }
}

/// Turns market-by-order events into market-by-price updates.
#[derive(Debug, Clone)]
pub struct MbpBuilder {
    depth: usize,
    market: Market,
    states: HashMap<(u32, u32), State>,
}

impl MbpBuilder {
    /// Creates a builder for the top `depth` levels.
    ///
    /// # Panics
    ///
    /// Panics if `depth` is zero.
    #[must_use]
    pub fn new(depth: usize) -> Self {
        assert!(depth > 0, "depth must be at least 1");
        Self {
            depth,
            market: Market::new(),
            states: HashMap::new(),
        }
    }

    /// The books behind the updates.
    #[must_use]
    pub fn market(&self) -> &Market {
        &self.market
    }

    /// Applies an event and returns the update it publishes, if any.
    ///
    /// # Errors
    ///
    /// Returns a [`BookError`] if the event does not fit the book. Nothing is
    /// changed.
    pub fn apply(&mut self, event: &Event) -> Result<Option<MbpUpdate<'_>>, BookError> {
        let book = self.market.apply_to(event)?;
        let key = (event.instrument_id, event.publisher_id);
        let state = self.states.entry(key).or_default();

        if event.is_snapshot {
            if !event.is_last {
                return Ok(None);
            }
            state.advance(book, self.depth);
            return Ok(Some(state.update(event, None, 0)));
        }
        if event.action == Action::Trade {
            state.advance(book, self.depth);
            state.traded = !event.is_last;
            if state.traded {
                state.at_trade.clear();
                state.at_trade.extend(book.pairs(CLOSING_DEPTH));
            }
            return Ok(Some(state.update(event, event.side, 0)));
        }
        if !event.is_last {
            if event.action != Action::None {
                state.held = Some(*event);
            }
            return Ok(None);
        }

        let traded = std::mem::take(&mut state.traded);
        let change = state.advance(book, self.depth);
        let source = match event.action {
            Action::Fill => return Ok(None),
            Action::None => state.held,
            _ => Some(*event),
        };
        let Some(source) = source else {
            return Ok(None); // a marker, with nothing to describe yet
        };
        Ok(match change {
            Change::First => Some(state.update(&source, source.side, 0)),
            Change::At(depth, side) => Some(state.update(&source, side, depth)),
            Change::Same => state
                .closes(event, traded, book)
                .then(|| state.update(&source, source.side, 0)),
        })
    }
}

#[cfg(test)]
mod tests {
    //! The Python suite runs every emission rule against this builder. These
    //! tests cover the rules that interact.

    use super::MbpBuilder;
    use crate::event::{Action, Event, Side};

    fn ev(action: Action, side: Side, order_id: u64, price: i64, size: u32) -> Event {
        Event {
            action,
            side: Some(side),
            order_id,
            price: Some(price),
            size,
            instrument_id: 7,
            publisher_id: 1,
            is_tob: false,
            is_last: true,
            is_snapshot: false,
        }
    }

    fn more(event: Event) -> Event {
        Event {
            is_last: false,
            ..event
        }
    }

    const MARKER: Event = Event {
        action: Action::None,
        side: None,
        order_id: 0,
        price: None,
        size: 0,
        instrument_id: 7,
        publisher_id: 1,
        is_tob: false,
        is_last: true,
        is_snapshot: false,
    };

    /// Action, side, price, size and depth.
    type Fields = (Action, Option<Side>, Option<i64>, u32, usize);

    fn apply(builder: &mut MbpBuilder, event: Event) -> Option<Fields> {
        let update = builder.apply(&event).unwrap();
        update.map(|u| (u.action, u.side, u.price, u.size, u.depth))
    }

    fn seeded(depth: usize) -> MbpBuilder {
        let mut builder = MbpBuilder::new(depth);
        apply(&mut builder, ev(Action::Add, Side::Bid, 1, 100, 5));
        apply(&mut builder, ev(Action::Add, Side::Ask, 2, 101, 3));
        builder
    }

    #[test]
    fn a_change_publishes_only_at_the_end_of_the_event() {
        let mut b = seeded(1);
        let cancel = ev(Action::Cancel, Side::Bid, 1, 100, 2);
        assert_eq!(apply(&mut b, more(cancel)), None);
        let expected = (Action::Cancel, Some(Side::Bid), Some(100), 2, 0);
        assert_eq!(apply(&mut b, MARKER), Some(expected));
        assert_eq!(apply(&mut b, MARKER), None);
    }

    #[test]
    fn depth_and_side_come_from_the_shallowest_change() {
        let mut b = seeded(3);
        assert_eq!(
            apply(&mut b, more(ev(Action::Add, Side::Bid, 3, 99, 1))),
            None
        );
        let update = apply(&mut b, ev(Action::Add, Side::Ask, 4, 103, 1));
        let expected = (Action::Add, None, Some(103), 1, 1);
        assert_eq!(update, Some(expected));
        let update = apply(&mut b, ev(Action::Add, Side::Ask, 5, 104, 1));
        let expected = (Action::Add, Some(Side::Ask), Some(104), 1, 2);
        assert_eq!(update, Some(expected));
    }

    #[test]
    fn closing_record_repeats_the_held_event_after_a_trade() {
        let mut b = seeded(1);
        apply(&mut b, more(ev(Action::Cancel, Side::Bid, 1, 100, 2)));
        apply(&mut b, MARKER);
        let trade = ev(Action::Trade, Side::Ask, 9, 100, 4);
        assert!(apply(&mut b, more(trade)).is_some());
        let closing = (Action::Cancel, Some(Side::Bid), Some(100), 2, 0);
        assert_eq!(apply(&mut b, MARKER), Some(closing));
    }

    #[test]
    fn no_closing_record_if_a_level_below_the_output_depth_changed() {
        let mut b = seeded(1);
        assert!(apply(&mut b, more(ev(Action::Trade, Side::Ask, 9, 100, 4))).is_some());
        assert_eq!(
            apply(&mut b, more(ev(Action::Add, Side::Bid, 3, 99, 1))),
            None
        );
        assert_eq!(apply(&mut b, MARKER), None);
    }

    #[test]
    fn a_rejected_event_changes_nothing() {
        let mut b = seeded(1);
        assert!(b.apply(&ev(Action::Cancel, Side::Bid, 9, 100, 1)).is_err());
        assert!(
            b.apply(&more(ev(Action::Cancel, Side::Bid, 9, 100, 1)))
                .is_err()
        );
        assert_eq!(apply(&mut b, MARKER), None); // the bad event was not held
    }
}
