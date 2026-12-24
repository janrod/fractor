//! Fractor port, Stage 1 (`docs/reference/prd_rust_port.md` §6): the normalized min-sum LDPC decoder.
//!
//! A line-for-line port of the default path of `fec/bp_decoder.py` (`BPDecoder`, `method="minsum"`, the
//! scatter-free fast path every coherent rung runs: alpha 0.8, at most 25 flooding iterations). The contract is
//! **bit-exact** float64 posteriors, hard bits and iteration counts against the Python reference
//! (`rust/vectors/bp/`, `rust/tools/dump_bp_vectors.py`). Min-sum is comparisons, sign flips, one multiply by
//! alpha and sums; the sums are the only order-sensitive step, and this keeps NumPy's: each variable's incoming
//! check messages are added sequentially in edge order starting from 0.0 (`np.bincount(var, weights=cv)`), and the
//! channel LLR is added after. Stable Rust has no fast-math and does not contract to FMA unless asked, which is the
//! §5.3 requirement.
//!
//! LLR convention as the reference: L > 0 favours bit 0; the hard decision is `bit = (L < 0)`.
//! Not ported: `method="sumproduct"` (libm tanh / atanh / log, the tolerance tier) and the legacy `ufunc.at` path.

pub mod conv;

/// One decode's result, the fields of the reference's `DecodeOutput`.
#[derive(Debug, Clone)]
pub struct DecodeOutput {
    pub bits: Vec<u8>,
    pub llr: Vec<f64>,
    pub iterations: usize,
    pub success: bool,
}

/// A normalized min-sum decoder bound to a parity-check matrix given as its Tanner-graph edges.
#[derive(Debug, Clone)]
pub struct BpDecoder {
    m: usize,
    n: usize,
    max_iter: usize,
    alpha: f64,
    chk: Vec<usize>,
    var: Vec<usize>,
    /// Start of each check's contiguous edge segment (edges are row-major), plus a final end marker.
    seg: Vec<usize>,
}

impl BpDecoder {
    /// Build from edges listed row-major (sorted by check, as `np.nonzero(H)` returns them).
    ///
    /// Every check must have at least one edge: that is the condition under which the reference takes the fast
    /// path this ports, and the condition every shipped code meets.
    pub fn from_edges(m: usize, n: usize, edges: &[(usize, usize)], max_iter: usize, alpha: f64) -> Self {
        let mut chk = Vec::with_capacity(edges.len());
        let mut var = Vec::with_capacity(edges.len());
        for &(c, v) in edges {
            assert!(c < m && v < n, "edge ({c}, {v}) outside a {m}x{n} matrix");
            if let Some(&last) = chk.last() {
                assert!(c >= last, "edges must be row-major (sorted by check)");
            }
            chk.push(c);
            var.push(v);
        }
        let mut seg = Vec::with_capacity(m + 1);
        for (e, &c) in chk.iter().enumerate() {
            if e == 0 || c != chk[e - 1] {
                assert_eq!(c, seg.len(), "check {c} has no edge: the fast path needs every degree > 0");
                seg.push(e);
            }
        }
        assert_eq!(seg.len(), m, "every check needs at least one edge");
        seg.push(chk.len());
        BpDecoder { m, n, max_iter, alpha, chk, var, seg }
    }

    pub fn n(&self) -> usize {
        self.n
    }

    /// Decode from per-bit channel LLRs (length N).
    pub fn decode(&self, channel_llr: &[f64]) -> DecodeOutput {
        assert_eq!(channel_llr.len(), self.n);
        let ne = self.chk.len();
        let mut vc: Vec<f64> = self.var.iter().map(|&v| channel_llr[v]).collect();
        let mut cv = vec![0.0f64; ne];
        let mut acc = vec![0.0f64; self.n];
        let mut post = channel_llr.to_vec();
        let mut bits: Vec<u8> = channel_llr.iter().map(|&l| (l < 0.0) as u8).collect();
        let mut syndrome = vec![0u32; self.m];
        let mut success = false;
        let mut it = 0;
        for i in 1..=self.max_iter {
            it = i;
            self.check_update(&vc, &mut cv);
            // total = channel_llr + bincount(var, weights=cv): per-variable sums in edge order from 0.0.
            acc.iter_mut().for_each(|a| *a = 0.0);
            for e in 0..ne {
                acc[self.var[e]] += cv[e];
            }
            for v in 0..self.n {
                post[v] = channel_llr[v] + acc[v];
            }
            for e in 0..ne {
                vc[e] = post[self.var[e]] - cv[e];
            }
            for v in 0..self.n {
                bits[v] = (post[v] < 0.0) as u8;
            }
            syndrome.iter_mut().for_each(|s| *s = 0);
            for e in 0..ne {
                if bits[self.var[e]] == 1 {
                    syndrome[self.chk[e]] += 1;
                }
            }
            if syndrome.iter().all(|&s| s & 1 == 0) {
                // A NaN posterior hard-decides to 0 and satisfies every check: not evidence of a decode.
                success = post.iter().all(|p| p.is_finite());
                break;
            }
        }
        DecodeOutput { bits, llr: post, iterations: it, success }
    }

    /// Normalized min-sum check-to-variable messages (the reference's `_check_update`, fast path).
    fn check_update(&self, vc: &[f64], cv: &mut [f64]) {
        for c in 0..self.m {
            let (lo, hi) = (self.seg[c], self.seg[c + 1]);
            let mut neg = 0usize;
            let mut min1 = f64::INFINITY;
            for &x in &vc[lo..hi] {
                if x < 0.0 {
                    neg += 1;
                }
                let a = x.abs();
                if a < min1 {
                    min1 = a;
                }
            }
            // Second minimum: the minimum over edges whose magnitude is not min1; a tie at min1 makes it min1.
            let mut cnt_min1 = 0usize;
            let mut min2 = f64::INFINITY;
            for &x in &vc[lo..hi] {
                let a = x.abs();
                if a == min1 {
                    cnt_min1 += 1;
                } else if a < min2 {
                    min2 = a;
                }
            }
            if cnt_min1 >= 2 {
                min2 = min1;
            }
            let total_sign: i64 = 1 - 2 * (neg as i64 % 2);
            for e in lo..hi {
                let x = vc[e];
                let self_sign: i64 = if x < 0.0 { -1 } else { 1 };
                let sign_excl = (total_sign * self_sign) as f64;
                let mut mag_excl = if x.abs() == min1 { min2 } else { min1 };
                if mag_excl.is_infinite() {
                    mag_excl = 0.0; // a degree-1 check has no other edge: no information
                }
                cv[e] = self.alpha * sign_excl * mag_excl;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The (7,4) Hamming code: a single flipped bit is corrected, and a clean word stops after one iteration.
    #[test]
    fn hamming_corrects_one_error() {
        let h = [[1, 1, 0, 1, 1, 0, 0], [1, 0, 1, 1, 0, 1, 0], [0, 1, 1, 1, 0, 0, 1]];
        let mut edges = vec![];
        for (c, row) in h.iter().enumerate() {
            for (v, &b) in row.iter().enumerate() {
                if b == 1 {
                    edges.push((c, v));
                }
            }
        }
        let d = BpDecoder::from_edges(3, 7, &edges, 25, 0.8);
        let clean = vec![4.0; 7];
        let o = d.decode(&clean);
        assert!(o.success && o.iterations == 1 && o.bits.iter().all(|&b| b == 0));
        let mut noisy = clean.clone();
        noisy[3] = -1.0;
        let o = d.decode(&noisy);
        assert!(o.success && o.bits.iter().all(|&b| b == 0));
    }
}
