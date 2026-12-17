// W27-A: exhaustive probe of the real loom_serve_pack_spans
//   source: /home/user/projects/inkling/reference/hrx-system/loom/src/loom/serve/service/text/packing.c
//   sha256: 75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b
//           (byte-identical to tools/c2/refbase-20261215/w25c-abi-v1-surface/sources/packing.c)
//
// For every geometry measured by W22-A / W23-A / W25-A / W26-A / W26-B, and for the
// deck geometries in task item 3, this prints the plan the packer produces for EVERY
// possible value of `service->sessions.cursor`, plus two counts:
//
//   ordered_variants   distinct ordered span vectors      (row_index, token_count) list
//   k_canonical        distinct *assignments*  row -> token_count  (order-free)
//
// k_canonical is the number the theory needs: W26-A measured that a session's logit
// row is bit-identical whenever its own span length is the same, and W26-B measured
// that padding/row_scale is inert, so a session's output is a function of the
// row -> token_count assignment only. k_canonical is therefore the number of distinct
// observable outcomes the packer can produce for that geometry, and the observed
// fingerprint-family count in a cell must equal it.
//
// Build (the header needs the C++ compiler, exactly like the W25-C harness):
//   g++ -std=c++11 -O1 -Wall -I<incdir> work/packprobe.c <ref>/packing.c -o work/packprobe

#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "loom/serve/service/text/packing.h"

#define MAX_ROWS 8

typedef struct {
  const char* name;
  iree_host_size_t row_count;
  iree_host_size_t token_capacity;
  iree_host_size_t span_capacity;
  iree_host_size_t chunk_size;
  iree_host_size_t ready[MAX_ROWS][2];  // {token_count, minimum_count} per row
} probe_case_t;

static void run_case(const probe_case_t* c) {
  printf("== %s\n   rows=%zu token_capacity=%zu span_capacity=%zu chunk_size=%zu\n",
         c->name, c->row_count, c->token_capacity, c->span_capacity,
         c->chunk_size);
  char ordered[70][160];
  char assigned[70][160];
  size_t n_ordered = 0, n_assigned = 0;
  for (iree_host_size_t cursor = 0; cursor < c->row_count; ++cursor) {
    loom_serve_packed_span_t spans[MAX_ROWS];
    memset(spans, 0, sizeof(spans));
    loom_serve_packing_plan_t plan = loom_serve_pack_spans(
        c->row_count, (const loom_serve_ready_span_t*)c->ready,
        c->token_capacity, c->span_capacity, c->chunk_size, cursor, spans);

    // Ordered view: exactly what the packer returned, in packed order.
    char vec[160];
    size_t n = (size_t)snprintf(vec, sizeof(vec), "{");
    for (iree_host_size_t i = 0; i < plan.span_count && n + 10 < sizeof(vec); ++i) {
      n += (size_t)snprintf(vec + n, sizeof(vec) - n, "%s%zu:%zu", i ? "," : "",
                            spans[i].row_index, spans[i].token_count);
    }
    n += (size_t)snprintf(vec + n, sizeof(vec) - n, "}");

    // Order-free assignment view: row -> granted tokens (0 = not in this epoch).
    char asn[160];
    size_t m = (size_t)snprintf(asn, sizeof(asn), "r[");
    for (iree_host_size_t r = 0; r < c->row_count && m + 10 < sizeof(asn); ++r) {
      iree_host_size_t granted = 0;
      for (iree_host_size_t i = 0; i < plan.span_count; ++i) {
        if (spans[i].row_index == r) granted = spans[i].token_count;
      }
      m += (size_t)snprintf(asn + m, sizeof(asn) - m, "%s%zu:%zu", r ? "," : "", r,
                            granted);
    }
    m += (size_t)snprintf(asn + m, sizeof(asn) - m, "]");

    bool dup_ordered = false, dup_assigned = false;
    for (size_t i = 0; i < n_ordered && n_ordered < 70; ++i) {
      if (!strcmp(ordered[i], vec)) dup_ordered = true;
    }
    for (size_t i = 0; i < n_assigned && n_assigned < 70; ++i) {
      if (!strcmp(assigned[i], asn)) dup_assigned = true;
    }
    if (!dup_ordered && n_ordered < 70) memcpy(ordered[n_ordered++], vec, sizeof(vec));
    if (!dup_assigned && n_assigned < 70)
      memcpy(assigned[n_assigned++], asn, sizeof(asn));

    printf("   cursor %zu -> t=%zu spans=%zu %-42s next_row=%zu next_span=%zu "
           "deferred=%s%s%s\n",
           cursor, plan.token_count, plan.span_count, vec, plan.next_row,
           plan.next_span, plan.deferred ? "yes" : "no",
           dup_ordered ? " [dup-ordered]" : "", dup_assigned ? " [dup-assignment]" : "");
  }
  printf("   => ordered_variants=%zu  k_canonical=%zu\n\n", n_ordered, n_assigned);
}

