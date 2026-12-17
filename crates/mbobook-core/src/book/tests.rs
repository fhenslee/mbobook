//! Ports of the Python book tests, and the exhaustive small-book search.

use std::collections::HashSet;

use Side::{Ask, Bid};

use super::simple::SimpleBook;
use super::{Book, BookError, Level, LevelPair, NIL, Order, PriceLevel, Slot};
use crate::event::{Action, Event, Side};

const SIDES: [Side; 2] = [Bid, Ask];

fn ev(action: Action, side: Side, order_id: u64, price: i64, size: u32) -> Event {
    Event {
        action,
        side: Some(side),
        order_id,
        price: Some(price),
        size,
        instrument_id: 1,
        publisher_id: 1,
        is_tob: false,
        is_last: true,
        is_snapshot: false,
    }
}

fn add(side: Side, id: u64, price: i64, size: u32) -> Event {
    ev(Action::Add, side, id, price, size)
}

fn cancel(side: Side, id: u64, price: i64, size: u32) -> Event {
    ev(Action::Cancel, side, id, price, size)
}

fn modify(side: Side, id: u64, price: i64, size: u32) -> Event {
    ev(Action::Modify, side, id, price, size)
}

fn top_of_book(side: Side, price: Option<i64>, size: u32) -> Event {
    Event {
        price,
        is_tob: true,
        ..add(side, 0, 0, size)
    }
}

fn book_with(events: &[Event]) -> Book {
    let mut book = Book::new();
    for event in events {
        book.apply(event).unwrap();
    }
    book
}

fn queue(book: &Book, side: Side, price: i64) -> Vec<(u64, u32)> {
    let orders = book.queue(side, price);
    orders.map(|o| (o.order_id, o.size)).collect()
}

#[allow(clippy::unnecessary_wraps)] // the queries it is compared with return options
fn level(price: i64, size: u64, count: u32) -> Option<PriceLevel> {
    Some(PriceLevel { price, size, count })
}

// ---- add and cancel ---------------------------------------------------------

#[test]
fn add_creates_level_and_order() {
    let book = book_with(&[add(Bid, 1, 100, 5), add(Ask, 2, 101, 7)]);
    assert_eq!(book.bbo(), (level(100, 5, 1), level(101, 7, 1)));
    let order = book.order(1).unwrap();
    assert_eq!((order.side, order.price, order.size), (Bid, 100, 5));
}

#[test]
fn add_appends_in_priority_order() {
    let book = book_with(&[add(Bid, 1, 100, 5), add(Bid, 2, 100, 3)]);
    assert_eq!(queue(&book, Bid, 100), [(1, 5), (2, 3)]);
    assert_eq!(book.level_at(Bid, 100), level(100, 8, 2));
    assert_eq!(book.queue_position(2), Some(5));
}

#[test]
fn partial_cancel_reduces_size_and_keeps_the_order() {
    let book = book_with(&[
        add(Bid, 1, 100, 5),
        add(Bid, 2, 100, 3),
        cancel(Bid, 1, 100, 2),
    ]);
    assert_eq!(queue(&book, Bid, 100), [(1, 3), (2, 3)]);
    assert_eq!(book.level_at(Bid, 100), level(100, 6, 2));
}

#[test]
fn full_cancel_removes_the_order_and_an_empty_level() {
    let book = book_with(&[add(Bid, 1, 100, 5), cancel(Bid, 1, 100, 5)]);
    assert_eq!(book.order(1), None);
    assert_eq!(book.level_at(Bid, 100), None);
    assert_eq!(book.bbo(), (None, None));
}

#[test]
fn full_cancel_keeps_a_level_with_other_orders() {
    let book = book_with(&[
        add(Bid, 1, 100, 5),
        add(Bid, 2, 100, 3),
        cancel(Bid, 1, 100, 5),
    ]);
    assert_eq!(queue(&book, Bid, 100), [(2, 3)]);
    assert_eq!(book.level_at(Bid, 100), level(100, 3, 1));
}

#[test]
fn snapshot_is_best_first() {
    let book = book_with(&[add(Bid, 1, 100, 5), add(Bid, 2, 99, 4), add(Ask, 3, 101, 7)]);
    let pair = |bid, ask| LevelPair { bid, ask };
    let expected = [
        pair(level(100, 5, 1), level(101, 7, 1)),
        pair(level(99, 4, 1), None),
        pair(None, None),
    ];
    assert_eq!(book.snapshot(3), expected);
}

#[test]
fn freed_nodes_are_reused() {
    let mut book = Book::new();
    for id in 0..1000 {
        book.apply(&add(Bid, id, 100, 1)).unwrap();
        book.apply(&cancel(Bid, id, 100, 1)).unwrap();
    }
    assert_eq!((book.nodes.len(), book.order_count()), (1, 0));
}

