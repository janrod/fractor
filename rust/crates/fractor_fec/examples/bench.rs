//! Per-case decode time over the golden vectors (one thread, median of repeats), for the Stage 1 speed ratio.
//! Prints `key case microseconds`; compare with `rust/tools/bench_bp_python.py` on the same machine.
use fractor_fec::BpDecoder;
use std::{fs, path::PathBuf, time::Instant};

fn main() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../vectors/bp");
    let manifest: serde_json::Value =
        serde_json::from_str(&fs::read_to_string(dir.join("manifest.json")).unwrap()).unwrap();
    for (key, meta) in manifest["codes"].as_object().unwrap() {
        let raw: Vec<u32> = fs::read(dir.join(format!("{key}_edges.u32"))).unwrap()
            .chunks_exact(4).map(|c| u32::from_le_bytes([c[0], c[1], c[2], c[3]])).collect();
        let edges: Vec<(usize, usize)> = raw.chunks_exact(2).map(|p| (p[0] as usize, p[1] as usize)).collect();
        let dec = BpDecoder::from_edges(meta["m"].as_u64().unwrap() as usize, meta["n"].as_u64().unwrap() as usize,
            &edges, meta["max_iter"].as_u64().unwrap() as usize, meta["alpha"].as_f64().unwrap());
        for (case, _) in meta["cases"].as_object().unwrap() {
            let llr: Vec<f64> = fs::read(dir.join(format!("{key}_{case}_llr.f32"))).unwrap()
                .chunks_exact(4).map(|c| f32::from_le_bytes([c[0], c[1], c[2], c[3]]) as f64).collect();
            let mut t = vec![];
            for _ in 0..21 {
                let s = Instant::now();
                let o = dec.decode(&llr);
                std::hint::black_box(&o);
                t.push(s.elapsed().as_secs_f64() * 1e6);
            }
            t.sort_by(|a, b| a.partial_cmp(b).unwrap());
            println!("{key} {case} {:.1}", t[10]);
        }
    }
}
