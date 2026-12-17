//! A deliberately simple book, used to check the real one.
//!
//! It keeps one flat list in priority order and recomputes every answer. It is
//! a port of `tests/simple_book.py` and shares no logic with the real book.

use std::collections::BTreeSet;

use super::{Order, PriceLevel};
use crate::event::{Action, Event, Side};

/// The event does not fit the book.
pub struct Rejected;

#[derive(Debug, Clone, Default, PartialEq, Eq, Hash)]
pub struct SimpleBook {
    pub orders: Vec<Order>,
    pub replaced: BTreeSet<u64>,
}

impl SimpleBook {
    pub fn apply(&mut self, e: &Event) -> Result<(), Rejected> {
        match e.action {
            Action::Trade | Action::Fill | Action::None => return Ok(()),
            Action::Clear => {
                *self = Self::default();
                return Ok(());
            }
            _ => {}
        }
        let side = e.side.ok_or(Rejected)?;
        let order = |price| Order {
            order_id: e.order_id,
            side,
            price,
            size: e.size,
            is_tob: e.is_tob,
        };
        if e.is_tob {
            if e.action != Action::Add {
                return Err(Rejected);
            }
            for o in self.orders.iter().filter(|o| o.side == side && !o.is_tob) {
                self.replaced.insert(o.order_id);
            }
            self.orders.retain(|o| o.side != side);
            self.orders.extend(e.price.map(order));
            return Ok(());
        }
        let new = order(e.price.ok_or(Rejected)?);
        if self.replaced.contains(&e.order_id) {
            return Err(Rejected);
        }
        let at = self
            .orders
            .iter()
            .position(|o| !o.is_tob && o.order_id == e.order_id);
        match (e.action, at) {
            (Action::Add, Some(_)) | (Action::Cancel, None) => return Err(Rejected),
            (_, None) => self.orders.push(new),
            (Action::Cancel, Some(i)) => {
                let old = &mut self.orders[i];
                if (old.side, old.price) != (new.side, new.price) || new.size > old.size {
                    return Err(Rejected);
                }
                old.size -= new.size;
                if old.size == 0 {
                    self.orders.remove(i);
                }
            }
            (_, Some(i)) => {
                let old = self.orders[i];
                if old.side != new.side {
                    return Err(Rejected);
                }
                if old.price == new.price && new.size <= old.size {
                    self.orders[i] = new;
                } else {
                    self.orders.remove(i);
                    self.orders.push(new);
                }
            }
        }
        Ok(())
    }

    pub fn find(&self, order_id: u64) -> Option<&Order> {
        self.orders
            .iter()
            .find(|o| !o.is_tob && o.order_id == order_id)
    }

    pub fn queue(&self, side: Side, price: i64) -> Vec<Order> {
        let here = |o: &&Order| o.side == side && o.price == price;
        self.orders.iter().filter(here).copied().collect()
    }

    /// Best first.
    pub fn levels(&self, side: Side) -> Vec<PriceLevel> {
        let here = self.orders.iter().filter(|o| o.side == side);
        let prices: BTreeSet<i64> = here.map(|o| o.price).collect();
        let mut levels: Vec<PriceLevel> = prices
            .into_iter()
            .map(|price| {
                let queue = self.queue(side, price);
                PriceLevel {
                    price,
                    size: queue.iter().map(|o| u64::from(o.size)).sum(),
                    count: u32::try_from(queue.iter().filter(|o| !o.is_tob).count()).unwrap(),
                }
            })
            .collect();
        if side == Side::Bid {
            levels.reverse();
        }
        levels
    }

    pub fn size_ahead(&self, order_id: u64) -> Option<u64> {
        let order = self.find(order_id)?;
        let queue = self.queue(order.side, order.price);
        let ahead = queue.iter().take_while(|o| *o != order);
        Some(ahead.map(|o| u64::from(o.size)).sum())
    }
}