int main(void) {
  static const probe_case_t cases[] = {
      // ---------- the cells EXP-2 actually measured -----------------------
      {"EXP2 arm D   4x1025  (sum 4100 > 4096; W26-A, W22-A 1025, W26-B)", 4, 4096,
       4, 4096, {{1025, 1}, {1025, 1}, {1025, 1}, {1025, 1}}},
      {"EXP2 arm D2  4x1028  (sum 4112; W26-A, W25-A A4)", 4, 4096, 4, 4096,
       {{1028, 1}, {1028, 1}, {1028, 1}, {1028, 1}}},
      {"W22-A        4x1026  (sum 4104)", 4, 4096, 4, 4096,
       {{1026, 1}, {1026, 1}, {1026, 1}, {1026, 1}}},
      {"EXP2 arm A   4x1024  (sum == 4096)", 4, 4096, 4, 4096,
       {{1024, 1}, {1024, 1}, {1024, 1}, {1024, 1}}},
      {"W22-A        4x1020  (sum 4080 < 4096)", 4, 4096, 4, 4096,
       {{1020, 1}, {1020, 1}, {1020, 1}, {1020, 1}}},
      {"W26-B        4x2048  (sum 8192; k=4 predicted, never measured)", 4, 4096,
       4, 4096, {{2048, 1}, {2048, 1}, {2048, 1}, {2048, 1}}},
      {"W23-A B2     2x1025 rows4 (sum 2050; W26-B predicted k=4)", 4, 4096, 4,
       4096, {{1025, 1}, {1025, 1}, {0, 0}, {0, 0}}},
      {"W23-A A2     2x2049 rows2 (sum 4098; measured k=2)", 2, 4096, 2, 4096,
       {{2049, 1}, {2049, 1}}},
      {"W23-A A1     2x2048 rows2 (sum == 4096; measured k=1)", 2, 4096, 2, 4096,
       {{2048, 1}, {2048, 1}}},
      {"EXP2 E       1x4097 rows1 (measured k=1; W26-B listed k=4)", 1, 4096, 1,
       4096, {{4097, 1}}},
      {"W26-B        1x2049 rows1 (W26-B listed k=4)", 1, 4096, 1, 4096,
       {{2049, 1}}},
      {"W22-A        1x1024 rows1", 1, 4096, 1, 4096, {{1024, 1}}},
      {"W26-B        2x2048 rows4 (sum 4096)", 4, 4096, 4, 4096,
       {{2048, 1}, {2048, 1}, {0, 0}, {0, 0}}},
      {"W26-B        2x1024 rows4 (sum 2048)", 4, 4096, 4, 4096,
       {{1024, 1}, {1024, 1}, {0, 0}, {0, 0}}},
      {"W26-B        3x1025 rows4 (sum 3075)", 4, 4096, 4, 4096,
       {{1025, 1}, {1025, 1}, {1025, 1}, {0, 0}}},
      {"W26-B        3x2049 rows4 (sum 6147)", 4, 4096, 4, 4096,
       {{2049, 1}, {2049, 1}, {2049, 1}, {0, 0}}},
      {"W26-B        3x1400 rows4 (sum 4200)", 4, 4096, 4, 4096,
       {{1400, 1}, {1400, 1}, {1400, 1}, {0, 0}}},
      // ---------- deck-knob geometries (task item 3) ----------------------
      {"knob prefill_capacity=8192  4x1025", 4, 8192, 4, 8192,
       {{1025, 1}, {1025, 1}, {1025, 1}, {1025, 1}}},
      {"knob prefill_capacity=8192  4x2049 (8196 > 8192)", 4, 8192, 4, 8192,
       {{2049, 1}, {2049, 1}, {2049, 1}, {2049, 1}}},
      {"knob prefill_capacity=8192  4x2048 (== 8192)", 4, 8192, 4, 8192,
       {{2048, 1}, {2048, 1}, {2048, 1}, {2048, 1}}},
      {"knob rows=8 span=8 p=4096   8x512 (sum == 4096)", 8, 4096, 8, 4096,
       {{512, 1}, {512, 1}, {512, 1}, {512, 1},
        {512, 1}, {512, 1}, {512, 1}, {512, 1}}},
      {"knob rows=8 span=8 p=4096   8x600 (sum 4800)", 8, 4096, 8, 4096,
       {{600, 1}, {600, 1}, {600, 1}, {600, 1},
        {600, 1}, {600, 1}, {600, 1}, {600, 1}}},
      {"knob rows=8 span=4 p=4096   8x600 (span-limited)", 8, 4096, 4, 4096,
       {{600, 1}, {600, 1}, {600, 1}, {600, 1},
        {600, 1}, {600, 1}, {600, 1}, {600, 1}}},
      {"knob chunk=1024 (ref default) p=4096 4x1025", 4, 4096, 4, 1024,
       {{1025, 1}, {1025, 1}, {1025, 1}, {1025, 1}}},
      // ---------- follow-on epochs of the measured cells ------------------
      {"arm D epoch 2   rows4 {0,0,4,0} (3 rows finished, row 2 shorted)", 4, 4096,
       4, 4096, {{0, 0}, {0, 0}, {4, 1}, {0, 0}}},
      {"shape (4096,16,1) rows4 {16,1,0,0}", 4, 4096, 4, 4096,
       {{16, 1}, {0, 0}, {0, 0}, {0, 0}}},
      {"shape (4096,16,4) rows4 {13,1,1,1}", 4, 4096, 4, 4096,
       {{13, 1}, {1, 1}, {1, 1}, {1, 1}}},
      {"shape (4096,16,16) rows4 {10,2,2,2}", 4, 4096, 4, 4096,
       {{10, 1}, {2, 1}, {2, 1}, {2, 1}}},
  };
  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
    run_case(&cases[i]);
  }
  return 0;
}
