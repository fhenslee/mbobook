//! Python bindings for `mbobook-core`, imported as `mbobook._rust`.
//!
//! Events arrive as columns and are applied in one call, because calling Rust
//! once per event would spend most of its time crossing the language boundary.
//! `python/mbobook/rust.py` is the public face of this module.

use mbobook_core::{
    Action, BookError, Event, LevelPair, Market as CoreMarket, MbpBuilder as CoreBuilder,
    PriceLevel, Side,
};
use numpy::{IntoPyArray, PyArray1, PyArray2, PyArrayMethods, PyReadonlyArray1};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

/// The columns of an `mbobook.batch.EventBatch`.
#[derive(FromPyObject)]
struct Batch<'py> {
    action: PyReadonlyArray1<'py, u8>,
    side: PyReadonlyArray1<'py, u8>,
    order_id: PyReadonlyArray1<'py, u64>,
    price: PyReadonlyArray1<'py, i64>,
    has_price: PyReadonlyArray1<'py, bool>,
    size: PyReadonlyArray1<'py, u32>,
    instrument_id: PyReadonlyArray1<'py, u32>,
    publisher_id: PyReadonlyArray1<'py, u32>,
    is_tob: PyReadonlyArray1<'py, bool>,
    is_last: PyReadonlyArray1<'py, bool>,
    is_snapshot: PyReadonlyArray1<'py, bool>,
}

impl Batch<'_> {
    fn columns(&self) -> PyResult<Columns<'_>> {
        let columns = Columns {
            action: self.action.as_slice()?,
            side: self.side.as_slice()?,
            order_id: self.order_id.as_slice()?,
            price: self.price.as_slice()?,
            has_price: self.has_price.as_slice()?,
            size: self.size.as_slice()?,
            instrument_id: self.instrument_id.as_slice()?,
            publisher_id: self.publisher_id.as_slice()?,
            is_tob: self.is_tob.as_slice()?,
            is_last: self.is_last.as_slice()?,
            is_snapshot: self.is_snapshot.as_slice()?,
        };
        let length = columns.len();
        let equal = [
            columns.side.len(),
            columns.order_id.len(),
            columns.price.len(),
            columns.has_price.len(),
            columns.size.len(),
            columns.instrument_id.len(),
            columns.publisher_id.len(),
            columns.is_tob.len(),
            columns.is_last.len(),
            columns.is_snapshot.len(),
        ]
        .iter()
        .all(|n| *n == length);
        if equal {
            Ok(columns)
        } else {
            Err(PyValueError::new_err("batch columns differ in length"))
        }
    }
}

struct Columns<'a> {
    action: &'a [u8],
    side: &'a [u8],
    order_id: &'a [u64],
    price: &'a [i64],
    has_price: &'a [bool],
    size: &'a [u32],
    instrument_id: &'a [u32],
    publisher_id: &'a [u32],
    is_tob: &'a [bool],
    is_last: &'a [bool],
    is_snapshot: &'a [bool],
}

/// What went wrong, and at which row.
struct RowError {
    row: usize,
    message: String,
    /// The row was malformed, as opposed to not fitting the book.
    malformed: bool,
}

impl RowError {
    fn malformed(row: usize, message: String) -> Self {
        Self {
            row,
            message,
            malformed: true,
        }
    }

    fn into_py(self, py: Python<'_>) -> PyErr {
        let message = format!("row {}: {}", self.row, self.message);
        if self.malformed {
            return PyValueError::new_err(message);
        }
        let error = || -> PyResult<PyErr> {
            let class = py.import("mbobook.book")?.getattr("BookError")?;
            let error = class.call1((message,))?;
            error.setattr("row", self.row)?;
            Ok(PyErr::from_value(error))
        };
        error().unwrap_or_else(|error| error)
    }
}

