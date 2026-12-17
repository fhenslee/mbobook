//! The order book of one instrument on one venue.

use std::collections::{BTreeMap, HashMap};
use std::fmt;

use crate::event::{Action, Event, Side};

#[cfg(test)]
mod simple;
#[cfg(test)]
mod tests;

/// An event that does not fit the book. The book is left unchanged.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BookError {
    /// An add, cancel or modify without a side.
    MissingSide,
    /// An add, cancel or modify without a price.
    MissingPrice,
    /// A cancel or modify marked top-of-book. Only adds can be.
    TopOfBookNotAdd,
    /// An add with the ID of an order that was already added.
    DuplicateOrder(u64),
    /// A cancel of an order that was never added.
    UnknownOrder(u64),
    /// A cancel or modify on the other side from the order.
    WrongSide(u64),
    /// A cancel at a different price from the order.
    WrongPrice(u64),
    /// A cancel of more than the order's size.
    CancelTooLarge(u64),
    /// A cancel or modify of an order removed by a top-of-book update.
    Replaced(u64),
}

impl fmt::Display for BookError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::MissingSide => f.write_str("event has no side"),
            Self::MissingPrice => f.write_str("event has no price"),
            Self::TopOfBookNotAdd => f.write_str("top-of-book events must be adds"),
            Self::DuplicateOrder(id) => write!(f, "order {id} was already added"),
            Self::UnknownOrder(id) => write!(f, "cancel of unknown order {id}"),
            Self::WrongSide(id) => write!(f, "order {id} is on the other side"),
            Self::WrongPrice(id) => write!(f, "order {id} is at a different price"),
            Self::CancelTooLarge(id) => write!(f, "cancel is larger than order {id}"),
            Self::Replaced(id) => write!(f, "order {id} is no longer in the book"),
        }
    }
}

impl std::error::Error for BookError {}

/// A resting order.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct Order {
    /// The order's ID.
    pub order_id: u64,
    /// The side it rests on.
    pub side: Side,
    /// Its fixed-point price.
    pub price: i64,
    /// Its remaining size.
    pub size: u32,
    /// Whether it stands for a top-of-book update, not an individual order.
    pub is_tob: bool,
}

/// The total size and number of orders at one price.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct PriceLevel {
    /// Fixed-point price.
    pub price: i64,
    /// Total size.
    pub size: u64,
    /// Number of individual orders; top-of-book updates are not counted.
    pub count: u32,
}

/// The bid and ask at one depth. `None` where the book is not that deep.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default)]
pub struct LevelPair {
    /// The bid level.
    pub bid: Option<PriceLevel>,
    /// The ask level.
    pub ask: Option<PriceLevel>,
}

/// Marks the end of a linked list.
const NIL: u32 = u32::MAX;

/// Where an order ID points.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Slot {
    /// The order rests in this node.
    Node(u32),
    /// A top-of-book update removed the order. Its ID stays reserved.
    Replaced,
}

/// An order and its neighbours in the queue at its price.
#[derive(Debug, Clone, Copy)]
struct Node {
    order: Order,
    prev: u32,
    next: u32,
}

/// The queue at one price: an optional top-of-book order, which is always
/// first, then a linked list of individual orders, oldest priority first.
#[derive(Debug, Clone)]
struct Level {
    tob: Option<Order>,
    head: u32,
    tail: u32,
    size: u64,
    count: u32,
}

impl Level {
    const EMPTY: Self = Self {
        tob: None,
        head: NIL,
        tail: NIL,
        size: 0,
        count: 0,
    };

    fn is_empty(&self) -> bool {
        self.tob.is_none() && self.head == NIL
    }

    fn at(&self, price: i64) -> PriceLevel {
        PriceLevel {
            price,
            size: self.size,
            count: self.count,
        }
    }

    fn push_back(&mut self, nodes: &mut [Node], index: u32) {
        let node = &mut nodes[index as usize];
        node.prev = self.tail;
        node.next = NIL;
        self.size += u64::from(node.order.size);
        self.count += 1;
        if self.tail == NIL {
            self.head = index;
        } else {
            nodes[self.tail as usize].next = index;
        }
        self.tail = index;
    }

    fn unlink(&mut self, nodes: &mut [Node], index: u32) {
        let Node { order, prev, next } = nodes[index as usize];
        self.size -= u64::from(order.size);
        self.count -= 1;
        if prev == NIL {
            self.head = next;
        } else {
            nodes[prev as usize].next = next;
        }
        if next == NIL {
            self.tail = prev;
        } else {
            nodes[next as usize].prev = prev;
        }
    }
}

type Levels = BTreeMap<i64, Level>;

