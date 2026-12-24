//! Fractor port, Stage 2 (`docs/reference/prd_rust_port.md` §6): the T/2 time-varying MMSE soft-IC equalizer.
//!
//! A port of `modem.turbo_eq_fs.equalize_time_varying_fs` on the path every coherent rung runs
//! (`modem.turbo_qam_fs`: soft-symbol priors `xbar_in` / `v_in`, `return_estimate=True`). Per `block` symbols the
//! MMSE filter is redesigned from the stacked two-branch channel at the block centre:
//! `M = vbar·H·Hᴴ + σ²·I + ridge·I`, `f0 = M⁻¹·s` with `s` the desired-symbol column, `a = Re(sᴴf0)`,
//! `g = f0 / (1 + (1 − vbar)·a)`, `μ = a / (1 + (1 − vbar)·a)`; then the filter is applied to the received phases and
//! to the soft reconstruction of the interference, `x̂ = g ⋆ r − (g ⋆ (h ⋆ x̄) − μ·x̄)`.
//!
//! **Tier 2** of the PRD's §5.2: the reference solves with LAPACK and multiplies with BLAS, which reassociate sums,
//! so equality is a relative tolerance on `x̂` and `μ` plus identical hard decisions, not bit equality. `M` is
//! Hermitian positive definite (a Gram matrix plus a positive diagonal), so it is solved here by a complex
//! Cholesky factorisation rather than a general LU; the PRD's ridge (`MMSE_RIDGE`) is kept exactly.
//! Not ported: the `la` (BPSK `tanh`) prior path of `modem.turbo_link`, the LLR output (`return_estimate=False`).

pub mod acq;
pub mod cst;
pub mod fir;
pub mod fskacq;

use num_complex::Complex64 as C;

/// `modem.turbo_eq.MMSE_RIDGE`: the scale-relative ridge added to every MMSE design.
pub const MMSE_RIDGE: f64 = 1e-12;

/// Solve each block's MMSE design through the smaller Woodbury system (see `equalize_time_varying_fs`).
pub const WOODBURY: bool = true;

