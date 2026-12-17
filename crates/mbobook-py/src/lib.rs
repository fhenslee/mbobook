//! Python bindings for `mbobook-core`, imported as `mbobook._rust`.

use pyo3::prelude::*;

/// Compiled part of mbobook. Use it through `mbobook.rust`.
#[pymodule]
mod _rust {
    use pyo3::pyfunction;

    /// The fixed-point price scale used by the Rust core.
    #[pyfunction]
    fn price_scale() -> i64 {
        mbobook_core::PRICE_SCALE
    }
}
