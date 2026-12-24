//! Stage 3's detector gate: exact timing, CFO / metric / median within 1e-12 relative (`rust/vectors/acq/`).
use fractor_modem::acq::{estimate_cfo_timing, Gate};
use num_complex::Complex64 as C;
use std::{fs, path::PathBuf};
#[test]
fn every_recorded_acquisition_matches() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../vectors/acq");
    let man: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("manifest.json")).unwrap()).unwrap();
    let cases = man["cases"].as_object().unwrap();
    assert!(cases.len() >= 6);
    for (k, c) in cases {
        let n = c["n"].as_u64().unwrap() as usize;
        let raw = fs::read(dir.join(format!("{k}.bin"))).unwrap();
        let f = |i: usize| f32::from_le_bytes(raw[4 * i..4 * i + 4].try_into().unwrap()) as f64;
        let rx: Vec<C> = (0..n).map(|i| C::new(f(2 * i), f(2 * i + 1))).collect();
        let gate = match c["gate"].as_str().unwrap() { "peak" => Gate::Peak, "legacy" => Gate::Legacy, _ => Gate::Cs };
        let a = estimate_cfo_timing(&rx, c["ls"].as_u64().unwrap() as usize, c["m"].as_u64().unwrap() as usize,
            c["fs"].as_f64().unwrap(), c["search_start"].as_u64().unwrap() as usize, gate);
        let rel = |x: f64, y: f64| (x - y).abs() / y.abs().max(1e-300);
        let (wc, wm, wd) = (c["cfo_hz"].as_f64().unwrap(), c["metric"].as_f64().unwrap(), c["metric_median"].as_f64().unwrap());
        println!("{k}: timing {} (want {}), cfo {:.3e} metric {:.3e} median {:.3e} rel",
                 a.timing, c["timing"], (a.cfo_hz - wc).abs(), rel(a.metric, wm), rel(a.metric_median, wd));
        assert_eq!(a.timing as u64, c["timing"].as_u64().unwrap(), "{k}: timing must match exactly");
        assert!((a.cfo_hz - wc).abs() <= 1e-9 * wc.abs().max(1.0), "{k}: cfo");
        assert!(rel(a.metric, wm) < 1e-12 && rel(a.metric_median, wd) < 1e-12, "{k}: metric / median");
    }
}
