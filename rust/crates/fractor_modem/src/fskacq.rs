//! The robust family's preamble acquirer: a port of `modem.fsk_acquisition.FSKAcquirer.acquire` (unchanged since
//! 2026-09-28). The tables a port would otherwise rebuild with library routines (the tone x CFO matched-filter grid,
//! the modulator's symbol waveforms, the fine stage's FFT length) are taken as inputs, so the comparison is about the
//! algorithm. Timing is compared exactly, CFO and metric to a tolerance (the grid products are BLAS sums upstream).

use num_complex::Complex64 as C;
use rustfft::FftPlanner;

pub struct FskAcquirer<'a> {
    pub grid: &'a [C],      // (m, n_cfo, sps) row-major: exp(-j2π f t / fs) per tone and CFO
    pub tones: &'a [C],     // (m, sps) the modulator's symbol waveforms
    pub pattern: &'a [i32], // L tone indices
    pub m: usize,
    pub n_cfo: usize,
    pub sps: usize,
    pub hop: usize,
    pub cfo_step: f64,
    pub cfo_range: f64,
    pub fs: f64,
    pub min_energy_spread: f64,
    pub fine: Option<(usize, usize, usize)>, // (segments, segment symbols, nfft)
}

#[derive(Debug)]
pub struct FskAcq { pub timing: usize, pub cfo_hz: f64, pub metric: f64 }

fn abs2(z: C) -> f64 { let h = z.re.hypot(z.im); h * h }

impl<'a> FskAcquirer<'a> {
    fn cfo(&self, c: usize) -> f64 { (c as f64 - ((self.n_cfo - 1) / 2) as f64) * self.cfo_step }

    /// |<rx[t .. t+sps], grid[i, c]>|² for one window.
    fn energy(&self, rx: &[C], t: usize, i: usize, c: usize) -> f64 {
        let g = &self.grid[(i * self.n_cfo + c) * self.sps..(i * self.n_cfo + c + 1) * self.sps];
        let mut acc = C::new(0.0, 0.0);
        for s in 0..self.sps { acc += rx[t + s] * g[s]; }
        abs2(acc)
    }

    fn refine_cfo(&self, row: &[f64], ci: usize) -> f64 {
        if ci > 0 && ci + 1 < row.len() {
            let (y0, y1, y2) = (row[ci - 1], row[ci], row[ci + 1]);
            let den = y0 - 2.0 * y1 + y2;
            if den != 0.0 { return self.cfo(ci) + 0.5 * (y0 - y2) / den * self.cfo_step; }
        }
        self.cfo(ci)
    }

    /// The fraction metric over CFO bins `[c_lo, c_hi)` for a preamble starting exactly at `t0`.
    fn row_at(&self, rx: &[C], t0: usize, c_lo: usize, c_hi: usize) -> Vec<f64> {
        let l_n = self.pattern.len();
        (c_lo..c_hi).map(|c| {
            let (mut num, mut den) = (0.0f64, 0.0f64);
            let mut e_lic = vec![0.0f64; self.m];
            for l in 0..l_n {
                for i in 0..self.m { e_lic[i] = self.energy(rx, t0 + l * self.sps, i, c); }
                num += e_lic[self.pattern[l] as usize];
                for i in 0..self.m { den += e_lic[i]; }
            }
            num / (den + 1e-12)
        }).collect()
    }

