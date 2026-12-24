//! Per-call equalizer time over the golden vectors (one thread, median of 21): `name microseconds`.
use fractor_modem::{equalize_time_varying_fs, EqInput};
use num_complex::Complex64 as C;
use std::{fs, path::PathBuf, time::Instant};
fn rd(b: &[u8], at: &mut usize, n: usize) -> Vec<C> {
    (0..n).map(|_| { let re = f32::from_le_bytes(b[*at..*at+4].try_into().unwrap()) as f64;
        let im = f32::from_le_bytes(b[*at+4..*at+8].try_into().unwrap()) as f64; *at += 8; C::new(re, im) }).collect()
}
fn main() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../vectors/eq");
    let man: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("manifest.json")).unwrap()).unwrap();
    for (name, m) in man["cases"].as_object().unwrap() {
        let (n, l) = (m["n"].as_u64().unwrap() as usize, m["l"].as_u64().unwrap() as usize);
        let b = fs::read(dir.join(format!("{name}.bin"))).unwrap();
        let mut at = 0;
        let (y0, y1, h0, h1, xb) = (rd(&b,&mut at,n), rd(&b,&mut at,n), rd(&b,&mut at,n*l), rd(&b,&mut at,n*l), rd(&b,&mut at,n));
        let v: Vec<f64> = (0..n).map(|k| f32::from_le_bytes(b[at+4*k..at+4*k+4].try_into().unwrap()) as f64).collect();
        let inp = EqInput { r: [&y0, &y1], h: [&h0, &h1], l, noise_var: m["noise_var"].as_f64().unwrap(),
            half_window: m["half_window"].as_u64().unwrap() as usize, block: m["block"].as_u64().unwrap() as usize,
            xbar: &xb, v: &v, tap_lead: m["tap_lead"].as_u64().unwrap() as usize };
        let mut t = vec![];
        for _ in 0..21 { let s = Instant::now(); std::hint::black_box(equalize_time_varying_fs(&inp)); t.push(s.elapsed().as_secs_f64()*1e6); }
        t.sort_by(|a, b| a.partial_cmp(b).unwrap());
        println!("{name} {:.1}", t[10]);
    }
}