#[test]
fn level_size_can_exceed_the_largest_order() {
    let book = book_with(&[add(Bid, 1, 100, u32::MAX), add(Bid, 2, 100, u32::MAX)]);
    let total = 2 * u64::from(u32::MAX);
    assert_eq!(book.level_at(Bid, 100), level(100, total, 2));
}

// ---- modify -----------------------------------------------------------------

#[test]
fn modify_price_moves_the_order_to_the_back_of_the_new_level() {
    let book = book_with(&[
        add(Bid, 1, 100, 5),
        add(Bid, 2, 101, 4),
        modify(Bid, 1, 101, 5),
    ]);
    assert_eq!(book.level_at(Bid, 100), None);
    assert_eq!(queue(&book, Bid, 101), [(2, 4), (1, 5)]);
    assert_eq!(book.queue_position(1), Some(4));
}

#[test]
fn modify_size_up_loses_priority() {
    let book = book_with(&[
        add(Bid, 1, 100, 5),
        add(Bid, 2, 100, 3),
        modify(Bid, 1, 100, 6),
    ]);
    assert_eq!(queue(&book, Bid, 100), [(2, 3), (1, 6)]);
    assert_eq!(book.level_at(Bid, 100), level(100, 9, 2));
}

#[test]
fn modify_size_down_keeps_priority() {
    let book = book_with(&[
        add(Bid, 1, 100, 5),
        add(Bid, 2, 100, 3),
        modify(Bid, 1, 100, 2),
    ]);
    assert_eq!(queue(&book, Bid, 100), [(1, 2), (2, 3)]);
    assert_eq!(book.level_at(Bid, 100), level(100, 5, 2));
}

#[test]
fn modify_of_an_unknown_order_is_an_add() {
    let book = book_with(&[modify(Ask, 9, 105, 4)]);
    assert_eq!(book.level_at(Ask, 105), level(105, 4, 1));
    assert!(book.order(9).is_some());
}

#[test]
fn modify_to_size_zero_keeps_the_order() {
    let book = book_with(&[add(Bid, 1, 100, 5), modify(Bid, 1, 100, 0)]);
    assert_eq!(queue(&book, Bid, 100), [(1, 0)]);
    assert_eq!(book.level_at(Bid, 100), level(100, 0, 1));
}

// ---- clear and events that change nothing ------------------------------------

#[test]
fn clear_removes_everything() {
    let clear = Event {
        action: Action::Clear,
        side: None,
        price: None,
        ..add(Bid, 0, 0, 0)
    };
    let mut book = book_with(&[add(Bid, 1, 100, 5), add(Ask, 2, 101, 5), clear]);
    assert_eq!((book.bbo(), book.order_count()), ((None, None), 0));
    book.apply(&add(Bid, 1, 100, 5)).unwrap(); // the ID can be used again
}

#[test]
fn trade_fill_and_none_change_nothing() {
    let mut book = book_with(&[add(Bid, 1, 100, 5)]);
    for action in [Action::Trade, Action::Fill, Action::None] {
        let event = ev(action, Bid, 1, 100, 5);
        book.apply(&event).unwrap();
        let bare = Event {
            side: None,
            price: None,
            ..event
        };
        book.apply(&bare).unwrap();
    }
    assert_eq!(queue(&book, Bid, 100), [(1, 5)]);
}

// ---- top-of-book ------------------------------------------------------------

#[test]
fn top_of_book_replaces_the_side_and_is_not_counted() {
    let book = book_with(&[
        add(Ask, 1, 101, 5),
        add(Ask, 2, 102, 5),
        top_of_book(Ask, Some(103), 200),
    ]);
    let levels: Vec<PriceLevel> = book.levels(Ask).collect();
    assert_eq!(levels, [level(103, 200, 0).unwrap()]);
    assert_eq!((book.order(1), book.queue_position(1)), (None, None));
}

#[test]
fn top_of_book_without_a_price_empties_the_side() {
    let book = book_with(&[
        top_of_book(Bid, Some(100), 200),
        top_of_book(Ask, Some(101), 200),
        top_of_book(Bid, None, 0),
    ]);
    assert_eq!(book.bbo(), (None, level(101, 200, 0)));
}

#[test]
fn top_of_book_order_stays_ahead_of_later_orders() {
    let book = book_with(&[
        top_of_book(Bid, Some(100), 200),
        add(Bid, 1, 100, 5),
        add(Bid, 2, 100, 3),
        cancel(Bid, 1, 100, 5),
    ]);
    assert_eq!(queue(&book, Bid, 100), [(0, 200), (2, 3)]);
    assert_eq!(book.level_at(Bid, 100), level(100, 203, 1));
    assert_eq!(book.queue_position(2), Some(200));
}

// ---- errors -----------------------------------------------------------------

