//! The matched filter's gate (Tier 2): every recorded call (`rust/vectors/fir/`) within 1e-12 relative.
use fractor_modem::fir::rx_convolve;
use num_complex::Complex64 as C;
use std::{fs, path::PathBuf};
fn f64s(b: &[u8], at: &mut usize, n: usize) -> Vec<f64> {
    let v = (0..n).map(|k| f64::from_le_bytes(b[*at + 8 * k..*at + 8 * k + 8].try_into().unwrap())).collect(); *at += 8 * n; v
}
#[test]
fn every_recorded_call_matches() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../vectors/fir");
    let man: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("manifest.json")).unwrap()).unwrap();
    for (k, c) in man["cases"].as_object().unwrap() {
        let (n, m) = (c["n"].as_u64().unwrap() as usize, c["m"].as_u64().unwrap() as usize);
        let raw = fs::read(dir.join(format!("{k}.bin"))).unwrap();
        let mut at = 0;
        let af = f64s(&raw, &mut at, 2 * n);
        let a: Vec<C> = (0..n).map(|i| C::new(af[2 * i], af[2 * i + 1])).collect();
        let b = f64s(&raw, &mut at, m);
        let wf = f64s(&raw, &mut at, 2 * (n + m - 1));
        assert_eq!(at, raw.len());
        let got = rx_convolve(&a, &b);
        let scale = (0..n + m - 1).map(|i| C::new(wf[2 * i], wf[2 * i + 1]).norm()).fold(0.0, f64::max);
        let err = got.iter().enumerate().map(|(i, z)| (z - C::new(wf[2 * i], wf[2 * i + 1])).norm()).fold(0.0, f64::max) / scale;
        println!("{k}: n {n} m {m} rel err {err:.2e}");
        assert!(err < 1e-12, "{k}: {err:.2e}");
    }
}
