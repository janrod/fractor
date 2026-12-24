/* bench.c -- time fractor_fir_cf64 on the golden vectors.
 *
 * This exists only to put a number next to the Python/NumPy cost recorded in
 * rust/PROFILE.md. Read the caveats before quoting anything it prints:
 *
 *   - Per CLAUDE.md's timing discipline, this is a RATIO ON ONE LAPTOP, not a
 *     real-time budget. The deployment target is a Raspberry Pi 4 and NOTHING
 *     measured here bounds what happens there: different core, different cache,
 *     different memory bandwidth, different compiler and vector unit. A laptop
 *     speedup does not transfer.
 *   - It times ONE kernel in isolation, not a receive_burst. The kernel is
 *     56.8-59.6% of a decode (PROFILE.md), so Amdahl caps what porting it alone
 *     can do regardless of how fast the C is.
 *   - The golden FIR vector is a 16384-sample window; the real call site runs at
 *     full capture length (~369k). Cost is linear in nx at fixed nh, but cache
 *     behaviour is not, so scaling this by 22.5x is an estimate, not a result.
 *
 * Timing is CPU time via clock() (C99, no POSIX extensions), reported as the
 * median and min over repeats so a scheduling hiccup on a shared machine does not
 * masquerade as the kernel's cost.
 *
 * Measured 2026-09-13 (Apple M-series arm64, default -O2): this kernel takes
 * 0.00915 s on the 16384-sample golden vector against 0.00273 s for the NumPy
 * np.convolve it replaces -- i.e. the straightforward C loop is 3.3x SLOWER than
 * NumPy, which dispatches to a vectorised correlate builtin. Two candidate
 * explanations were tested and BOTH FAILED: reversing the taps to walk x forwards
 * (1.00x) and de-interleaving to planar re/im arrays (0.98-1.04x). The cause is
 * that the accumulator here is a floating-point reduction, which a compiler may
 * not reassociate without being told it can, so neither loop shape vectorises.
 * Compiling the identical source with -ffast-math gives 0.00165 s (5.6x this
 * build, 1.66x faster than NumPy) and still lands at 4.5e-16 against the golden
 * vectors. That flag is deliberately NOT adopted: it relaxes FP semantics
 * globally, and the right fix is an explicitly reassociated / SIMD kernel checked
 * against the manifest tolerance, which is a measured optimisation step and not
 * this correctness reference's job. Recorded so the 3.3x is not mistaken for a
 * ceiling on the Phase 3 port. This file is the pre-gate C scaffold, kept rather
 * than rewritten (see rust/README.md): the 2026-09-13 owner gate chose Rust as
 * the language but did not authorise porting, and no Rust has been written.
 *
 * Build and run:  make bench
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "fractor_dsp.h"

static const char *g_vecdir = "vectors";

#define REPS 9

static double *read_f64(const char *name, size_t n)
{
    char path[1024];
    snprintf(path, sizeof path, "%s/%s", g_vecdir, name);
    FILE *f = fopen(path, "rb");
    if (!f) {
        fprintf(stderr, "  ERROR: cannot open %s\n", path);
        return NULL;
    }
    double *buf = malloc(n * sizeof(double));
    if (!buf) {
        fclose(f);
        return NULL;
    }
    if (fread(buf, sizeof(double), n, f) != n) {
        fprintf(stderr, "  ERROR: %s is short\n", path);
        fclose(f);
        free(buf);
        return NULL;
    }
    fclose(f);
    return buf;
}

static int cmp_double(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

static void bench_fir(char **f, int nf)
{
    if (nf < 8) return;

    const char *name = f[1];
    size_t nx = strtoull(f[2], NULL, 10);
    size_t nh = strtoull(f[3], NULL, 10);
    size_t ny = strtoull(f[4], NULL, 10);

    double *x = read_f64(f[5], 2 * nx);
    double *h = read_f64(f[6], nh);
    double *y = malloc(2 * ny * sizeof(double));
    if (!x || !h || !y) { free(x); free(h); free(y); return; }

    /* Repeat the kernel inside each timed trial so one trial is long enough to
     * resolve against clock()'s granularity. */
    int inner = 20;
    double t[REPS];
    double sink = 0.0;

    for (int r = 0; r < REPS; ++r) {
        clock_t c0 = clock();
        for (int i = 0; i < inner; ++i) {
            fractor_fir_cf64(x, nx, h, nh, y);
            sink += y[2 * (ny / 2)]; /* keep the call from being optimised away */
        }
        clock_t c1 = clock();
        t[r] = ((double)(c1 - c0) / (double)CLOCKS_PER_SEC) / (double)inner;
    }

    double tmin = t[0];
    for (int r = 1; r < REPS; ++r) if (t[r] < tmin) tmin = t[r];
    qsort(t, REPS, sizeof t[0], cmp_double);
    double tmed = t[REPS / 2];

    /* Complex x real: 2 multiplies + 2 adds per tap. Edge taps make the true
     * count nx*nh exactly (each input sample meets each tap once). */
    double macs = (double)nx * (double)nh;
    double mflops = (4.0 * macs) / tmed / 1e6;

    printf("  %-24s nx=%-7zu nh=%-5zu  median %.6f s  min %.6f s  spread %.1f%%"
           "   %.0f Mflop/s\n",
           name, nx, nh, tmed, tmin, 100.0 * (t[REPS - 1] - tmin) / tmed, mflops);

    if (sink == 12345.6789) printf("");  /* never true; defeats dead-code removal */

    free(x); free(h); free(y);
}

int main(int argc, char **argv)
{
    if (argc > 1) g_vecdir = argv[1];

    char path[1024];
    snprintf(path, sizeof path, "%s/index.tsv", g_vecdir);
    FILE *idx = fopen(path, "r");
    if (!idx) {
        fprintf(stderr, "FATAL: cannot open %s\n", path);
        return 2;
    }

    printf("fractor_fir_cf64 timing -- CPU time, %d trials x 20 calls each\n", REPS);
    printf("vectors: %s\n\n", g_vecdir);

    char line[4096];
    while (fgets(line, sizeof line, idx)) {
        if (line[0] == '#' || line[0] == '\n') continue;
        line[strcspn(line, "\r\n")] = '\0';
        if (line[0] == '\0') continue;

        char *fields[16];
        int nf = 0;
        char *save = NULL;
        for (char *tok = strtok_r(line, "\t", &save);
             tok && nf < 16;
             tok = strtok_r(NULL, "\t", &save)) {
            fields[nf++] = tok;
        }
        if (nf && strcmp(fields[0], "fir_cf64") == 0) bench_fir(fields, nf);
    }
    fclose(idx);

    printf("\nA laptop ratio bounds NOTHING about the Raspberry Pi target, and this\n"
           "kernel is ~57-60%% of a decode, so Amdahl caps the end-to-end win.\n"
           "See the header of rust/test/bench.c and CLAUDE.md's timing discipline.\n");
    return 0;
}