/// The order book of one instrument on one venue.
///
/// Every individual order lives in one `nodes` vector. Orders at the same price
/// are linked through it in priority order, so removing one never scans a level.
#[derive(Debug, Clone, Default)]
pub struct Book {
    index: HashMap<u64, Slot>,
    nodes: Vec<Node>,
    free: Vec<u32>,
    bids: Levels,
    asks: Levels,
}

impl Book {
    /// Creates an empty book.
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    // ---- queries ----------------------------------------------------------

    /// The best bid and the best ask.
    #[must_use]
    pub fn bbo(&self) -> (Option<PriceLevel>, Option<PriceLevel>) {
        let best = |(price, level): (&i64, &Level)| level.at(*price);
        (
            self.bids.last_key_value().map(best),
            self.asks.first_key_value().map(best),
        )
    }

    /// The levels of one side, best first.
    pub fn levels(&self, side: Side) -> impl Iterator<Item = PriceLevel> {
        let (bids, asks) = match side {
            Side::Bid => (Some(self.bids.iter().rev()), None),
            Side::Ask => (None, Some(self.asks.iter())),
        };
        bids.into_iter()
            .flatten()
            .chain(asks.into_iter().flatten())
            .map(|(price, level)| level.at(*price))
    }

    /// The level at `price`, if there is one.
    #[must_use]
    pub fn level_at(&self, side: Side, price: i64) -> Option<PriceLevel> {
        self.side(side).get(&price).map(|level| level.at(price))
    }

    /// The top `depth` levels of both sides, best first.
    #[must_use]
    pub fn snapshot(&self, depth: usize) -> Vec<LevelPair> {
        self.pairs(depth).collect()
    }

    /// [`Book::snapshot`], without collecting the levels.
    pub(crate) fn pairs(&self, depth: usize) -> impl Iterator<Item = LevelPair> {
        let (mut bids, mut asks) = (self.levels(Side::Bid), self.levels(Side::Ask));
        (0..depth).map(move |_| LevelPair {
            bid: bids.next(),
            ask: asks.next(),
        })
    }

    /// The resting order with this ID.
    #[must_use]
    pub fn order(&self, order_id: u64) -> Option<&Order> {
        match self.index.get(&order_id)? {
            Slot::Node(i) => Some(&self.nodes[*i as usize].order),
            Slot::Replaced => None,
        }
    }

    /// The total size ahead of an order at its price.
    #[must_use]
    pub fn queue_position(&self, order_id: u64) -> Option<u64> {
        let order = self.order(order_id)?;
        Some(
            self.queue(order.side, order.price)
                .take_while(|o| o.is_tob || o.order_id != order_id)
                .map(|o| u64::from(o.size))
                .sum(),
        )
    }

    /// The orders at one price, in priority order.
    pub fn queue(&self, side: Side, price: i64) -> impl Iterator<Item = &Order> {
        let level = self.side(side).get(&price);
        let mut next = level.map_or(NIL, |level| level.head);
        level
            .and_then(|level| level.tob.as_ref())
            .into_iter()
            .chain(std::iter::from_fn(move || {
                let node = self.nodes.get(next as usize)?; // NIL is out of range
                next = node.next;
                Some(&node.order)
            }))
    }

    /// The number of individual orders in the book.
    #[must_use]
    pub fn order_count(&self) -> usize {
        self.nodes.len() - self.free.len()
    }

    // ---- events -----------------------------------------------------------

    /// Applies one event.
    ///
    /// # Errors
    ///
    /// Returns a [`BookError`] if the event does not fit the book, which is
    /// then left unchanged.
    ///
    /// # Panics
    ///
    /// Panics if the book would hold 2^32 - 1 orders or more.
    pub fn apply(&mut self, event: &Event) -> Result<(), BookError> {
        match event.action {
            Action::Trade | Action::Fill | Action::None => return Ok(()),
            Action::Clear => {
                self.clear();
                return Ok(());
            }
            Action::Add | Action::Cancel | Action::Modify => {}
        }
        let side = event.side.ok_or(BookError::MissingSide)?;
        if event.is_tob {
            if event.action != Action::Add {
                return Err(BookError::TopOfBookNotAdd);
            }
            self.replace_side(side, event);
            return Ok(());
        }
        let order = Order {
            order_id: event.order_id,
            side,
            price: event.price.ok_or(BookError::MissingPrice)?,
            size: event.size,
            is_tob: false,
        };
        match event.action {
            Action::Cancel => self.cancel(&order),
            Action::Modify => self.modify(order),
            _ => self.add(order),
        }
    }

    /// Removes every order and forgets every ID.
    pub fn clear(&mut self) {
        self.index.clear();
        self.nodes.clear();
        self.free.clear();
        self.bids.clear();
        self.asks.clear();
    }