impl Columns<'_> {
    fn len(&self) -> usize {
        self.action.len()
    }

    fn event(&self, row: usize) -> Result<Event, RowError> {
        let action = match self.action[row] {
            b'A' => Action::Add,
            b'C' => Action::Cancel,
            b'M' => Action::Modify,
            b'R' => Action::Clear,
            b'T' => Action::Trade,
            b'F' => Action::Fill,
            b'N' => Action::None,
            code => {
                let message = format!("unknown action {:?}", char::from(code));
                return Err(RowError::malformed(row, message));
            }
        };
        let side = match self.side[row] {
            b'B' => Some(Side::Bid),
            b'A' => Some(Side::Ask),
            b'N' => None,
            code => {
                let message = format!("unknown side {:?}", char::from(code));
                return Err(RowError::malformed(row, message));
            }
        };
        Ok(Event {
            action,
            side,
            order_id: self.order_id[row],
            price: self.has_price[row].then_some(self.price[row]),
            size: self.size[row],
            instrument_id: self.instrument_id[row],
            publisher_id: self.publisher_id[row],
            is_tob: self.is_tob[row],
            is_last: self.is_last[row],
            is_snapshot: self.is_snapshot[row],
        })
    }
}

/// Calls `apply` with every row, and stops at the first one that fails.
fn for_each_event(
    columns: &Columns<'_>,
    mut apply: impl FnMut(usize, &Event) -> Result<(), BookError>,
) -> Result<(), RowError> {
    for row in 0..columns.len() {
        let event = columns.event(row)?;
        apply(row, &event).map_err(|error| RowError {
            row,
            message: error.to_string(),
            malformed: false,
        })?;
    }
    Ok(())
}

/// Applies every row, calling `on_last` after each row marked `is_last`.
fn replay(
    market: &mut CoreMarket,
    columns: &Columns<'_>,
    mut on_last: impl FnMut(usize, &Event, &CoreMarket),
) -> Result<(), RowError> {
    for_each_event(columns, |row, event| {
        market.apply(event)?;
        if event.is_last {
            on_last(row, event, market);
        }
        Ok(())
    })
}

/// One side of some recorded levels, as flat columns.
#[derive(Default)]
struct SideColumns {
    present: Vec<bool>,
    price: Vec<i64>,
    size: Vec<u64>,
    count: Vec<u32>,
}

type PySide<'py> = (
    Bound<'py, PyArray2<bool>>,
    Bound<'py, PyArray2<i64>>,
    Bound<'py, PyArray2<u64>>,
    Bound<'py, PyArray2<u32>>,
);

impl SideColumns {
    fn push(&mut self, level: Option<PriceLevel>) {
        self.present.push(level.is_some());
        self.price.push(level.map_or(0, |level| level.price));
        self.size.push(level.map_or(0, |level| level.size));
        self.count.push(level.map_or(0, |level| level.count));
    }

    fn into_py(self, py: Python<'_>, shape: [usize; 2]) -> PyResult<PySide<'_>> {
        Ok((
            self.present.into_pyarray(py).reshape(shape)?,
            self.price.into_pyarray(py).reshape(shape)?,
            self.size.into_pyarray(py).reshape(shape)?,
            self.count.into_pyarray(py).reshape(shape)?,
        ))
    }
}

/// Levels recorded at some rows of a batch.
#[derive(Default)]
struct Recorded {
    rows: Vec<u64>,
    bids: SideColumns,
    asks: SideColumns,
}

type PyRecorded<'py> = (Bound<'py, PyArray1<u64>>, PySide<'py>, PySide<'py>);

impl Recorded {
    fn push(&mut self, row: usize, pairs: &[LevelPair]) {
        self.rows.push(row as u64);
        for pair in pairs {
            self.bids.push(pair.bid);
            self.asks.push(pair.ask);
        }
    }

    fn into_py(self, py: Python<'_>, depth: usize) -> PyResult<PyRecorded<'_>> {
        let shape = [self.rows.len(), depth];
        Ok((
            self.rows.into_pyarray(py),
            self.bids.into_py(py, shape)?,
            self.asks.into_py(py, shape)?,
        ))
    }
}

type PyLevel = Option<(i64, u64, u32)>;

fn level(level: Option<PriceLevel>) -> PyLevel {
    level.map(|level| (level.price, level.size, level.count))
}

type PyOrders<'py> = (
    Bound<'py, PyArray1<u8>>,
    Bound<'py, PyArray1<i64>>,
    Bound<'py, PyArray1<u64>>,
    Bound<'py, PyArray1<u32>>,
    Bound<'py, PyArray1<bool>>,
);