    pub fn acquire(&self, rx: &[C]) -> FskAcq {
        let (sps, hop, l_n, nc) = (self.sps, self.hop, self.pattern.len(), self.n_cfo);
        let starts: Vec<usize> = (0..rx.len() - sps).step_by(hop).collect();
        let offs: Vec<usize> = (0..l_n).map(|k| ((k * sps) as f64 / hop as f64).round_ties_even() as usize).collect();
        let w_n = starts.len();
        let max_w0 = w_n - offs[l_n - 1];
        // E[w][i][c]
        let mut e = vec![0.0f64; w_n * self.m * nc];
        for (w, &s) in starts.iter().enumerate() {
            for i in 0..self.m { for c in 0..nc { e[(w * self.m + i) * nc + c] = self.energy(rx, s, i, c); } }
        }
        let eall = |w: usize, c: usize| -> f64 { (0..self.m).map(|i| e[(w * self.m + i) * nc + c]).sum() };
        let mut corr = vec![0.0f64; max_w0 * nc];
        let mut num = vec![0.0f64; max_w0 * nc];
        let mut den = vec![0.0f64; max_w0 * nc];
        for k in 0..l_n {
            let p = self.pattern[k] as usize;
            for w0 in 0..max_w0 {
                let w = offs[k] + w0;
                for c in 0..nc {
                    num[w0 * nc + c] += e[(w * self.m + p) * nc + c];
                    den[w0 * nc + c] += eall(w, c);
                }
            }
        }
        for j in 0..corr.len() { corr[j] = num[j] / (den[j] + 1e-12); }
        if self.min_energy_spread > 0.0 {
            let em: Vec<f64> = (0..w_n).map(|w| (0..nc).map(|c| eall(w, c)).sum::<f64>() / nc as f64).collect();
            let bad: Vec<bool> = (0..max_w0).map(|w0| {
                let mut v: Vec<f64> = (0..l_n).map(|k| em[offs[k] + w0]).collect();
                let mean = v.iter().sum::<f64>() / l_n as f64;
                v.sort_by(|a, b| a.partial_cmp(b).unwrap());
                let med = if l_n % 2 == 1 { v[l_n / 2] } else { (v[l_n / 2 - 1] + v[l_n / 2]) / 2.0 };
                med / (mean + 1e-30) < self.min_energy_spread
            }).collect();
            if bad.iter().any(|&b| b) && !bad.iter().all(|&b| b) {
                for w0 in 0..max_w0 { if bad[w0] { for c in 0..nc { corr[w0 * nc + c] = f64::NEG_INFINITY; } } }
            }
        }
        let mut best = 0;
        for j in 1..corr.len() { if corr[j] > corr[best] { best = j; } }
        let (w0, ci) = (best / nc, best % nc);
        let metric = corr[best];
        let s0 = starts[w0];
        // refine timing at exact symbol spacing over ci ± 4 bins, then CFO over the full grid
        let (c_lo, c_hi) = (ci.saturating_sub(4), (ci + 5).min(nc));
        let last = (l_n - 1) * sps + sps - 1;
        let (mut best_val, mut best_t) = (-1.0f64, None);
        let step = (sps / 32).max(1) as isize;
        let mut d = -(hop as isize);
        while d <= hop as isize {
            let t0 = s0 as isize + d;
            if t0 >= 0 && (t0 as usize) + last < rx.len() {
                let v = self.row_at(rx, t0 as usize, c_lo, c_hi).into_iter().fold(f64::NEG_INFINITY, f64::max);
                if v > best_val { best_val = v; best_t = Some(t0 as usize); }
            }
            d += step;
        }
        let (timing, mut cfo) = match best_t {
            None => (s0, self.refine_cfo(&corr[w0 * nc..(w0 + 1) * nc], ci)),
            Some(t) => {
                let full = self.row_at(rx, t, 0, nc);
                let mut a = 0;
                for c in 1..nc { if full[c] > full[a] { a = c; } }
                (t, self.refine_cfo(&full, a))
            }
        };
        if let Some(f) = self.fine_cfo(rx, timing) { cfo = f; }
        FskAcq { timing, cfo_hz: cfo, metric }
    }

    fn fine_cfo(&self, rx: &[C], t0: usize) -> Option<f64> {
        let (segs, seg_sym, nfft) = self.fine?;
        let seg_len = seg_sym * self.sps;
        let need = segs * seg_len;
        if t0 + need > rx.len() { return None; }
        let fft = FftPlanner::<f64>::new().plan_fft_forward(nfft);
        let mut row = vec![0.0f64; nfft];
        let mut buf = vec![C::new(0.0, 0.0); nfft];
        for g in 0..segs {
            buf.iter_mut().for_each(|x| *x = C::new(0.0, 0.0));
            for s in 0..seg_len {
                let idx = g * seg_len + s;
                let sym = self.pattern[idx / self.sps] as usize;
                let refv = self.tones[sym * self.sps + idx % self.sps].conj();
                buf[s] = rx[t0 + idx] * refv;
            }
            fft.process(&mut buf);
            for k in 0..nfft { row[k] += abs2(buf[k]); }
        }
        // np.fft.fftfreq order, then keep |f| <= range, ascending in frequency
        let freq = |k: usize| -> f64 {
            let kk = if k < (nfft + 1) / 2 { k as isize } else { k as isize - nfft as isize };
            kk as f64 * self.fs / nfft as f64
        };
        let mut idx: Vec<usize> = (0..nfft).filter(|&k| freq(k).abs() <= self.cfo_range + 1e-9).collect();
        idx.sort_by(|&a, &b| freq(a).partial_cmp(&freq(b)).unwrap());
        let r: Vec<f64> = idx.iter().map(|&k| row[k]).collect();
        let mut i = 0;
        for j in 1..r.len() { if r[j] > r[i] { i = j; } }
        let mut f0 = freq(idx[i]);
        if i > 0 && i + 1 < r.len() {
            let (y0, y1, y2) = (r[i - 1], r[i], r[i + 1]);
            let den = y0 - 2.0 * y1 + y2;
            if den != 0.0 { f0 += 0.5 * (y0 - y2) / den * (self.fs / nfft as f64); }
        }
        Some(f0)
    }
}
