//! Stage 2's correctness gate (`prd_rust_port.md` §5.2, Tier 2): every recorded equalizer call from real noisy
//! multipath decodes (`rust/vectors/eq/`, `rust/tools/dump_eq_vectors.py`) reproduces the reference estimate and μ
//! within 1e-9 relative, and the same hard decisions.
use fractor_modem::{equalize_time_varying_fs, EqInput};
use num_complex::Complex64 as C;
use std::{fs, path::PathBuf};

struct Reader { b: Vec<u8>, at: usize }
impl Reader {
    fn c8(&mut self, n: usize) -> Vec<C> {
        (0..n).map(|_| { let re = self.f32() as f64; let im = self.f32() as f64; C::new(re, im) }).collect()
    }
    fn c16(&mut self, n: usize) -> Vec<C> { (0..n).map(|_| { let re = self.f64(); let im = self.f64(); C::new(re, im) }).collect() }
    fn f32(&mut self) -> f32 { let v = f32::from_le_bytes(self.b[self.at..self.at + 4].try_into().unwrap()); self.at += 4; v }
    fn f64(&mut self) -> f64 { let v = f64::from_le_bytes(self.b[self.at..self.at + 8].try_into().unwrap()); self.at += 8; v }
}

#[test]
fn every_recorded_call_matches_the_reference() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../vectors/eq");
    let man: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("manifest.json")).unwrap()).unwrap();
    let cases = man["cases"].as_object().unwrap();
    assert!(cases.len() >= 9);
    for (name, m) in cases {
        let n = m["n"].as_u64().unwrap() as usize;
        let l = m["l"].as_u64().unwrap() as usize;
        let mut r = Reader { b: fs::read(dir.join(format!("{name}.bin"))).unwrap(), at: 0 };
        let (y0, y1, h0, h1, xb) = (r.c8(n), r.c8(n), r.c8(n * l), r.c8(n * l), r.c8(n));
        let v: Vec<f64> = (0..n).map(|_| r.f32() as f64).collect();
        let (want_x, want_mu) = (r.c16(n), (0..n).map(|_| r.f64()).collect::<Vec<f64>>());
        assert_eq!(r.at, r.b.len(), "{name}: layout");
        let inp = EqInput { r: [&y0, &y1], h: [&h0, &h1], l, noise_var: m["noise_var"].as_f64().unwrap(),
            half_window: m["half_window"].as_u64().unwrap() as usize, block: m["block"].as_u64().unwrap() as usize,
            xbar: &xb, v: &v, tap_lead: m["tap_lead"].as_u64().unwrap() as usize };
        let (x, mu) = equalize_time_varying_fs(&inp);
        let scale = want_x.iter().map(|z| z.norm()).fold(0.0, f64::max);
        let ex = x.iter().zip(&want_x).map(|(a, b)| (a - b).norm()).fold(0.0, f64::max) / scale;
        let em = mu.iter().zip(&want_mu).map(|(a, b)| (a - b).abs()).fold(0.0, f64::max)
            / want_mu.iter().cloned().fold(0.0, f64::max);
        let mut flips = 0;
        for k in 0..n {
            let (za, zb) = (x[k] / mu[k], want_x[k] / want_mu[k]);
            if zb.norm() > 1e-6 * scale && (za.re.signum() != zb.re.signum()
                || (zb.im.abs() > 1e-6 * scale && za.im.signum() != zb.im.signum())) {
                flips += 1;
            }
        }
        println!("{name}: rel err xhat {ex:.2e} mu {em:.2e}, decision flips {flips}");
        assert!(ex < 1e-9 && em < 1e-9, "{name}: xhat {ex:.2e}, mu {em:.2e}");
        assert_eq!(flips, 0, "{name}: hard decisions differ");
    }
}
