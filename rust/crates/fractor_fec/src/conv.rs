//! The robust family's payload decoder: a port of `fec.convolutional.ConvCode` (feed-forward rate-1/n code,
//! zero-terminated, soft Viterbi with a-priori known-bit claims; unchanged since 2026-09-26).
//!
//! Viterbi is comparisons and sums: branch metrics are `Σ_j sign·LLR_j` with ±1 signs (products exact), path metrics
//! add them step by step, and the survivor rule keeps input 0 on a tie (the reference's strict `c1 > c0`). Hard
//! claims assign `FORBIDDEN` (never accumulate it); soft claims add `(1 − 2u)·L_a`. Bit-exact decoded bits.

/// `fec.convolutional._FORBIDDEN`.
pub const FORBIDDEN: f64 = -1e18;

pub struct ConvCode {
    pub k_len: usize,
    m: usize,
    n: usize,
    states: usize,
    next_state: Vec<[usize; 2]>,
    out_signs: Vec<[[f64; 8]; 2]>,
    pred_state: Vec<[usize; 2]>,
    pred_input: Vec<[usize; 2]>,
}

/// A receiver's a-priori claim over the message bits: `conf` infinite for a hard claim.
pub struct Known<'a> { pub mask: &'a [u8], pub values: &'a [u8], pub conf: &'a [f64] }

impl ConvCode {
    pub fn new(constraint_length: usize, polys: &[u32]) -> Self {
        let (m, n) = (constraint_length - 1, polys.len());
        assert!(n <= 8);
        let s_n = 1usize << m;
        let mut next_state = vec![[0usize; 2]; s_n];
        let mut out_signs = vec![[[0.0f64; 8]; 2]; s_n];
        for s in 0..s_n {
            for u in 0..2 {
                let window = (u << m) | s;
                for (j, &g) in polys.iter().enumerate() {
                    let bit = ((window as u32) & g).count_ones() & 1;
                    out_signs[s][u][j] = 1.0 - 2.0 * bit as f64;
                }
                next_state[s][u] = (u << (m - 1)) | (s >> 1);
            }
        }
        let mut pred_state = vec![[usize::MAX; 2]; s_n];
        let mut pred_input = vec![[0usize; 2]; s_n];
        let mut fill = vec![0usize; s_n];
        for s in 0..s_n {
            for u in 0..2 {
                let ns = next_state[s][u];
                pred_state[ns][fill[ns]] = s;
                pred_input[ns][fill[ns]] = u;
                fill[ns] += 1;
            }
        }
        ConvCode { k_len: constraint_length, m, n, states: s_n, next_state, out_signs, pred_state, pred_input }
    }

    /// Soft Viterbi: `(k + m)·n` coded-bit LLRs (LLR > 0 favours 0) → the `k` message bits.
    pub fn decode_soft(&self, llr: &[f64], known: Option<&Known>) -> Vec<u8> {
        let (n, s_n) = (self.n, self.states);
        let t_len = llr.len() / n;
        assert!(t_len > self.m && llr.len() == t_len * n);
        let k = t_len - self.m;
        let mut pm = vec![FORBIDDEN; s_n];
        pm[0] = 0.0;
        let mut back_state = vec![0usize; t_len * s_n];
        let mut back_input = vec![0u8; t_len * s_n];
        let mut bm = vec![[0.0f64; 2]; s_n];
        let mut next = vec![0.0f64; s_n];
        for step in 0..t_len {
            let l = &llr[step * n..step * n + n];
            for s in 0..s_n {
                for u in 0..2 {
                    let mut acc = 0.0f64;
                    for j in 0..n { acc += self.out_signs[s][u][j] * l[j]; }
                    bm[s][u] = acc;
                }
            }
            let claim = known.and_then(|kn| if step < k && kn.mask[step] != 0 { Some((kn.values[step], kn.conf[step])) } else { None });
            for s in 0..s_n {
                let (p0, p1) = (self.pred_state[s][0], self.pred_state[s][1]);
                let (u0, u1) = (self.pred_input[s][0], self.pred_input[s][1]);
                let mut c0 = pm[p0] + bm[p0][u0];
                let mut c1 = pm[p1] + bm[p1][u1];
                if let Some((want, conf)) = claim {
                    if conf.is_infinite() {
                        if u0 != want as usize { c0 = FORBIDDEN; }
                        if u1 != want as usize { c1 = FORBIDDEN; }
                    } else {
                        let la = (1.0 - 2.0 * want as f64) * conf;
                        c0 += (1.0 - 2.0 * u0 as f64) * la;
                        c1 += (1.0 - 2.0 * u1 as f64) * la;
                    }
                }
                let take1 = c1 > c0;
                next[s] = if take1 { c1 } else { c0 };
                back_state[step * s_n + s] = if take1 { p1 } else { p0 };
                back_input[step * s_n + s] = if take1 { u1 as u8 } else { u0 as u8 };
            }
            pm.copy_from_slice(&next);
        }
        let mut inputs = vec![0u8; t_len];
        let mut cur = 0usize;
        for step in (0..t_len).rev() {
            inputs[step] = back_input[step * s_n + cur];
            cur = back_state[step * s_n + cur];
        }
        inputs.truncate(k);
        inputs
    }

    /// Encode a `k`-bit message (zero-terminated): `(k + m)·n` coded bits.
    pub fn encode(&self, msg: &[u8]) -> Vec<u8> {
        let mut out = Vec::with_capacity((msg.len() + self.m) * self.n);
        let mut state = 0usize;
        for &u in msg.iter().chain(std::iter::repeat(&0u8).take(self.m)) {
            for j in 0..self.n { out.push(((1.0 - self.out_signs[state][u as usize][j]) / 2.0) as u8); }
            state = self.next_state[state][u as usize];
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The classic K=7 r1/2 code decodes a clean codeword and corrects scattered errors.
    #[test]
    fn k7_round_trip() {
        let c = ConvCode::new(7, &[0o171, 0o133]);
        let msg: Vec<u8> = (0..60).map(|i| ((i * 7 + 3) % 5 < 2) as u8).collect();
        let cw = c.encode(&msg);
        let mut llr: Vec<f64> = cw.iter().map(|&b| if b == 0 { 2.0 } else { -2.0 }).collect();
        for i in (5..llr.len()).step_by(17) { llr[i] = -llr[i] * 0.5; }
        assert_eq!(c.decode_soft(&llr, None), msg);
    }
}
