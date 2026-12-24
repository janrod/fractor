/* fractor_dsp.h -- receive hot-path kernels, pre-gate C scaffold.
 *
 * SUPERSEDED 2026-09-13 (owner gate): the Phase 3 port target is Rust, not C. This header and
 * its .c implementations are kept rather than rewritten because Stage 0 is a kill gate; see
 * rust/README.md and docs/reference/prd_rust_port.md. The golden vectors these are checked
 * against are raw float64 and carry over to Rust unchanged.
 *
 * Phase 3 groundwork (docs/design.md Section 7, Phase 3.2). These are the two kernels
 * the profile in rust/PROFILE.md identifies as the receive hot path on real saved
 * captures: together ~76% of a single-frame decode, and neither touches the FEC.
 *
 * Complex arrays are passed as interleaved doubles: element j occupies
 * v[2*j] (real) and v[2*j+1] (imaginary). That is the same byte layout NumPy's
 * complex128 uses on a little-endian machine, so the golden vectors in rust/vectors/
 * are consumed with no conversion.
 *
 * C99, no dependencies beyond libm.
 */
#ifndef FRACTOR_DSP_H
#define FRACTOR_DSP_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Full-mode convolution of a complex signal with a REAL filter.
 *
 * This is the RRC matched filter, and it is the single hottest kernel in the
 * receiver: ~57-60% of one receive_burst, run three times at full capture length
 * (modem/otalink.py lines 587, 668, 683, 875).
 *
 *   y[n] = sum_k x[n-k] * h[k],  for all k with 0 <= k < nh and 0 <= n-k < nx
 *
 * x:  complex input,  nx elements (2*nx doubles, interleaved)
 * h:  real filter,    nh elements (nh doubles)
 * y:  complex output, nx + nh - 1 elements (2*(nx+nh-1) doubles), caller-allocated
 *
 * Matches numpy.convolve(x, h) to the tolerance stated in rust/vectors/manifest.json.
 * Exact bit-equality with NumPy is NOT expected -- only the summation order differs.
 */
void fractor_fir_cf64(const double *x, size_t nx,
                      const double *h, size_t nh,
                      double *y);

/* Strided PN-preamble correlation trace -- the fine-timing search.
 *
 * Second hottest kernel: ~19% of a decode, run four times per receive_burst (once
 * per CFO wrap candidate plus once in _complete_acquire). Mirrors the inner loop of
 * modem/otalink.py OTALink._fine_timing.
 *
 *   for s in [lo, hi):
 *       out[s - lo] = | sum_{j<plen} conj(tpre[j]) * mf[s + sps*j] |
 *
 * mf:   complex matched-filter output, nmf elements (interleaved)
 * tpre: complex known PN preamble, plen elements (interleaved)
 * sps:  samples per symbol (the stride)
 * out:  real output, hi - lo elements, caller-allocated
 *
 * The caller guarantees (hi-1) + sps*(plen-1) < nmf; the dumped vectors are
 * rebased and clamped so this holds, and the kernel does no bounds checking.
 * Note the CONJUGATE on tpre: it follows numpy.vdot(tpre, window), whose first
 * argument is conjugated. The shipped preamble is real +/-1 so the conjugate is
 * currently a no-op, but the contract keeps it explicit.
 */
void fractor_fine_timing_corr(const double *mf, size_t nmf,
                              const double *tpre, size_t plen,
                              size_t sps, size_t lo, size_t hi,
                              double *out);

#ifdef __cplusplus
}
#endif

#endif /* FRACTOR_DSP_H */
