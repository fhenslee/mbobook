//! Limit order book reconstruction from market-by-order events.
//!
//! This crate has no Python dependency and knows no vendor formats. The Python
//! bindings live in `mbobook-py`.

/// Prices are fixed-point integers: `price / PRICE_SCALE` is the native price.
pub const PRICE_SCALE: i64 = 1_000_000_000;

#[cfg(test)]
mod tests {
    use super::PRICE_SCALE;

    #[test]
    fn price_scale_is_one_billion() {
        assert_eq!(PRICE_SCALE, 10_i64.pow(9));
    }
}
