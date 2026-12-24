# Fractor port -- Phase 3 groundwork scaffold.
#
# SUPERSEDED 2026-09-13 (owner gate): the port target is Rust, not C. This Makefile and the
# .c sources it builds are the pre-gate C scaffold. They are kept, not rewritten, because
# Stage 0 is a KILL GATE -- writing Rust kernels before it reports would be building port
# artefacts ahead of the decision to port at all. If Stage 0 says proceed, this is replaced by
# a Cargo.toml and the kernels are re-done in Rust against the SAME golden vectors, which are
# language-agnostic. See docs/reference/prd_rust_port.md.
#
# Portable C99, no dependencies beyond libm.
#
#   make        build the vector-test binary
#   make test   build and run it against rust/vectors/
#   make clean  remove build products
#
# The golden vectors are generated from the Python reference by
#   ./.venv/bin/python rust/tools/dump_vectors.py     (run from the repo root)

CC      ?= cc
CSTD    ?= -std=c99
CFLAGS  ?= -O2 -Wall -Wextra -Wpedantic $(CSTD) -Iinclude
LDLIBS  ?= -lm

BUILD   := build
SRC     := $(wildcard src/*.c)
OBJ     := $(patsubst src/%.c,$(BUILD)/%.o,$(SRC))
TESTBIN := $(BUILD)/test_vectors
BENCHBIN := $(BUILD)/bench

.PHONY: all test bench clean

all: $(TESTBIN)

$(BUILD):
	mkdir -p $(BUILD)

$(BUILD)/%.o: src/%.c | $(BUILD)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/test_vectors.o: test/test_vectors.c | $(BUILD)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/bench.o: test/bench.c | $(BUILD)
	$(CC) $(CFLAGS) -c $< -o $@

$(TESTBIN): $(OBJ) $(BUILD)/test_vectors.o
	$(CC) $(CFLAGS) $^ -o $@ $(LDLIBS)

$(BENCHBIN): $(OBJ) $(BUILD)/bench.o
	$(CC) $(CFLAGS) $^ -o $@ $(LDLIBS)

test: $(TESTBIN)
	./$(TESTBIN) vectors

# Timing only -- NOT a correctness gate, and NOT a real-time budget.
# See the header of test/bench.c: a laptop ratio bounds nothing about the Pi.
bench: $(BENCHBIN)
	./$(BENCHBIN) vectors

clean:
	rm -rf $(BUILD)
