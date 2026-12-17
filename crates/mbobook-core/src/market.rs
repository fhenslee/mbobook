//! Order books across instruments and venues.

use std::collections::HashMap;

use crate::book::{Book, BookError, PriceLevel};
use crate::event::Event;

/// One [`Book`] per instrument and publisher.
///
/// Each publisher has its own order IDs, so books are kept apart and combined
/// only when asked for the best bid and ask.
#[derive(Debug, Clone, Default)]
pub struct Market {
    books: HashMap<u32, Vec<(u32, Book)>>,
}

impl Market {
    /// Creates a market with no books.
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Applies an event to the book it belongs to, creating it if needed.
    ///
    /// # Errors
    ///
    /// Returns a [`BookError`] if the event does not fit that book, whose
    /// orders are then left unchanged.
    pub fn apply(&mut self, event: &Event) -> Result<(), BookError> {
        self.apply_to(event).map(|_| ())
    }

    /// Like [`Market::apply`], and returns the book the event went to.
    pub(crate) fn apply_to(&mut self, event: &Event) -> Result<&Book, BookError> {
        let books = self.books.entry(event.instrument_id).or_default();
        let found = books.iter().position(|(id, _)| *id == event.publisher_id);
        let at = found.unwrap_or_else(|| {
            books.push((event.publisher_id, Book::new()));
            books.len() - 1
        });
        let book = &mut books[at].1;
        book.apply(event)?;
        Ok(book)
    }

    /// The book of one instrument on one publisher.
    #[must_use]
    pub fn book(&self, instrument_id: u32, publisher_id: u32) -> Option<&Book> {
        self.books(instrument_id)
            .find(|(id, _)| *id == publisher_id)
            .map(|(_, book)| book)
    }

    /// Every publisher's book for one instrument, in order of first event.
    pub fn books(&self, instrument_id: u32) -> impl Iterator<Item = (u32, &Book)> {
        self.books
            .get(&instrument_id)
            .into_iter()
            .flatten()
            .map(|(id, book)| (*id, book))
    }

    /// The best bid and ask across publishers.
    ///
    /// Sizes and counts are summed over the publishers at the best price.
    #[must_use]
    pub fn aggregated_bbo(&self, instrument_id: u32) -> (Option<PriceLevel>, Option<PriceLevel>) {
        let (mut best_bid, mut best_ask) = (None, None);
        for (_, book) in self.books(instrument_id) {
            let (bid, ask) = book.bbo();
            best_bid = combine(best_bid, bid, |new, best| new > best);
            best_ask = combine(best_ask, ask, |new, best| new < best);
        }
        (best_bid, best_ask)
    }
}

fn combine(
    best: Option<PriceLevel>,
    new: Option<PriceLevel>,
    better: fn(i64, i64) -> bool,
) -> Option<PriceLevel> {
    let (Some(b), Some(n)) = (best, new) else {
        return best.or(new);
    };
    if n.price == b.price {
        Some(PriceLevel {
            price: b.price,
            size: b.size + n.size,
            count: b.count + n.count,
        })
    } else if better(n.price, b.price) {
        new
    } else {
        best
    }
}

#[cfg(test)]
mod tests {
    use super::Market;
    use crate::book::PriceLevel;
    use crate::event::{Action, Event, Side};

    const INSTRUMENT: u32 = 1;

    fn add(side: Side, order_id: u64, price: i64, size: u32, publisher_id: u32) -> Event {
        Event {
            action: Action::Add,
            side: Some(side),
            order_id,
            price: Some(price),
            size,
            instrument_id: INSTRUMENT,
            publisher_id,
            is_tob: false,
            is_last: true,
            is_snapshot: false,
        }
    }

    #[allow(clippy::unnecessary_wraps)] // the queries it is compared with return options
    fn level(price: i64, size: u64, count: u32) -> Option<PriceLevel> {
        Some(PriceLevel { price, size, count })
    }

    fn three_publishers() -> Market {
        let mut market = Market::new();
        for event in [
            add(Side::Bid, 1, 100, 5, 1),
            add(Side::Ask, 2, 102, 4, 1),
            add(Side::Bid, 1, 100, 3, 2), // same ID, other publisher
            add(Side::Bid, 2, 99, 9, 2),
            add(Side::Ask, 3, 101, 6, 2),
            Event {
                is_tob: true,
                ..add(Side::Ask, 0, 101, 10, 3)
            },
        ] {
            market.apply(&event).unwrap();
        }
        market
    }

    #[test]
    fn books_are_per_publisher() {
        let market = three_publishers();
        let bbo = |id| market.book(INSTRUMENT, id).unwrap().bbo();
        assert_eq!(bbo(1), (level(100, 5, 1), level(102, 4, 1)));
        assert_eq!(bbo(2), (level(100, 3, 1), level(101, 6, 1)));
        let ids: Vec<u32> = market.books(INSTRUMENT).map(|(id, _)| id).collect();
        assert_eq!(ids, [1, 2, 3]);
    }

    #[test]
    fn aggregated_bbo_sums_only_at_the_best_price() {
        // Publisher 1's ask of 102 is worse than the best, so it is left out.
        // The top-of-book size counts, but not as an order.
        let expected = (level(100, 8, 2), level(101, 16, 1));
        assert_eq!(three_publishers().aggregated_bbo(INSTRUMENT), expected);
    }

    #[test]
    fn aggregated_bbo_replaces_a_worse_bid_and_keeps_a_better_one() {
        let mut market = three_publishers();
        market.apply(&add(Side::Bid, 7, 101, 1, 3)).unwrap();
        assert_eq!(market.aggregated_bbo(INSTRUMENT).0, level(101, 1, 1));
        market.apply(&add(Side::Bid, 7, 90, 1, 4)).unwrap();
        assert_eq!(market.aggregated_bbo(INSTRUMENT).0, level(101, 1, 1));
    }

    #[test]
    fn unknown_instruments_and_publishers_have_no_book() {
        let market = three_publishers();
        assert!(market.book(INSTRUMENT, 9).is_none());
        assert!(market.book(2, 1).is_none());
        assert_eq!(market.aggregated_bbo(2), (None, None));
    }
}
