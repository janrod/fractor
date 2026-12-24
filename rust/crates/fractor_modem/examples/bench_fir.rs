//! Matched-filter time per recorded call (median of 51): `case microseconds`.
use fractor_modem::fir::rx_convolve;
use num_complex::Complex64 as C;
use std::{fs, path::PathBuf, time::Instant};
fn main() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../vectors/fir");
    let man: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("manifest.json")).unwrap()).unwrap();
    for (k, c) in man["cases"].as_object().unwrap() {
        let (n, m) = (c["n"].as_u64().unwrap() as usize, c["m"].as_u64().unwrap() as usize);
        let raw = fs::read(dir.join(format!("{k}.bin"))).unwrap();
        let f = |i: usize| f64::from_le_bytes(raw[8 * i..8 * i + 8].try_into().unwrap());
        let a: Vec<C> = (0..n).map(|i| C::new(f(2 * i), f(2 * i + 1))).collect();
        let b: Vec<f64> = (0..m).map(|j| f(2 * n + j)).collect();
        let mut t = vec![];
        for _ in 0..51 { let s = Instant::now(); std::hint::black_box(rx_convolve(&a, &b)); t.push(s.elapsed().as_secs_f64() * 1e6); }
        t.sort_by(|x, y| x.partial_cmp(y).unwrap());
        println!("{k} {:.1}", t[25]);
    }
}
