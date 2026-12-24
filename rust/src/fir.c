/* fir.c -- complex x real full convolution (the RRC matched filter).
 *
 * The single hottest kernel in the receiver: ~57-60% of one receive_burst on the
 * real captures profiled in rust/PROFILE.md.
 *
 * STALE AS OF 2026-09-13, same day: this file used to say the filter runs "three times at
 * full capture length per receive_burst (modem/otalink.py lines 587, 668, 683, 875)". A
 * windowing change to modem/otalink.py now bounds two of those three to the span actually
 * consumed -- bit-exact across 96 single-frame and 12 multi-frame decodes, max_abs_diff = 0.0.
 * So both the count and those line numbers describe code the station no longer runs, and the
 * ~57-60% share must be re-measured before Stage 0 leans on it. See rust/PROFILE.md's banner.
 * Also pre-gate C: the port target is Rust (docs/reference/prd_rust_port.md).
 *
 * Semantics are numpy.convolve(x, h) in 'full' mode, which is the reference the
 * golden vectors in rust/vectors/ were dumped from:
 *
 *     ny   = nx + nh - 1
 *     y[n] = sum_k x[n-k] * h[k]   over k with 0 <= k < nh and 0 <= n-k < nx
 *
 * so the first and last nh-1 outputs are the partial-overlap edges, where fewer
 * than nh taps contribute. Getting those bounds wrong is the classic failure and
 * shows up as an error of order the signal itself, not as rounding.
 *
 * Accumulation order: k ascending, which is exactly the order the tolerance in
 * rust/vectors/manifest.json was measured against (dump_vectors.py naive_fir_full).
 * The result therefore differs from NumPy only by summation order, at the ~1e-16
 * level, not by algorithm.
 *
 * The filter is REAL, so each tap costs 2 flops (one multiply-add per component),
 * not the 6 a complex tap would; h is deliberately never promoted to complex.
 *
 * Not done here, deliberately: the RRC is symmetric (h[k] == h[nh-1-k]) so the
 * multiplies could be folded in half, and an FFT overlap-save form is the larger
 * win at these lengths. Both change the summation order far more than this loop
 * does and would need re-checking against the manifest tolerance rather than
 * assuming it still holds. This is the correctness reference; optimisation is a
 * separate, measured step.
 */
#include "fractor_dsp.h"

void fractor_fir_cf64(const double *x, size_t nx,
                      const double *h, size_t nh,
                      double *y)
{
    size_t ny, n;

    /* numpy.convolve rejects empty input; with nothing to write, ny would also
     * underflow as an unsigned expression, so bail out before computing it. */
    if (nx == 0 || nh == 0) {
        return;
    }

    ny = nx + nh - 1;

    for (n = 0; n < ny; ++n) {
        /* Valid taps: 0 <= k < nh and 0 <= n-k < nx, i.e.
         *   k >= n - nx + 1   (only binding once n >= nx)
         *   k <= n  and  k <= nh - 1
         * Written to avoid any negative intermediate in size_t arithmetic. */
        size_t k0 = (n + 1 > nx) ? (n + 1 - nx) : 0;
        size_t k1 = (n < nh - 1) ? n : nh - 1;
        double acc_re = 0.0;
        double acc_im = 0.0;
        size_t k;

        for (k = k0; k <= k1; ++k) {
            double hk = h[k];
            size_t j = n - k;            /* index into x; k <= n guarantees j >= 0 */
            acc_re += x[2 * j] * hk;
            acc_im += x[2 * j + 1] * hk;
        }

        y[2 * n] = acc_re;
        y[2 * n + 1] = acc_im;
    }
}
