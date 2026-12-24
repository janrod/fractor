//! Stage 2b's gate (Tier 2): every recorded and derived soft-symbol and demap case (`rust/vectors/cst/`) within
//! 1e-12 relative of the reference, with identical LLR signs wherever the reference LLR is not essentially zero.
use fractor_modem::cst::Constellation;
use num_complex::Complex64 as C;
use std::{collections::HashMap, fs, path::PathBuf};

fn f32s(b: &[u8], at: &mut usize, n: usize) -> Vec<f64> {
    let v = (0..n).map(|k| f32::from_le_bytes(b[*at + 4 * k..*at + 4 * k + 4].try_into().unwrap()) as f64).collect();
    *at += 4 * n; v
}
fn f64s(b: &[u8], at: &mut usize, n: usize) -> Vec<f64> {
    let v = (0..n).map(|k| f64::from_le_bytes(b[*at + 8 * k..*at + 8 * k + 8].try_into().unwrap())).collect();
    *at += 8 * n; v
}
fn c16s(b: &[u8], at: &mut usize, n: usize) -> Vec<C> {
    let f = f64s(b, at, 2 * n);
    (0..n).map(|k| C::new(f[2 * k], f[2 * k + 1])).collect()
}

#[test]
fn every_soft_symbol_and_demap_case_matches() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../vectors/cst");
    let man: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("manifest.json")).unwrap()).unwrap();
    let mut csts: HashMap<String, Constellation> = HashMap::new();
    for (name, a) in man["alphabets"].as_object().unwrap() {
        let (m, b) = (a["m"].as_u64().unwrap() as usize, a["b"].as_u64().unwrap() as usize);
        let raw = fs::read(dir.join(format!("{name}_alphabet.bin"))).unwrap();
        let mut at = 0;
        let points = c16s(&raw, &mut at, m);
        let labels = raw[at..at + m * b].to_vec();
        csts.insert(name.clone(), Constellation { points, labels, m, b });
    }
    let mut checked = 0;
    for (key, c) in man["soft"].as_object().unwrap() {
        let cst = &csts[c["alphabet"].as_str().unwrap()];
        let n = c["n"].as_u64().unwrap() as usize;
        let raw = fs::read(dir.join(format!("{key}.bin"))).unwrap();
        let mut at = 0;
        let la = f32s(&raw, &mut at, n * cst.b);
        let (wx, wv) = (c16s(&raw, &mut at, n), f64s(&raw, &mut at, n));
        let (x, v) = cst.soft_symbol(&la);
        let ex = x.iter().zip(&wx).map(|(a, b)| (a - b).norm()).fold(0.0, f64::max);
        let ev = v.iter().zip(&wv).map(|(a, b)| (a - b).abs()).fold(0.0, f64::max);
        println!("{key}: xbar abs err {ex:.2e}, v abs err {ev:.2e}");
        assert!(ex < 1e-12 && ev < 1e-12, "{key}");
        checked += 1;
    }
    for (key, c) in man["demap"].as_object().unwrap() {
        let cst = &csts[c["alphabet"].as_str().unwrap()];
        let n = c["n"].as_u64().unwrap() as usize;
        let raw = fs::read(dir.join(format!("{key}.bin"))).unwrap();
        let mut at = 0;
        let z = c16s(&raw, &mut at, n);
        let n0 = f64s(&raw, &mut at, n);
        let la = if c["has_la"].as_bool().unwrap() { Some(f32s(&raw, &mut at, n * cst.b)) } else { None };
        let want = f64s(&raw, &mut at, n * cst.b);
        assert_eq!(at, raw.len(), "{key}: layout");
        let got = cst.demap(&z, &n0, la.as_deref());
        let scale = want.iter().map(|x| x.abs()).fold(0.0, f64::max);
        let err = got.iter().zip(&want).map(|(a, b)| (a - b).abs()).fold(0.0, f64::max) / scale;
        let flips = got.iter().zip(&want).filter(|(a, b)| b.abs() > 1e-9 * scale && a.signum() != b.signum()).count();
        println!("{key}: rel err {err:.2e}, sign flips {flips}");
        assert!(err < 1e-12 && flips == 0, "{key}");
        checked += 1;
    }
    assert!(checked >= 22);
}