/// The Rust market. Use it through `mbobook.rust.Market`.
#[pyclass(module = "mbobook._rust")]
#[derive(Default)]
struct Market {
    inner: CoreMarket,
}

#[pymethods]
impl Market {
    #[new]
    fn new() -> Self {
        Self::default()
    }

    /// Apply every event in the batch.
    fn apply(&mut self, py: Python<'_>, batch: Batch<'_>) -> PyResult<()> {
        let (columns, market) = (batch.columns()?, &mut self.inner);
        py.detach(|| replay(market, &columns, |_, _, _| {}))
            .map_err(|error| error.into_py(py))
    }

    /// Apply the batch and record the top levels of the book that each
    /// `is_last` row belongs to.
    fn apply_levels<'py>(
        &mut self,
        py: Python<'py>,
        batch: Batch<'py>,
        depth: usize,
    ) -> PyResult<PyRecorded<'py>> {
        let (columns, market) = (batch.columns()?, &mut self.inner);
        let recorded = py
            .detach(|| {
                let mut recorded = Recorded::default();
                replay(market, &columns, |row, event, market| {
                    let book = market.book(event.instrument_id, event.publisher_id);
                    let pairs = book.map(|book| book.snapshot(depth));
                    recorded.push(row, &pairs.unwrap_or_default());
                })?;
                Ok(recorded)
            })
            .map_err(|error: RowError| error.into_py(py))?;
        recorded.into_py(py, depth)
    }

    /// Apply the batch and record the best bid and ask across publishers for
    /// the instrument of each `is_last` row.
    fn apply_bbo<'py>(&mut self, py: Python<'py>, batch: Batch<'py>) -> PyResult<PyRecorded<'py>> {
        let (columns, market) = (batch.columns()?, &mut self.inner);
        let recorded = py
            .detach(|| {
                let mut recorded = Recorded::default();
                replay(market, &columns, |row, event, market| {
                    let (bid, ask) = market.aggregated_bbo(event.instrument_id);
                    recorded.push(row, &[LevelPair { bid, ask }]);
                })?;
                Ok(recorded)
            })
            .map_err(|error: RowError| error.into_py(py))?;
        recorded.into_py(py, 1)
    }

    fn aggregated_bbo(&self, instrument_id: u32) -> (PyLevel, PyLevel) {
        let (bid, ask) = self.inner.aggregated_bbo(instrument_id);
        (level(bid), level(ask))
    }

    fn publishers(&self, instrument_id: u32) -> Vec<u32> {
        self.inner.books(instrument_id).map(|(id, _)| id).collect()
    }

    fn snapshot(
        &self,
        instrument_id: u32,
        publisher_id: u32,
        depth: usize,
    ) -> Option<Vec<(PyLevel, PyLevel)>> {
        let book = self.inner.book(instrument_id, publisher_id)?;
        let pairs = book.snapshot(depth).into_iter();
        Some(pairs.map(|p| (level(p.bid), level(p.ask))).collect())
    }

    /// Every resting order: bids then asks, best price first, in priority order.
    fn orders<'py>(
        &self,
        py: Python<'py>,
        instrument_id: u32,
        publisher_id: u32,
    ) -> Option<PyOrders<'py>> {
        let book = self.inner.book(instrument_id, publisher_id)?;
        let orders: Vec<_> = [(Side::Bid, b'B'), (Side::Ask, b'A')]
            .into_iter()
            .flat_map(|(side, code)| {
                book.levels(side)
                    .flat_map(move |level| book.queue(side, level.price))
                    .map(move |order| (code, *order))
            })
            .collect();
        Some((
            PyArray1::from_iter(py, orders.iter().map(|(code, _)| *code)),
            PyArray1::from_iter(py, orders.iter().map(|(_, o)| o.price)),
            PyArray1::from_iter(py, orders.iter().map(|(_, o)| o.order_id)),
            PyArray1::from_iter(py, orders.iter().map(|(_, o)| o.size)),
            PyArray1::from_iter(py, orders.iter().map(|(_, o)| o.is_tob)),
        ))
    }

    fn queue_position(&self, instrument_id: u32, publisher_id: u32, order_id: u64) -> Option<u64> {
        let book = self.inner.book(instrument_id, publisher_id)?;
        book.queue_position(order_id)
    }
}

