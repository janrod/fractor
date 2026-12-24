//! The FSK acquirer's gate: exact timing, CFO within 1e-6 Hz, metric within 1e-12 relative (`rust/vectors/fskacq/`).
use fractor_modem::fskacq::FskAcquirer;
use num_complex::Complex64 as C;
use std::{fs, path::PathBuf};
fn c16(b: &[u8], at: &mut usize, n: usize) -> Vec<C> {
    let v = (0..n).map(|k| { let o = *at + 16 * k; C::new(f64::from_le_bytes(b[o..o + 8].try_into().unwrap()),
        f64::from_le_bytes(b[o + 8..o + 16].try_into().unwrap())) }).collect(); *at += 16 * n; v
}
#[test]
fn every_recorded_acquisition_matches() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../vectors/fskacq");
    let man: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("manifest.json")).unwrap()).unwrap();
    for (key, c) in man["cases"].as_object().unwrap() {
        let r = &man["rungs"][c["rung"].as_u64().unwrap().to_string()];
        let u = |k: &str| r[k].as_u64().unwrap() as usize;
        let (m, nc, sps, l) = (u("m"), u("n_cfo"), u("sps"), u("L"));
        let tb = fs::read(dir.join(format!("r{}_tables.bin", c["rung"]))).unwrap();
        let mut at = 0;
        let grid = c16(&tb, &mut at, m * nc * sps);
        let tones = c16(&tb, &mut at, m * sps);
        let pattern: Vec<i32> = (0..l).map(|k| i32::from_le_bytes(tb[at + 4 * k..at + 4 * k + 4].try_into().unwrap())).collect();
        let n = c["n"].as_u64().unwrap() as usize;
        let raw = fs::read(dir.join(format!("{key}.bin"))).unwrap();
        let rx: Vec<C> = (0..n).map(|k| C::new(f32::from_le_bytes(raw[8 * k..8 * k + 4].try_into().unwrap()) as f64,
            f32::from_le_bytes(raw[8 * k + 4..8 * k + 8].try_into().unwrap()) as f64)).collect();
        let fine = if r["fine"].as_bool().unwrap() { Some((u("fine_segments"), u("fine_segment_symbols"), u("fine_nfft"))) } else { None };
        let acq = FskAcquirer { grid: &grid, tones: &tones, pattern: &pattern, m, n_cfo: nc, sps, hop: u("hop"),
            cfo_step: r["cfo_step"].as_f64().unwrap(), cfo_range: r["cfo_range"].as_f64().unwrap(),
            fs: r["fs"].as_f64().unwrap(), min_energy_spread: r["min_energy_spread"].as_f64().unwrap(), fine };
        let a = acq.acquire(&rx);
        let (wt, wc, wm) = (c["timing"].as_u64().unwrap() as usize, c["cfo_hz"].as_f64().unwrap(), c["metric"].as_f64().unwrap());
        println!("{key}: timing {} (want {wt}), cfo err {:.2e} Hz, metric rel err {:.2e}", a.timing, (a.cfo_hz - wc).abs(), (a.metric - wm).abs() / wm);
        assert_eq!(a.timing, wt, "{key}: timing");
        assert!((a.cfo_hz - wc).abs() < 1e-6, "{key}: cfo");
        assert!((a.metric - wm).abs() / wm < 1e-12, "{key}: metric");
    }
}
