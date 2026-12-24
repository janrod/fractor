//! The receive matched filter: a port of `modem.passband.rx_convolve` (`np.convolve(a, b)`, full mode, by
//! overlap-add FFT above 4096 input samples; unchanged since 2026-09-30). The reference's switch is kept: short
//! inputs or short filters use the direct sum. Tier 2 (`prd_rust_port.md` §5.2): an FFT reorders the sum.

use num_complex::Complex64 as C;
use rustfft::{Fft, FftPlanner};
use std::cell::RefCell;
use std::collections::HashMap;
use std::sync::Arc;

thread_local! {
    /// FFT plans per size, built once per thread (planning dominated short calls when rebuilt every call).
    static PLANS: RefCell<HashMap<usize, (Arc<dyn Fft<f64>>, Arc<dyn Fft<f64>>)>> = RefCell::new(HashMap::new());
}

fn plans(nfft: usize) -> (Arc<dyn Fft<f64>>, Arc<dyn Fft<f64>>) {
    PLANS.with(|p| {
        p.borrow_mut().entry(nfft).or_insert_with(|| {
            let mut planner = FftPlanner::<f64>::new();
            (planner.plan_fft_forward(nfft), planner.plan_fft_inverse(nfft))
        }).clone()
    })
}

/// Full linear convolution of complex `a` with real taps `b` (length `a.len() + b.len() − 1`).
pub fn rx_convolve(a: &[C], b: &[f64]) -> Vec<C> {
    let (n, m) = (a.len(), b.len());
    if n == 0 || m == 0 {
        return vec![];
    }
    let mut out = vec![C::new(0.0, 0.0); n + m - 1];
    if n < 4096 || m < 32 {
        for i in 0..n {
            for j in 0..m {
                out[i + j] += a[i] * b[j];
            }
        }
        return out;
    }
    let nfft = (4 * m).next_power_of_two().max(1024);
    let seg = nfft - m + 1;
    let (fwd, inv) = plans(nfft);
    let mut bf: Vec<C> = (0..nfft).map(|k| C::new(if k < m { b[k] } else { 0.0 }, 0.0)).collect();
    fwd.process(&mut bf);
    let scale = 1.0 / nfft as f64;
    let mut buf = vec![C::new(0.0, 0.0); nfft];
    let mut start = 0;
    while start < n {
        let len = seg.min(n - start);
        buf.iter_mut().for_each(|x| *x = C::new(0.0, 0.0));
        buf[..len].copy_from_slice(&a[start..start + len]);
        fwd.process(&mut buf);
        for k in 0..nfft {
            buf[k] *= bf[k];
        }
        inv.process(&mut buf);
        let valid = (len + m - 1).min(out.len() - start);
        for k in 0..valid {
            out[start + k] += buf[k] * scale;
        }
        start += seg;
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The FFT path equals the direct sum on a long input.
    #[test]
    fn fft_path_equals_direct() {
        let a: Vec<C> = (0..5000).map(|k| C::new((k as f64 * 0.37).sin(), (k as f64 * 0.11).cos())).collect();
        let b: Vec<f64> = (0..481).map(|k| ((k as f64 - 240.0) / 40.0).exp().recip().min(1.0)).collect();
        let fast = rx_convolve(&a, &b);
        let mut direct = vec![C::new(0.0, 0.0); a.len() + b.len() - 1];
        for i in 0..a.len() { for j in 0..b.len() { direct[i + j] += a[i] * b[j]; } }
        let scale = direct.iter().map(|z| z.norm()).fold(0.0, f64::max);
        let err = fast.iter().zip(&direct).map(|(x, y)| (x - y).norm()).fold(0.0, f64::max) / scale;
        assert!(err < 1e-12, "{err}");
    }
}