fn action_code(action: Action) -> u8 {
    match action {
        Action::Add => b'A',
        Action::Cancel => b'C',
        Action::Modify => b'M',
        Action::Clear => b'R',
        Action::Trade => b'T',
        Action::Fill => b'F',
        Action::None => b'N',
    }
}

fn side_code(side: Option<Side>) -> u8 {
    match side {
        Some(Side::Bid) => b'B',
        Some(Side::Ask) => b'A',
        None => b'N',
    }
}

/// The columns of some updates that are not levels.
#[derive(Default)]
struct Updates {
    action: Vec<u8>,
    side: Vec<u8>,
    price: Vec<i64>,
    has_price: Vec<bool>,
    size: Vec<u32>,
    depth: Vec<u64>,
}

type PyUpdates<'py> = (
    Bound<'py, PyArray1<u8>>,
    Bound<'py, PyArray1<u8>>,
    Bound<'py, PyArray1<i64>>,
    Bound<'py, PyArray1<bool>>,
    Bound<'py, PyArray1<u32>>,
    Bound<'py, PyArray1<u64>>,
);

/// The Rust MBP builder. Use it through `mbobook.rust.MbpBuilder`.
#[pyclass(module = "mbobook._rust")]
struct MbpBuilder {
    inner: CoreBuilder,
    depth: usize,
}

#[pymethods]
impl MbpBuilder {
    #[new]
    fn new(depth: usize) -> PyResult<Self> {
        if depth == 0 {
            return Err(PyValueError::new_err("depth must be >= 1, got 0"));
        }
        Ok(Self {
            inner: CoreBuilder::new(depth),
            depth,
        })
    }

    /// Apply the batch and return the updates it publishes.
    fn apply<'py>(
        &mut self,
        py: Python<'py>,
        batch: Batch<'py>,
    ) -> PyResult<(PyUpdates<'py>, PyRecorded<'py>)> {
        let (columns, builder) = (batch.columns()?, &mut self.inner);
        let (updates, recorded) = py
            .detach(|| {
                let (mut updates, mut recorded) = (Updates::default(), Recorded::default());
                for_each_event(&columns, |row, event| {
                    if let Some(update) = builder.apply(event)? {
                        updates.action.push(action_code(update.action));
                        updates.side.push(side_code(update.side));
                        updates.price.push(update.price.unwrap_or(0));
                        updates.has_price.push(update.price.is_some());
                        updates.size.push(update.size);
                        updates.depth.push(update.depth as u64);
                        recorded.push(row, update.levels);
                    }
                    Ok(())
                })?;
                Ok((updates, recorded))
            })
            .map_err(|error: RowError| error.into_py(py))?;
        Ok((
            (
                updates.action.into_pyarray(py),
                updates.side.into_pyarray(py),
                updates.price.into_pyarray(py),
                updates.has_price.into_pyarray(py),
                updates.size.into_pyarray(py),
                updates.depth.into_pyarray(py),
            ),
            recorded.into_py(py, self.depth)?,
        ))
    }
}

/// Compiled part of mbobook. Use it through `mbobook.rust`.
#[pymodule]
mod _rust {
    #[pymodule_export]
    use super::{Market, MbpBuilder};

    /// The fixed-point price scale used by the Rust core.
    #[pymodule_export]
    const PRICE_SCALE: i64 = mbobook_core::PRICE_SCALE;
}