    fn replace_side(&mut self, side: Side, event: &Event) {
        for level in std::mem::take(self.side_mut(side)).into_values() {
            let mut next = level.head;
            while next != NIL {
                let node = self.nodes[next as usize];
                self.index.insert(node.order.order_id, Slot::Replaced);
                self.free.push(next);
                next = node.next;
            }
        }
        if let Some(price) = event.price {
            let order = Order {
                order_id: event.order_id,
                side,
                price,
                size: event.size,
                is_tob: true,
            };
            let level = Level {
                tob: Some(order),
                size: u64::from(order.size),
                ..Level::EMPTY
            };
            self.side_mut(side).insert(price, level);
        }
    }

    fn add(&mut self, order: Order) -> Result<(), BookError> {
        if self.index.contains_key(&order.order_id) {
            return Err(BookError::DuplicateOrder(order.order_id));
        }
        let node = Node {
            order,
            prev: NIL,
            next: NIL,
        };
        let index = if let Some(index) = self.free.pop() {
            self.nodes[index as usize] = node;
            index
        } else {
            let index = u32::try_from(self.nodes.len()).unwrap_or(NIL);
            assert!(index != NIL, "too many orders in one book");
            self.nodes.push(node);
            index
        };
        self.index.insert(order.order_id, Slot::Node(index));
        self.enqueue(index);
        Ok(())
    }

    fn cancel(&mut self, cancel: &Order) -> Result<(), BookError> {
        let id = cancel.order_id;
        let index = match self.index.get(&id) {
            None => return Err(BookError::UnknownOrder(id)),
            Some(Slot::Replaced) => return Err(BookError::Replaced(id)),
            Some(Slot::Node(index)) => *index,
        };
        let order = self.nodes[index as usize].order;
        if order.side != cancel.side {
            return Err(BookError::WrongSide(id));
        }
        if order.price != cancel.price {
            return Err(BookError::WrongPrice(id));
        }
        let left = order
            .size
            .checked_sub(cancel.size)
            .ok_or(BookError::CancelTooLarge(id))?;
        if left == 0 {
            self.dequeue(index);
            self.index.remove(&id);
            self.free.push(index);
        } else {
            self.resize(index, left);
        }
        Ok(())
    }

    fn modify(&mut self, new: Order) -> Result<(), BookError> {
        let index = match self.index.get(&new.order_id) {
            None => return self.add(new), // an unknown order is an add
            Some(Slot::Replaced) => return Err(BookError::Replaced(new.order_id)),
            Some(Slot::Node(index)) => *index,
        };
        let old = self.nodes[index as usize].order;
        if old.side != new.side {
            return Err(BookError::WrongSide(new.order_id));
        }
        if old.price == new.price && new.size <= old.size {
            self.resize(index, new.size); // keeps its place in the queue
        } else {
            self.dequeue(index);
            self.nodes[index as usize].order = new;
            self.enqueue(index);
        }
        Ok(())
    }

    // ---- helpers ----------------------------------------------------------

    fn side(&self, side: Side) -> &Levels {
        match side {
            Side::Bid => &self.bids,
            Side::Ask => &self.asks,
        }
    }

    fn side_mut(&mut self, side: Side) -> &mut Levels {
        match side {
            Side::Bid => &mut self.bids,
            Side::Ask => &mut self.asks,
        }
    }

    /// The level a node's order belongs to, created if missing, and all nodes.
    fn level_of(&mut self, index: u32) -> (&mut Level, &mut [Node]) {
        let Order { side, price, .. } = self.nodes[index as usize].order;
        let levels = match side {
            Side::Bid => &mut self.bids,
            Side::Ask => &mut self.asks,
        };
        let level = levels.entry(price).or_insert(Level::EMPTY);
        (level, &mut self.nodes)
    }

    /// Puts a node at the back of the queue at its order's price.
    fn enqueue(&mut self, index: u32) {
        let (level, nodes) = self.level_of(index);
        level.push_back(nodes, index);
    }

    /// Takes a node out of its queue, and drops the level if that empties it.
    fn dequeue(&mut self, index: u32) {
        let (level, nodes) = self.level_of(index);
        level.unlink(nodes, index);
        if level.is_empty() {
            let Order { side, price, .. } = self.nodes[index as usize].order;
            self.side_mut(side).remove(&price);
        }
    }

    /// Changes a node's size without moving it.
    fn resize(&mut self, index: u32, size: u32) {
        let (level, nodes) = self.level_of(index);
        let order = &mut nodes[index as usize].order;
        level.size = level.size - u64::from(order.size) + u64::from(size);
        order.size = size;
    }
}
