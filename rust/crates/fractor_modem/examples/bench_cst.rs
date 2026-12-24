//! Demap + soft-symbol time on the recorded 64-QAM and 16-QAM cases (median of 51): `case microseconds`.
use fractor_modem::cst::Constellation;
use num_complex::Complex64 as C;
use std::{fs, path::PathBuf, time::Instant};
fn main() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../vectors/cst");
    let man: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("manifest.json")).unwrap()).unwrap();
    for name in ["qam64", "qam16"] {
        let a = &man["alphabets"][name];
        let (m, b) = (a["m"].as_u64().unwrap() as usize, a["b"].as_u64().unwrap() as usize);
        let raw = fs::read(dir.join(format!("{name}_alphabet.bin"))).unwrap();
        let f = |i: usize| f64::from_le_bytes(raw[8 * i..8 * i + 8].try_into().unwrap());
        let points: Vec<C> = (0..m).map(|i| C::new(f(2 * i), f(2 * i + 1))).collect();
        let cst = Constellation { points, labels: raw[16 * m..16 * m + m * b].to_vec(), m, b };
        let key = format!("{name}_demap_prior");
        let n = man["demap"][&key]["n"].as_u64().unwrap() as usize;
        let d = fs::read(dir.join(format!("{key}.bin"))).unwrap();
        let g = |i: usize| f64::from_le_bytes(d[8 * i..8 * i + 8].try_into().unwrap());
        let z: Vec<C> = (0..n).map(|i| C::new(g(2 * i), g(2 * i + 1))).collect();
        let n0: Vec<f64> = (0..n).map(|i| g(2 * n + i)).collect();
        let at = 8 * 3 * n;
        let la: Vec<f64> = (0..n * b).map(|i| f32::from_le_bytes(d[at + 4 * i..at + 4 * i + 4].try_into().unwrap()) as f64).collect();
        let mut t = vec![];
        for _ in 0..51 { let s = Instant::now(); std::hint::black_box(cst.demap(&z, &n0, Some(&la))); std::hint::black_box(cst.soft_symbol(&la)); t.push(s.elapsed().as_secs_f64() * 1e6); }
        t.sort_by(|x, y| x.partial_cmp(y).unwrap());
        println!("{name} {n} {:.1}", t[25]);
    }
}