#[test]
fn each_kind_of_bad_event_has_its_own_error() {
    let locked = [add(Bid, 1, 100, 5), add(Ask, 2, 100, 7)];
    let replaced = [add(Bid, 1, 100, 5), top_of_book(Bid, Some(100), 9)];
    let no_side = Event {
        side: None,
        ..add(Bid, 3, 100, 1)
    };
    let no_price = Event {
        price: None,
        ..add(Bid, 3, 100, 1)
    };
    let tob_cancel = Event {
        is_tob: true,
        ..cancel(Bid, 1, 100, 1)
    };
    for (before, bad, error) in [
        (locked, no_side, BookError::MissingSide),
        (locked, no_price, BookError::MissingPrice),
        (locked, tob_cancel, BookError::TopOfBookNotAdd),
        (locked, add(Bid, 1, 100, 5), BookError::DuplicateOrder(1)),
        (locked, cancel(Bid, 9, 100, 5), BookError::UnknownOrder(9)),
        (locked, cancel(Ask, 1, 100, 2), BookError::WrongSide(1)),
        (locked, modify(Ask, 1, 100, 5), BookError::WrongSide(1)),
        (locked, cancel(Bid, 1, 101, 5), BookError::WrongPrice(1)),
        (locked, cancel(Bid, 1, 100, 6), BookError::CancelTooLarge(1)),
        (replaced, cancel(Bid, 1, 100, 2), BookError::Replaced(1)),
        (replaced, modify(Bid, 1, 101, 5), BookError::Replaced(1)),
        (replaced, add(Bid, 1, 100, 5), BookError::DuplicateOrder(1)),
    ] {
        let mut book = book_with(&before);
        let expected = contents(&book);
        assert_eq!(book.apply(&bad), Err(error), "{bad:?}");
        assert_eq!(contents(&book), expected, "{bad:?} changed the book");
        assert!(!error.to_string().is_empty());
    }
}

// ---- exhaustive search ------------------------------------------------------

type Contents = (Vec<(PriceLevel, Vec<Order>)>, Vec<(u64, bool)>);

/// Everything stored that a caller could ever observe.
fn contents(book: &Book) -> Contents {
    let mut levels = Vec::new();
    for side in SIDES {
        for level in book.levels(side) {
            levels.push((level, book.queue(side, level.price).copied().collect()));
        }
    }
    let ids = book.index.iter();
    let mut ids: Vec<_> = ids.map(|(id, s)| (*id, *s == Slot::Replaced)).collect();
    ids.sort_unstable();
    (levels, ids)
}

fn check_invariants(book: &Book) {
    let mut linked = 0;
    for (side, levels) in [(Bid, &book.bids), (Ask, &book.asks)] {
        for (price, level) in levels {
            assert!(!level.is_empty(), "an empty level was left in the book");
            linked += check_links(book, level);
            let orders: Vec<_> = book.queue(side, *price).collect();
            let size: u64 = orders.iter().map(|o| u64::from(o.size)).sum();
            let count = orders.iter().filter(|o| !o.is_tob).count();
            assert_eq!((level.size, level.count as usize), (size, count));
            assert!(orders.iter().all(|o| (o.side, o.price) == (side, *price)));
        }
    }
    let live = book.index.values().filter(|s| **s != Slot::Replaced);
    assert_eq!(linked, live.count());
    assert_eq!(linked, book.order_count());
    let free: HashSet<_> = book.free.iter().collect();
    assert_eq!(free.len(), book.free.len(), "a node was freed twice");
}

/// Walks one queue, checks both directions agree, and returns its length.
fn check_links(book: &Book, level: &Level) -> usize {
    let (mut length, mut prev, mut next) = (0, NIL, level.head);
    while next != NIL {
        let node = &book.nodes[next as usize];
        assert_eq!(node.prev, prev);
        assert_eq!(book.index[&node.order.order_id], Slot::Node(next));
        (length, prev, next) = (length + 1, next, node.next);
    }
    assert_eq!(level.tail, prev);
    length
}

fn check_agreement(book: &Book, simple: &SimpleBook, ids: &[u64], prices: &[i64]) {
    let sides = SIDES.map(|side| simple.levels(side));
    for (side, expected) in SIDES.into_iter().zip(&sides) {
        assert_eq!(&book.levels(side).collect::<Vec<_>>(), expected);
        for price in prices {
            let want = expected.iter().find(|l| l.price == *price).copied();
            assert_eq!(book.level_at(side, *price), want);
            let queue: Vec<Order> = book.queue(side, *price).copied().collect();
            assert_eq!(queue, simple.queue(side, *price));
        }
    }
    for id in ids {
        assert_eq!(book.order(*id), simple.find(*id));
        assert_eq!(book.queue_position(*id), simple.size_ahead(*id));
    }
    let [bids, asks] = sides;
    let pair = |i: usize| LevelPair {
        bid: bids.get(i).copied(),
        ask: asks.get(i).copied(),
    };
    assert_eq!(book.bbo(), (pair(0).bid, pair(0).ask));
    let depth = prices.len() + 1; // one more than there can be
    assert_eq!(
        book.snapshot(depth),
        (0..depth).map(pair).collect::<Vec<_>>()
    );
}

