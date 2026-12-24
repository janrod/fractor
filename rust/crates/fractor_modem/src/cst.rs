//! Stage 2b: the constellation's soft symbol and max-log BICM-ID demapper, a port of
//! `modem.constellation.Constellation.soft_symbol` / `.demap` (unchanged since 2026-09-08).
//!
//! Tier 2 (`prd_rust_port.md` §5.2): the priors go through `logaddexp` / `exp`, whose libm results may differ in the
//! last ulp, so the gate is a relative tolerance plus identical LLR signs. `logaddexp` follows NumPy's own
//! formulation (`npy_logaddexp`): equal arguments give `x + ln 2`, otherwise `max + ln_1p(exp(−|x − y|))`.
//! LLR convention as the reference: LLR > 0 favours bit 0.

use num_complex::Complex64 as C;

/// A complex alphabet with a fixed bit labelling (labels MSB first, `m x b`).
pub struct Constellation {
    pub points: Vec<C>,
    pub labels: Vec<u8>,
    pub m: usize,
    pub b: usize,
}

fn logaddexp(x: f64, y: f64) -> f64 {
    if x == y {
        return x + std::f64::consts::LN_2;
    }
    let tmp = x - y;
    if tmp > 0.0 { x + (-tmp).exp().ln_1p() } else if tmp <= 0.0 { y + tmp.exp().ln_1p() } else { tmp }
}

impl Constellation {
    /// Per-symbol log-prior of every point from a priori bit LLRs (`la`: `n*b`), row-major `(n, m)`.
    fn sym_logpriors(&self, la: &[f64]) -> Vec<f64> {
        let n = la.len() / self.b;
        let mut out = vec![0.0f64; n * self.m];
        let (mut lp0, mut lp1) = (vec![0.0f64; self.b], vec![0.0f64; self.b]);
        for s in 0..n {
            // log P(bit = 0) = −logaddexp(0, −L) and log P(bit = 1) = −logaddexp(0, L), once per (symbol, bit) as the
            // reference does; the per-point sum then only selects (it computed 196k logaddexp per 64-QAM call when
            // evaluated per point, 2.7x slower than NumPy).
            for k in 0..self.b {
                let l = la[s * self.b + k];
                lp0[k] = -logaddexp(0.0, -l);
                lp1[k] = -logaddexp(0.0, l);
            }
            for p in 0..self.m {
                let mut acc = 0.0f64;
                for k in 0..self.b {
                    acc += if self.labels[p * self.b + k] == 0 { lp0[k] } else { lp1[k] };
                }
                out[s * self.m + p] = acc;
            }
        }
        out
    }

    /// Soft symbol mean and conditional residual variance (`E[|x|² | La] − |x̄|²`, clamped at 0).
    pub fn soft_symbol(&self, la: &[f64]) -> (Vec<C>, Vec<f64>) {
        let n = la.len() / self.b;
        let lpr = self.sym_logpriors(la);
        let mut xbar = vec![C::new(0.0, 0.0); n];
        let mut v = vec![0.0f64; n];
        let mut p = vec![0.0f64; self.m];
        for s in 0..n {
            let row = &lpr[s * self.m..(s + 1) * self.m];
            let mx = row.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
            let mut tot = 0.0;
            for k in 0..self.m {
                p[k] = (row[k] - mx).exp();
                tot += p[k];
            }
            let (mut xb, mut e2) = (C::new(0.0, 0.0), 0.0f64);
            for k in 0..self.m {
                let pk = p[k] / tot;
                xb += self.points[k] * pk;
                e2 += pk * self.points[k].norm_sqr();
            }
            xbar[s] = xb;
            v[s] = (e2 - xb.norm_sqr()).max(0.0);
        }
        (xbar, v)
    }

    /// Max-log extrinsic bit LLRs from `z ≈ x + CN(0, n0)` and optional a priori `la` (`n*b`).
    pub fn demap(&self, z: &[C], n0: &[f64], la: Option<&[f64]>) -> Vec<f64> {
        let n = z.len();
        let lpr = la.map(|l| self.sym_logpriors(l));
        let mut out = vec![0.0f64; n * self.b];
        let mut met = vec![0.0f64; self.m];
        for s in 0..n {
            let den = n0[s].max(1e-12);
            for p in 0..self.m {
                let d = -((z[s] - self.points[p]).norm_sqr()) / den;
                met[p] = match &lpr { Some(l) => d + l[s * self.m + p], None => d };
            }
            for k in 0..self.b {
                let (mut b0, mut b1) = (f64::NEG_INFINITY, f64::NEG_INFINITY);
                for p in 0..self.m {
                    if self.labels[p * self.b + k] == 0 { b0 = b0.max(met[p]); } else { b1 = b1.max(met[p]); }
                }
                let mut llr = b0 - b1;
                if let Some(l) = la {
                    llr -= l[s * self.b + k];
                }
                out[s * self.b + k] = llr;
            }
        }
        out
    }
}
