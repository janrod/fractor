//! Stage 3: the repeated-preamble detector, a port of `modem.acquisition.estimate_cfo_timing` (Schmidl–Cox timing
//! and CFO, the energy gate, the OS-CFAR reference; unchanged since 2026-09-28).
//!
//! `prd_rust_port.md` §6 Stage 3: the integer timing index must match the reference exactly. The sliding sums keep
//! NumPy's construction (a sequential cumulative sum, then differences), the argmax takes the first maximum, and
//! `|P|²` is `hypot(re, im)²` as `np.abs(P) ** 2` computes it, so on one machine the trace is reproduced exactly; the
//! CFO (`atan2`) and the medians are compared to a tolerance across machines.

use num_complex::Complex64 as C;

/// The shipped energy-gate rule and the two kept selectable (`modem.acquisition.ACQ_GATES`).
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Gate { Peak, Legacy, Cs }

/// `modem.acquisition.ENERGY_GATE_FLOOR_FRAC`.
pub const ENERGY_GATE_FLOOR_FRAC: f64 = 0.05;

#[derive(Debug, Clone)]
pub struct Acquisition { pub timing: usize, pub cfo_hz: f64, pub metric: f64, pub metric_median: f64 }

fn sliding_sum_c(x: &[C], w: usize) -> Vec<C> {
    let mut c = Vec::with_capacity(x.len() + 1);
    let mut acc = C::new(0.0, 0.0);
    c.push(acc);
    for &v in x { acc += v; c.push(acc); }
    (0..=x.len() - w).map(|d| c[d + w] - c[d]).collect()
}

fn sliding_sum_r(x: &[f64], w: usize) -> Vec<f64> {
    let mut c = Vec::with_capacity(x.len() + 1);
    let mut acc = 0.0;
    c.push(acc);
    for &v in x { acc += v; c.push(acc); }
    (0..=x.len() - w).map(|d| c[d + w] - c[d]).collect()
}

fn median(v: &mut [f64]) -> f64 {
    v.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let n = v.len();
    if n % 2 == 1 { v[n / 2] } else { (v[n / 2 - 1] + v[n / 2]) / 2.0 }
}

fn abs2(z: C) -> f64 { let h = z.re.hypot(z.im); h * h }

/// `modem.acquisition.energy_gate_bar`.
pub fn energy_gate_bar(r: &[f64], gate: Gate) -> f64 {
    if gate == Gate::Cs { return 0.0; }
    let rmax = r.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
    if rmax <= 0.0 { return 0.0; }
    if gate == Gate::Legacy {
        let rmed = median(&mut r.to_vec());
        return if rmed > 0.02 * rmax { 0.5 * rmed } else { 0.5 * rmax };
    }
    ENERGY_GATE_FLOOR_FRAC * rmax
}

/// Frame-start timing and CFO from a repeated preamble of `m` copies of an `ls`-sample sequence.
pub fn estimate_cfo_timing(rx: &[C], ls: usize, m: usize, fs: f64, search_start: usize, gate: Gate) -> Acquisition {
    let n = rx.len();
    let span = (m - 1) * ls;
    assert!(n >= m * ls + search_start, "rx too short for the preamble");
    let c: Vec<C> = (0..n - ls).map(|j| rx[j].conj() * rx[j + ls]).collect();
    let energy: Vec<f64> = rx[ls..].iter().map(|&z| abs2(z)).collect();
    let p = sliding_sum_c(&c, span);
    let r = sliding_sum_r(&energy, span);
    let mut metric: Vec<f64> = if gate == Gate::Cs {
        let e1: Vec<f64> = rx[..n - ls].iter().map(|&z| abs2(z)).collect();
        let r1 = sliding_sum_r(&e1, span);
        (0..p.len()).map(|d| abs2(p[d]) / (r1[d] * r[d] + 1e-12)).collect()
    } else {
        (0..p.len()).map(|d| abs2(p[d]) / (r[d] * r[d] + 1e-12)).collect()
    };
    for v in metric.iter_mut().take(search_start) { *v = 0.0; }
    let bar = energy_gate_bar(&r, gate);
    if bar > 0.0 {
        for d in 0..metric.len() { if r[d] < bar { metric[d] = 0.0; } }
    }
    let mut d = 0;
    for k in 1..metric.len() { if metric[k] > metric[d] { d = k; } }
    let peak = metric[d];
    let cfo = p[d].im.atan2(p[d].re) / (2.0 * std::f64::consts::PI * ls as f64 / fs);
    let (lo, hi) = (d.saturating_sub(span), (d + span).min(metric.len()));
    let mut surv: Vec<f64> = (0..metric.len())
        .filter(|&k| !(k >= lo && k < hi) && k >= search_start && metric[k] > 0.0)
        .map(|k| metric[k]).collect();
    let med = if surv.len() >= span { median(&mut surv) } else { peak };
    Acquisition { timing: d, cfo_hz: cfo, metric: peak, metric_median: med }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A clean repeated preamble with a known CFO is found at its start, with the CFO recovered.
    #[test]
    fn finds_a_clean_preamble_and_its_cfo() {
        let (ls, m, fs, cfo) = (16usize, 16usize, 2000.0, 12.5);
        // xorshift64 for both the PN chips and the noise: an arithmetic sequence would correlate with itself.
        let mut st: u64 = 0x9E3779B97F4A7C15;
        let mut u = || { st ^= st << 13; st ^= st >> 7; st ^= st << 17; (st >> 11) as f64 / (1u64 << 53) as f64 - 0.5 };
        let seq: Vec<f64> = (0..ls).map(|_| if u() < 0.0 { -1.0 } else { 1.0 }).collect();
        let start = 300;
        let n = start + m * ls + 400;
        let mut rx = vec![C::new(0.0, 0.0); n];
        for k in 0..n {
            let noise = C::new(u() * 0.5, u() * 0.5);
            let sig = if k >= start && k < start + m * ls { seq[(k - start) % ls] } else { 0.0 };
            let ph = 2.0 * std::f64::consts::PI * cfo * k as f64 / fs;
            rx[k] = C::new(sig * ph.cos(), sig * ph.sin()) + noise;
        }
        let a = estimate_cfo_timing(&rx, ls, m, fs, 0, Gate::Peak);
        // The Schmidl–Cox metric plateaus for about one sub-sequence from the preamble start (fine timing resolves
        // it downstream), so the coarse timing is checked to within ls.
        assert!(a.timing >= start && a.timing <= start + ls, "timing {}", a.timing);
        assert!((a.cfo_hz - cfo).abs() < 0.5, "cfo {}", a.cfo_hz);
    }
}
