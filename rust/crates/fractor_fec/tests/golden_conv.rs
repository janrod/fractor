//! The Viterbi decoder's gate: every recorded robust-family decode (`rust/vectors/conv/`) yields exactly the
//! reference's message bits, with and without known-bit claims.
use fractor_fec::conv::{ConvCode, Known};
use std::{fs, path::PathBuf};
#[test]
fn every_recorded_decode_matches() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../vectors/conv");
    let man: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("manifest.json")).unwrap()).unwrap();
    let cases = man["cases"].as_object().unwrap();
    assert!(cases.len() >= 6);
    for (key, c) in cases {
        let (nl, k) = (c["n_llr"].as_u64().unwrap() as usize, c["k"].as_u64().unwrap() as usize);
        let polys: Vec<u32> = c["polys"].as_array().unwrap().iter().map(|p| p.as_u64().unwrap() as u32).collect();
        let code = ConvCode::new(c["K"].as_u64().unwrap() as usize, &polys);
        let raw = fs::read(dir.join(format!("{key}.bin"))).unwrap();
        let f8 = |i: usize| f64::from_le_bytes(raw[8 * i..8 * i + 8].try_into().unwrap());
        let llr: Vec<f64> = (0..nl).map(f8).collect();
        let mut at = 8 * nl;
        let (mask, vals, conf);
        let known = if c["has_known"].as_bool().unwrap() {
            mask = raw[at..at + k].to_vec(); at += k;
            vals = raw[at..at + k].to_vec(); at += k;
            conf = (0..k).map(|i| f64::from_le_bytes(raw[at + 8 * i..at + 8 * i + 8].try_into().unwrap())).collect::<Vec<f64>>();
            at += 8 * k;
            Some(Known { mask: &mask, values: &vals, conf: &conf })
        } else { None };
        let want = &raw[at..at + k];
        assert_eq!(at + k, raw.len(), "{key}: layout");
        let got = code.decode_soft(&llr, known.as_ref());
        let diff = got.iter().zip(want).filter(|(a, b)| a != b).count();
        println!("{key}: {k} bits, {diff} differ");
        assert_eq!(diff, 0, "{key}");
    }
}
