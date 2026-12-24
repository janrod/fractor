/* fine_timing.c -- strided PN-preamble correlation trace.
 *
 * Second hottest kernel: ~19% of a decode, run four times per receive_burst (once
 * per CFO wrap candidate plus once in _complete_acquire). Mirrors the inner loop
 * of modem/otalink.py OTALink._fine_timing, whose argmax is the chosen symbol
 * timing:
 *
 *     for s in [lo, hi):
 *         out[s - lo] = | sum_{j<plen} conj(tpre[j]) * mf[s + sps*j] |
 *
 * The conjugate is on tpre, following numpy.vdot(tpre, window), which conjugates
 * its FIRST argument. The shipped preamble is real +/-1 BPSK so the conjugate is
 * currently a no-op on the golden vectors -- which means this test cannot catch a
 * dropped conjugate here, and the sign is kept correct by the contract rather than
 * by the measurement. Flagged rather than assumed.
 *
 * Bounds: the caller guarantees (hi-1) + sps*(plen-1) < nmf (the dumper clamps hi
 * so this holds), so no bounds checking is done -- that is the contract in
 * fractor_dsp.h. nmf is therefore unused except as documentation of that promise.
 *
 * Accumulation order is j ascending, matching the reference's summation order.
 *
 * Not done here, deliberately: the access pattern is strided by sps (20), so each
 * correlation touches plen samples spread over sps*plen -- cache-hostile, and
 * transposing the loop to accumulate across s at fixed j would make the inner
 * access unit-stride. Successive s share no terms, so there is no sliding-window
 * recurrence to exploit. Only the magnitude is used downstream, so a peak search
 * could compare squared magnitudes and skip the sqrt; the vectors store the true
 * magnitude, so the sqrt stays here. All of that is optimisation on top of a
 * correct reference, and is left to a measured step.
 */
#include <math.h>

#include "fractor_dsp.h"

void fractor_fine_timing_corr(const double *mf, size_t nmf,
                              const double *tpre, size_t plen,
                              size_t sps, size_t lo, size_t hi,
                              double *out)
{
    size_t s;

    (void)nmf; /* caller-guaranteed in range; see the bounds note above */

    for (s = lo; s < hi; ++s) {
        double acc_re = 0.0;
        double acc_im = 0.0;
        size_t j;

        for (j = 0; j < plen; ++j) {
            /* conj(tpre[j]) * mf[s + sps*j]
             *   = (a - i*b) * (c + i*d)
             *   = (a*c + b*d) + i*(a*d - b*c)                     */
            size_t i = s + sps * j;
            double a = tpre[2 * j];
            double b = tpre[2 * j + 1];
            double c = mf[2 * i];
            double d = mf[2 * i + 1];
            acc_re += a * c + b * d;
            acc_im += a * d - b * c;
        }

        out[s - lo] = sqrt(acc_re * acc_re + acc_im * acc_im);
    }
}
