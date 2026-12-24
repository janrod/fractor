//! Stage 1's correctness gate (`prd_rust_port.md` §6): every shipped coherent code, every case, bit-exact against
//! the Python reference — iteration count, success flag, hard bits and the float64 posterior (SHA-256 of its
//! little-endian bytes). Vectors: `rust/vectors/bp/`, written by `rust/tools/dump_bp_vectors.py`.

use fractor_fec::BpDecoder;
use sha2::{Digest, Sha256};
use std::fs;
use std::path::PathBuf;

fn vectors() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../vectors/bp")
}

fn hex(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect()
}

fn read_u32(path: &PathBuf) -> Vec<u32> {
    fs::read(path).unwrap().chunks_exact(4).map(|c| u32::from_le_bytes([c[0], c[1], c[2], c[3]])).collect()
}

fn read_f32(path: &PathBuf) -> Vec<f32> {
    fs::read(path).unwrap().chunks_exact(4).map(|c| f32::from_le_bytes([c[0], c[1], c[2], c[3]])).collect()
}

#[test]
fn every_shipped_code_decodes_bit_exact() {
    let dir = vectors();
    let manifest: serde_json::Value =
        serde_json::from_str(&fs::read_to_string(dir.join("manifest.json")).unwrap()).unwrap();
    let codes = manifest["codes"].as_object().unwrap();
    assert!(codes.len() >= 5, "expected the five shipped coherent codes");
    let mut checked = 0;
    for (key, meta) in codes {
        let m = meta["m"].as_u64().unwrap() as usize;
        let n = meta["n"].as_u64().unwrap() as usize;
        let raw = read_u32(&dir.join(format!("{key}_edges.u32")));
        let edges: Vec<(usize, usize)> = raw.chunks_exact(2).map(|p| (p[0] as usize, p[1] as usize)).collect();
        assert_eq!(edges.len() as u64, meta["edges"].as_u64().unwrap());
        let dec = BpDecoder::from_edges(
            m, n, &edges, meta["max_iter"].as_u64().unwrap() as usize, meta["alpha"].as_f64().unwrap());
        for (case, want) in meta["cases"].as_object().unwrap() {
            let llr: Vec<f64> = read_f32(&dir.join(format!("{key}_{case}_llr.f32"))).iter().map(|&x| x as f64).collect();
            let o = dec.decode(&llr);
            let post: Vec<u8> = o.llr.iter().flat_map(|x| x.to_le_bytes()).collect();
            let tag = format!("{key} {case}");
            assert_eq!(o.iterations as u64, want["iterations"].as_u64().unwrap(), "{tag}: iterations");
            assert_eq!(o.success, want["success"].as_bool().unwrap(), "{tag}: success");
            assert_eq!(hex(&o.bits), want["bits_sha256"].as_str().unwrap(), "{tag}: hard bits");
            assert_eq!(hex(&post), want["post_sha256"].as_str().unwrap(), "{tag}: posterior bytes");
            checked += 1;
        }
    }
    assert!(checked >= 30);
}