/// Applies an event to both books, which must accept or reject it together.
fn apply_both(book: &mut Book, simple: &mut SimpleBook, event: &Event) -> bool {
    let before = contents(book);
    let expected = simple.apply(event).is_ok();
    let accepted = book.apply(event).is_ok();
    assert_eq!(accepted, expected, "only one book accepted {event:?}");
    assert!(
        accepted || contents(book) == before,
        "a rejected {event:?} changed the book"
    );
    accepted
}

fn alphabet(ids: &[u64], prices: &[i64], sizes: &[u32]) -> Vec<Event> {
    let mut events = Vec::new();
    for action in [Action::Add, Action::Cancel, Action::Modify] {
        for side in SIDES {
            for &id in ids {
                for &price in prices {
                    events.extend(sizes.iter().map(|&size| ev(action, side, id, price, size)));
                }
            }
            let event = ev(action, side, ids[0], prices[0], 1);
            events.push(Event {
                price: None,
                ..event
            });
            // Top-of-book, with an order ID that a normal order also uses.
            for price in prices.iter().copied().map(Some).chain([None]) {
                events.push(Event {
                    price,
                    is_tob: true,
                    ..event
                });
            }
        }
    }
    for action in [
        Action::Add,
        Action::Cancel,
        Action::Modify,
        Action::Clear,
        Action::Trade,
        Action::Fill,
        Action::None,
    ] {
        events.push(Event {
            side: None,
            ..ev(action, Bid, ids[0], prices[0], 1)
        });
    }
    events
}

/// Applies every event to every book reachable from empty; returns how many.
fn search(ids: &[u64], prices: &[i64], sizes: &[u32]) -> usize {
    let events = alphabet(ids, prices, sizes);
    let mut seen = HashSet::new();
    let mut todo = vec![(Book::new(), SimpleBook::default())];
    while let Some((book, simple)) = todo.pop() {
        for event in &events {
            let (mut book, mut simple) = (book.clone(), simple.clone());
            if !apply_both(&mut book, &mut simple, event) {
                continue;
            }
            if seen.insert((contents(&book), simple.clone())) {
                check_invariants(&book);
                check_agreement(&book, &simple, ids, prices);
                todo.push((book, simple));
            }
        }
    }
    seen.len()
}

#[test]
fn every_event_on_every_reachable_small_book() {
    let states = search(&[1, 2], &[100, 101], &[0, 1, 2]);
    assert_eq!(states, 7300); // the same books the Python search reaches
}

#[test]
#[ignore = "slow without optimization; run in CI with --release"]
fn every_event_on_every_reachable_book_of_three_orders() {
    let states = search(&[1, 2, 3], &[100, 101], &[1, 2]);
    assert_eq!(states, 91_016);
}

/// A small repeatable random number generator (xorshift64*).
struct Random(u64);

impl Random {
    fn below(&mut self, n: u64) -> u64 {
        self.0 ^= self.0 >> 12;
        self.0 ^= self.0 << 25;
        self.0 ^= self.0 >> 27;
        (self.0.wrapping_mul(0x2545_F491_4F6C_DD1D) >> 32) % n
    }
}

#[test]
fn random_streams_agree_with_the_simple_book() {
    let ids: Vec<u64> = (0..25).collect();
    let prices: Vec<i64> = (95..106).collect();
    for seed in 1..=50 {
        let mut random = Random(seed);
        let (mut book, mut simple) = (Book::new(), SimpleBook::default());
        for _ in 0..1000 {
            let action = match random.below(1000) {
                0 => Action::Clear,
                1..=20 => Action::Trade,
                21..=450 => Action::Add,
                451..=720 => Action::Cancel,
                _ => Action::Modify,
            };
            let id = random.below(25);
            let mut side = SIDES[usize::from(random.below(2) == 0)];
            let mut price = 95 + i64::try_from(random.below(11)).unwrap();
            let size = u32::try_from(random.below(6)).unwrap();
            let fits = random.below(10) < 8; // mostly events that fit the book
            if let Some(known) = simple.find(id).filter(|_| fits) {
                side = known.side;
                if action == Action::Cancel || random.below(2) == 0 {
                    price = known.price;
                }
            }
            let event = Event {
                is_tob: action == Action::Add && random.below(100) == 0,
                ..ev(action, side, id, price, size)
            };
            apply_both(&mut book, &mut simple, &event);
            check_invariants(&book);
            check_agreement(&book, &simple, &ids, &prices);
        }
    }
}
