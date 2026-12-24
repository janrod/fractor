/* test_vectors.c -- run the C kernels against the Python golden vectors.
 *
 * Reads rust/vectors/index.tsv (a flat, mechanically derived view of manifest.json --
 * see rust/tools/dump_vectors.py) and, for each case, loads the raw float64 inputs,
 * runs the corresponding kernel, and compares against the recorded expected output.
 *
 * Prints per-case max absolute and max relative error and PASS/FAIL, then a summary.
 * Exit status is 0 only if every case passes.
 *
 * C99, libm only.
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "fractor_dsp.h"

static const char *g_vecdir = "vectors";
static double g_tol = 1e-9;

static int g_pass = 0, g_fail = 0;

/* ------------------------------------------------------------------ */
static int little_endian(void)
{
    uint16_t v = 1;
    return *(unsigned char *)&v == 1;
}

/* Read exactly n doubles from <vecdir>/<name>. Returns malloc'd buffer or NULL. */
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
        fprintf(stderr, "  ERROR: out of memory for %s\n", path);
        return NULL;
    }
    size_t got = fread(buf, sizeof(double), n, f);
    fclose(f);
    if (got != n) {
        fprintf(stderr, "  ERROR: %s holds %zu doubles, expected %zu\n", path, got, n);
        free(buf);
        return NULL;
    }
    return buf;
}

/* Compare, treating the arrays as `n` real doubles (complex callers pass 2*count). */
static void report(const char *label, const double *got, const double *want,
                   size_t n, size_t stride_is_complex)
{
    double maxabs = 0.0, maxrel = 0.0, peak = 0.0;
    if (stride_is_complex) {
        /* Compare complex magnitudes of the difference, element by element. */
        for (size_t i = 0; i < n; ++i) {
            double dr = got[2 * i] - want[2 * i];
            double di = got[2 * i + 1] - want[2 * i + 1];
            double d = sqrt(dr * dr + di * di);
            double w = sqrt(want[2 * i] * want[2 * i] +
                            want[2 * i + 1] * want[2 * i + 1]);
            if (d > maxabs) maxabs = d;
            if (w > peak) peak = w;
            if (w > 0.0 && d / w > maxrel) maxrel = d / w;
        }
    } else {
        for (size_t i = 0; i < n; ++i) {
            double d = fabs(got[i] - want[i]);
            double w = fabs(want[i]);
            if (d > maxabs) maxabs = d;
            if (w > peak) peak = w;
            if (w > 0.0 && d / w > maxrel) maxrel = d / w;
        }
    }
    int ok = (maxabs <= g_tol);
    printf("  %-28s  max|err| = %-12.4e  max rel = %-12.4e  peak|y| = %-10.4e  %s\n",
           label, maxabs, maxrel, peak, ok ? "PASS" : "FAIL");
    if (ok) g_pass++; else g_fail++;
}

/* ------------------------------------------------------------------ */
static void run_fir(char **f, int nf)
{
    /* fir_cf64 name nx nh ny x h y */
    if (nf < 8) { fprintf(stderr, "  ERROR: malformed fir row\n"); g_fail++; return; }
    const char *name = f[1];
    size_t nx = strtoull(f[2], NULL, 10);
    size_t nh = strtoull(f[3], NULL, 10);
    size_t ny = strtoull(f[4], NULL, 10);

    double *x = read_f64(f[5], 2 * nx);
    double *h = read_f64(f[6], nh);
    double *want = read_f64(f[7], 2 * ny);
    double *y = malloc(2 * ny * sizeof(double));
    if (!x || !h || !want || !y) { g_fail++; goto done; }

    fractor_fir_cf64(x, nx, h, nh, y);
    report(name, y, want, ny, 1);

done:
    free(x); free(h); free(want); free(y);
}

static void run_ftc(char **f, int nf)
{
    /* fine_timing_corr name nmf plen sps lo hi n_out mf tpre y */
    if (nf < 11) { fprintf(stderr, "  ERROR: malformed ftc row\n"); g_fail++; return; }
    const char *name = f[1];
    size_t nmf  = strtoull(f[2], NULL, 10);
    size_t plen = strtoull(f[3], NULL, 10);
    size_t sps  = strtoull(f[4], NULL, 10);
    size_t lo   = strtoull(f[5], NULL, 10);
    size_t hi   = strtoull(f[6], NULL, 10);
    size_t nout = strtoull(f[7], NULL, 10);

    double *mf   = read_f64(f[8], 2 * nmf);
    double *tpre = read_f64(f[9], 2 * plen);
    double *want = read_f64(f[10], nout);
    double *out  = malloc(nout * sizeof(double));
    if (!mf || !tpre || !want || !out) { g_fail++; goto done; }

    fractor_fine_timing_corr(mf, nmf, tpre, plen, sps, lo, hi, out);
    report(name, out, want, nout, 0);

done:
    free(mf); free(tpre); free(want); free(out);
}

/* ------------------------------------------------------------------ */
int main(int argc, char **argv)
{
    if (argc > 1) g_vecdir = argv[1];

    if (!little_endian()) {
        fprintf(stderr, "FATAL: vectors are little-endian float64; this host is not.\n");
        return 2;
    }
    if (sizeof(double) != 8) {
        fprintf(stderr, "FATAL: this host's double is not 8 bytes.\n");
        return 2;
    }

    char path[1024];
    snprintf(path, sizeof path, "%s/index.tsv", g_vecdir);
    FILE *idx = fopen(path, "r");
    if (!idx) {
        fprintf(stderr, "FATAL: cannot open %s\n", path);
        fprintf(stderr, "       generate it first:\n");
        fprintf(stderr, "       ./.venv/bin/python rust/tools/dump_vectors.py\n");
        return 2;
    }

    printf("Fractor C kernel vector tests\n");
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
        if (nf == 0) continue;

        if (strcmp(fields[0], "tolerance") == 0 && nf >= 2) {
            g_tol = strtod(fields[1], NULL);
            printf("tolerance (absolute): %.4e\n\n", g_tol);
        } else if (strcmp(fields[0], "fir_cf64") == 0) {
            run_fir(fields, nf);
        } else if (strcmp(fields[0], "fine_timing_corr") == 0) {
            run_ftc(fields, nf);
        }
    }
    fclose(idx);

    printf("\n%d passed, %d failed\n", g_pass, g_fail);
    if (g_fail) {
        printf("\nFAIL: the kernels in rust/src/ are stubs that return zeros.\n"
               "      This is the expected state of the scaffold -- the harness is\n"
               "      proven to run end to end and to detect a wrong answer.\n");
        return 1;
    }
    return 0;
}