/// Arguments of one equalizer call; the branch arrays are row-major `(n, l)` for the channel series.
pub struct EqInput<'a> {
    pub r: [&'a [C]; 2],
    pub h: [&'a [C]; 2],
    pub l: usize,
    pub noise_var: f64,
    pub half_window: usize,
    pub block: usize,
    pub xbar: &'a [C],
    pub v: &'a [f64],
    pub tap_lead: usize,
}

/// `modem.turbo_eq._vbar`: the mean residual variance, clamped to `[1e-6, max(1, max v)]`.
pub fn vbar(v: &[f64]) -> f64 {
    if v.is_empty() {
        return 1e-6f64.max(0.0).min(1.0);
    }
    let ceiling = v.iter().cloned().fold(1.0f64, f64::max);
    let mean = v.iter().sum::<f64>() / v.len() as f64;
    mean.max(1e-6).min(ceiling)
}

/// Solve `M x = b` for Hermitian positive definite `M` (row-major `d x d`) by Cholesky, `M = L Lᴴ`.
pub fn solve_hpd(m: &[C], b: &[C], d: usize) -> Vec<C> {
    let mut l = vec![C::new(0.0, 0.0); d * d];
    for j in 0..d {
        let mut s = m[j * d + j].re;
        for k in 0..j {
            s -= l[j * d + k].norm_sqr();
        }
        assert!(s > 0.0, "the MMSE matrix is not positive definite");
        let ljj = s.sqrt();
        l[j * d + j] = C::new(ljj, 0.0);
        for i in (j + 1)..d {
            let mut s = m[i * d + j];
            for k in 0..j {
                s -= l[i * d + k] * l[j * d + k].conj();
            }
            l[i * d + j] = s / ljj;
        }
    }
    let mut y = vec![C::new(0.0, 0.0); d];
    for i in 0..d {
        let mut s = b[i];
        for k in 0..i {
            s -= l[i * d + k] * y[k];
        }
        y[i] = s / l[i * d + i].re;
    }
    let mut x = vec![C::new(0.0, 0.0); d];
    for i in (0..d).rev() {
        let mut s = y[i];
        for k in (i + 1)..d {
            s -= l[k * d + i].conj() * x[k];
        }
        x[i] = s / l[i * d + i].re;
    }
    x
}

/// `solve_hpd` for a matrix whose entries vanish beyond `p` off the diagonal (the Woodbury system: bandwidth L − 1).
///
/// A Cholesky factor of a banded matrix has no fill-in outside the band, so every term `solve_hpd` adds outside it
/// is an exact zero: restricting the loops to the band gives the same result to the bit at O(d·p²) instead of
/// O(d³) (2026-11-06, the Python reference's banded design, `modem.turbo_eq_fs._block_designs_banded`).
pub fn solve_hpd_banded(m: &[C], b: &[C], d: usize, p: usize) -> Vec<C> {
    let mut l = vec![C::new(0.0, 0.0); d * d];
    for j in 0..d {
        let mut s = m[j * d + j].re;
        for k in j.saturating_sub(p)..j {
            s -= l[j * d + k].norm_sqr();
        }
        assert!(s > 0.0, "the MMSE matrix is not positive definite");
        let ljj = s.sqrt();
        l[j * d + j] = C::new(ljj, 0.0);
        for i in (j + 1)..(j + p + 1).min(d) {
            let mut s = m[i * d + j];
            for k in i.saturating_sub(p)..j {
                s -= l[i * d + k] * l[j * d + k].conj();
            }
            l[i * d + j] = s / ljj;
        }
    }
    let mut y = vec![C::new(0.0, 0.0); d];
    for i in 0..d {
        let mut s = b[i];
        for k in i.saturating_sub(p)..i {
            s -= l[i * d + k] * y[k];
        }
        y[i] = s / l[i * d + i].re;
    }
    let mut x = vec![C::new(0.0, 0.0); d];
    for i in (0..d).rev() {
        let mut s = y[i];
        for k in (i + 1)..(i + p + 1).min(d) {
            s -= l[k * d + i].conj() * x[k];
        }
        x[i] = s / l[i * d + i].re;
    }
    x
}

/// The equalizer: returns `(x̂, μ)` with μ clipped below at 1e-6, as the reference's `return_estimate=True`.
pub fn equalize_time_varying_fs(inp: &EqInput) -> (Vec<C>, Vec<f64>) {
    const Q: usize = 2;
    let n = inp.r[0].len();
    let (l, nw, p) = (inp.l, inp.half_window, inp.tap_lead);
    let nf = 2 * nw + 1;
    let rows = Q * nf;
    assert!(p < l, "tap_lead {p} outside [0, L={l})");
    let vb = vbar(inp.v);

    let mut g_all = vec![C::new(0.0, 0.0); n * rows];
    let mut mu = vec![0.0f64; n];
    let mut mm = vec![C::new(0.0, 0.0); rows * rows];
    let mut bstart = 0;
    while bstart < n {
        let bend = (bstart + inp.block).min(n);
        let centre = (bstart + inp.block / 2).min(n - 1);
        // Row (q, i) of the stacked channel holds branch q's L taps at columns i .. i+L-1, so
        // (H·Hᴴ)[(q,i),(q',j)] = Σ_t h_q[t]·conj(h_q'[t + i − j]) depends only on (q, q', i − j): the product is
        // block-Toeplitz and follows from four tap correlations of length 2L−1, not a dense rows²·cols product.
        let hb = [&inp.h[0][centre * l..centre * l + l], &inp.h[1][centre * l..centre * l + l]];
        let span = 2 * l - 1;
        let mut corr = [[C::new(0.0, 0.0); 64]; 4];
        assert!(span <= 64, "channel longer than the correlation table");
        for qa in 0..Q {
            for qb in 0..Q {
                for di in 0..span {
                    let d = di as isize - (l as isize - 1);    // d = i − j
                    let mut acc = C::new(0.0, 0.0);
                    for t in 0..l {
                        let u = t as isize + d;
                        if u >= 0 && (u as usize) < l {
                            acc += hb[qa][t] * hb[qb][u as usize].conj();
                        }
                    }
                    corr[qa * Q + qb][di] = acc;
                }
            }
        }
        let s: Vec<C> = (0..rows).map(|r| {
            let (q, i) = (r / nf, r % nf);
            let t = (nw + p) as isize - i as isize;          // column nw+P of row (q, i) holds tap t
            if t >= 0 && (t as usize) < l { hb[q][t as usize] } else { C::new(0.0, 0.0) }
        }).collect();
        for a in 0..rows {
            let (qa, i) = (a / nf, a % nf);
            for b in 0..rows {
                let (qb, j) = (b / nf, b % nf);
                let d = i as isize - j as isize;
                let v = if d.unsigned_abs() < l { corr[qa * Q + qb][(d + l as isize - 1) as usize] }
                        else { C::new(0.0, 0.0) };
                mm[a * rows + b] = v * vb;
            }
            mm[a * rows + a] += C::new(inp.noise_var, 0.0);
        }
        let tr: f64 = (0..rows).map(|i| mm[i * rows + i].re).sum::<f64>() / rows as f64;
        let f0 = if WOODBURY {
            // M = c·I + vbar·H·Hᴴ with c = σ² + ridge·tr, so by Woodbury
            // M⁻¹·s = (s − H·A⁻¹·Hᴴ·s) / c with A = Hᴴ·H + (c / vbar)·I, a cols×cols system (cols = nf + L − 1)
            // instead of rows×rows (rows = 2·nf). Exact algebra; a different factorisation, so Tier 2.
            let c = inp.noise_var + MMSE_RIDGE * tr;
            let cols = nf + l - 1;
            let mut a = vec![C::new(0.0, 0.0); cols * cols];
            let mut hs = vec![C::new(0.0, 0.0); cols];
            for q in 0..Q {
                for i in 0..nf {
                    let sr = s[q * nf + i];
                    for t1 in 0..l {
                        let h1c = hb[q][t1].conj();
                        hs[i + t1] += h1c * sr;
                        for t2 in 0..l {
                            a[(i + t1) * cols + i + t2] += h1c * hb[q][t2];
                        }
                    }
                }
            }
            for k in 0..cols {
                a[k * cols + k] += C::new(c / vb, 0.0);
            }
            let w = solve_hpd_banded(&a, &hs, cols, l - 1);
            (0..rows).map(|r| {
                let (q, i) = (r / nf, r % nf);
                let mut hw = C::new(0.0, 0.0);
                for t in 0..l {
                    hw += hb[q][t] * w[i + t];
                }
                (s[r] - hw) / c
            }).collect::<Vec<C>>()
        } else {
            for i in 0..rows {
                mm[i * rows + i] += C::new(MMSE_RIDGE * tr, 0.0);
            }
            solve_hpd(&mm, &s, rows)
        };
        let a: f64 = s.iter().zip(&f0).map(|(si, fi)| (si.conj() * fi).re).sum();
        let den = 1.0 + (1.0 - vb) * a;
        for k in bstart..bend {
            for r in 0..rows {
                g_all[k * rows + r] = f0[r] / den;
            }
            mu[k] = a / den;
        }
        bstart += inp.block;
    }

    let mut ey = vec![C::new(0.0, 0.0); n];
    let mut icf = vec![C::new(0.0, 0.0); n];
    // The streams zero-padded by the filter's reach, so the inner loops index without a bounds test (the same
    // terms, in the same order, as `at`).
    let zero = C::new(0.0, 0.0);
    let mut xp = vec![zero; n + l + p];
    xp[l - 1..l - 1 + n].copy_from_slice(inp.xbar);             // xp[k + l − 1] = x̄[k]
    let mut rp = vec![zero; n + 2 * nw];
    let mut yp = vec![zero; n + 2 * nw];
    for q in 0..Q {
        let (rq, hq) = (inp.r[q], inp.h[q]);
        for k in 0..n {
            let mut acc = zero;
            for t in 0..l {
                acc += hq[k * l + t] * xp[k + l - 1 + p - t];       // x̄[k + P − t]
            }
            yp[k + nw] = acc;
        }
        rp[nw..nw + n].copy_from_slice(rq);
        for k in 0..n {
            let (mut e, mut c) = (zero, zero);
            let g = &g_all[k * rows + q * nf..k * rows + (q + 1) * nf];
            for i in 0..nf {
                let gi = g[i].conj();
                e += gi * rp[k + 2 * nw - i];                      // r_q[k + nw − i]
                c += gi * yp[k + 2 * nw - i];
            }
            ey[k] += e;
            icf[k] += c;
        }
    }
    let xhat: Vec<C> = (0..n).map(|k| ey[k] - (icf[k] - inp.xbar[k] * mu[k])).collect();
    let mu_c: Vec<f64> = mu.iter().map(|&m| m.max(1e-6)).collect();
    (xhat, mu_c)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cholesky_solves_a_small_hermitian_system() {
        let m = vec![C::new(4.0, 0.0), C::new(1.0, 1.0), C::new(1.0, -1.0), C::new(3.0, 0.0)];
        let x_true = vec![C::new(1.0, -2.0), C::new(0.5, 0.25)];
        let b: Vec<C> = (0..2).map(|i| (0..2).map(|j| m[i * 2 + j] * x_true[j]).sum()).collect();
        let x = solve_hpd(&m, &b, 2);
        for (a, e) in x.iter().zip(&x_true) {
            assert!((a - e).norm() < 1e-12);
        }
    }

    /// On a banded system the banded solve is the dense solve to the bit (no fill-in outside the band).
    #[test]
    fn the_banded_solve_is_the_dense_solve_on_a_banded_system() {
        for (d, p) in [(40usize, 11usize), (7, 0), (9, 1), (5, 4), (52, 11)] {
            let mut m = vec![C::new(0.0, 0.0); d * d];
            let mut seed = 0x2545F4914F6CDD1Du64 ^ (d as u64 * 31 + p as u64);
            let mut rnd = || { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; (seed as f64 / u64::MAX as f64) - 0.5 };
            for i in 0..d {
                for j in 0..i {
                    if i - j <= p {
                        let z = C::new(rnd(), rnd());
                        m[i * d + j] = z;
                        m[j * d + i] = z.conj();
                    }
                }
                m[i * d + i] = C::new(2.0 * (p as f64 + 1.0) + rnd().abs(), 0.0);
            }
            let b: Vec<C> = (0..d).map(|_| C::new(rnd(), rnd())).collect();
            let (x1, x2) = (solve_hpd(&m, &b, d), solve_hpd_banded(&m, &b, d, p));
            for (a, e) in x1.iter().zip(&x2) {
                assert_eq!(a.re.to_bits(), e.re.to_bits());
                assert_eq!(a.im.to_bits(), e.im.to_bits());
            }
        }
    }

    /// A flat unit channel with perfect priors and no noise: the soft-IC estimate returns the symbols.
    #[test]
    fn flat_channel_returns_the_symbols() {
        let n = 64;
        let l = 3;
        let xs: Vec<C> = (0..n).map(|k| C::new(if k % 3 == 0 { -1.0 } else { 1.0 }, 0.0)).collect();
        let mut h = vec![C::new(0.0, 0.0); n * l];
        for k in 0..n {
            h[k * l] = C::new(1.0, 0.0);
        }
        let zero = vec![C::new(0.0, 0.0); n];
        let v = vec![1.0; n];
        let inp = EqInput { r: [&xs, &zero], h: [&h, &vec![C::new(0.0, 0.0); n * l]], l, noise_var: 1e-3,
                            half_window: 4, block: 16, xbar: &zero, v: &v, tap_lead: 0 };
        let (xhat, mu) = equalize_time_varying_fs(&inp);
        for k in 8..n - 8 {
            let z = xhat[k] / mu[k];
            assert!((z - xs[k]).norm() < 1e-2, "symbol {k}: {z} vs {}", xs[k]);
        }
    }
}
