// W25-C: golden + property tests for the real loom_serve_pack_spans (sources/packing.c)
// and the v1 epoch-ABI (requested, granted, padding) triple.
//
// The v1 mirror (abi_level / abi_row_begin / abi_capacity) is a line-for-line C port of
// sources/abi_v1.loom:
//   @level(count)    = 32 - ctlz(count-1)      (bit_width(count-1), level(1)=0)
//   @row_begin(L)    = L*(L+1)/2
//   @capacity(L, M)  = min(2^L, M)
//   @packet(M,t,s)   = (row_begin(level(t)) + level(s), capacity(level(t), M))
//
// The golden (requested, granted, padding) triples below are the SAME numbers that
// tests/abi_v1_golden.loom asserts against the real JIT-compiled program, so a
// disagreement between this C mirror and the Loom program is a build failure.

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "loom/serve/service/text/packing.h"

// ---------------------------------------------------------------- v1 ABI mirror

static uint32_t abi_level(uint32_t count) {
  uint32_t level = 0;
  uint32_t v = count > 1 ? count - 1 : 0;
  while (v) {
    ++level;
    v >>= 1;
  }
  return level;
}

static uint32_t abi_row_begin(uint32_t level) { return level * (level + 1) / 2; }

static uint32_t abi_capacity(uint32_t level, uint32_t limit) {
  uint64_t power = level >= 32 ? UINT64_MAX : ((uint64_t)1 << level);
  return (uint32_t)(power < (uint64_t)limit ? power : (uint64_t)limit);
}

static uint32_t abi_ordinal(uint32_t tokens, uint32_t spans) {
  return abi_row_begin(abi_level(tokens)) + abi_level(spans);
}

static uint32_t abi_granted(uint32_t tokens, uint32_t limit) {
  return abi_capacity(abi_level(tokens), limit);
}

// ------------------------------------------------------------------ test plumbing

static int failures = 0;

#define CHECK(cond, ...)                       \
  do {                                         \
    if (!(cond)) {                             \
      ++failures;                              \
      printf("FAIL %s:%d: ", __FILE__, __LINE__); \
      printf(__VA_ARGS__);                     \
      printf("\n");                            \
    }                                          \
  } while (0)

typedef struct {
  uint32_t tokens;
  uint32_t spans;
  uint32_t requested;
  uint32_t granted;
  uint32_t padding;
} triple_t;

static void check_arm(const char* name, uint32_t limit, uint32_t requested_tokens,
                      uint32_t requested_spans, uint32_t exp_ordinal, uint32_t exp_granted) {
  uint32_t granted = abi_granted(requested_tokens, limit);
  uint32_t ordinal = abi_ordinal(requested_tokens, requested_spans);
  uint32_t padding = granted >= requested_tokens ? granted - requested_tokens : UINT32_MAX;
  CHECK(ordinal == exp_ordinal, "%s: ordinal %u != %u", name, ordinal, exp_ordinal);
  CHECK(granted == exp_granted, "%s: granted %u != %u", name, granted, exp_granted);
  CHECK(padding != UINT32_MAX, "%s: NEGATIVE PADDING (granted %u < requested %u)", name,
        granted, requested_tokens);
  printf("  %-22s requested=(%u,%u) granted=%u padding=%u ordinal=%u\n", name,
         requested_tokens, requested_spans, granted, padding, ordinal);
}

// ------------------------------------------------------------------ golden packing plans

static void golden_plans(void) {
  printf("golden packing plans (real packing.c):\n");

  // T1: PROMPT (PREFILL) 4 x 1025 ready tokens, minimum 1, cap 4096 -> fill exactly
  // 4096. minimum_count = 1 is what the deployed path actually produces for prompt rows
  // (service.c:402-404 at 54b42d1d: {input.count - input.offset, 1}), so this is THE
  // deployed input: it must reproduce the measured deployed shape (three 1025s + one
  // 1021, t = 4096, no deferral) at EVERY cursor. Pins the retirement of the 2026-12-17
  // "reference-vs-deployed divergence" claim (W27-A §1.5, investigation
  // 67159280-7e11-4b11-b396-d96475da49fd): no separate deployed packer source exists.
  {
    loom_serve_ready_span_t ready[4];
    for (int i = 0; i < 4; ++i) ready[i] = (loom_serve_ready_span_t){1025, 1};
    for (iree_host_size_t cursor = 0; cursor < 4; ++cursor) {
      loom_serve_packed_span_t spans[4];
      loom_serve_packing_plan_t plan =
          loom_serve_pack_spans(4, ready, 4096, 4, 4096, cursor, spans);
      CHECK(plan.span_count == 4, "T1 c%zu span_count %zu", cursor, plan.span_count);
      CHECK(plan.token_count == 4096, "T1 c%zu token_count %zu", cursor, plan.token_count);
      int full = 0, shorted = 0;
      for (int s = 0; s < 4; ++s) {
        if (spans[s].token_count == 1025) ++full;
        if (spans[s].token_count == 1021) ++shorted;
      }
      CHECK(full == 3 && shorted == 1,
            "T1 c%zu shape: %d x 1025 + %d x 1021 (want 3 + 1)", cursor, full, shorted);
      CHECK(!plan.deferred, "T1 c%zu deferred", cursor);
      CHECK(plan.next_row == (cursor + 1) % 4, "T1 c%zu next_row %zu", cursor, plan.next_row);
    }
    printf("  T1 prompt 4x1025 min=1 (deployed input) -> spans (1025,1025,1025,1021) tokens 4096, all cursors\n");
  }
  // T2: drafted-DECODE row shape 4 x 1025, minimum = full row (service.c:405-417:
  // {width, width}) -> 3 rows / 3075, row 4 deferred. This is NOT a prompt-row input:
  // deployed prompt rows carry minimum_count = 1 (T1). The 2026-12-17 "reference admits
  // 3 rows" shape in the retired §2 divergence claim was this input, mislabeled as a
  // prompt row (W27-A §1.5).
  {
    loom_serve_ready_span_t ready[4];
    for (int i = 0; i < 4; ++i) ready[i] = (loom_serve_ready_span_t){1025, 1025};
    loom_serve_packed_span_t spans[4];
    loom_serve_packing_plan_t plan = loom_serve_pack_spans(4, ready, 4096, 4, 4096, 0, spans);
    CHECK(plan.span_count == 3, "T2 span_count %zu", plan.span_count);
    CHECK(plan.token_count == 3075, "T2 token_count %zu", plan.token_count);
    CHECK(plan.deferred, "T2 not deferred");
    CHECK(plan.next_row == 3, "T2 next_row %zu", plan.next_row);
    printf("  T2 decode-shape 4x1025 min=full -> spans (1025,1025,1025) tokens 3075, deferred row 3\n");
  }
  // T3: continuation stub (the 4100 remainder) -> (4,1).
  {
    loom_serve_ready_span_t ready[1] = {{4, 1}};
    loom_serve_packed_span_t spans[1];
    loom_serve_packing_plan_t plan = loom_serve_pack_spans(1, ready, 4096, 4, 4096, 0, spans);
    CHECK(plan.span_count == 1, "T3 span_count %zu", plan.span_count);
    CHECK(plan.token_count == 4, "T3 token_count %zu", plan.token_count);
    CHECK(spans[0].token_count == 4, "T3 s0 %zu", spans[0].token_count);
    printf("  T3 continuation stub       -> (4,1)\n");
  }
  // T4: W24-B arm A4, 4 x 1028, minimum 1 -> fill 4096, last span 1012.
  {
    loom_serve_ready_span_t ready[4];
    for (int i = 0; i < 4; ++i) ready[i] = (loom_serve_ready_span_t){1028, 1};
    loom_serve_packed_span_t spans[4];
    loom_serve_packing_plan_t plan = loom_serve_pack_spans(4, ready, 4096, 4, 4096, 0, spans);
    CHECK(plan.span_count == 4, "T4 span_count %zu", plan.span_count);
    CHECK(plan.token_count == 4096, "T4 token_count %zu", plan.token_count);
    CHECK(spans[3].token_count == 1012, "T4 s3 %zu", spans[3].token_count);
    printf("  T4 A4 4x1028 min=1         -> spans (1028,1028,1028,1012) tokens 4096\n");
  }
  // T5: expansion fills the gap left by a short first span.
  {
    loom_serve_ready_span_t ready[2] = {{100, 1}, {300, 300}};
    loom_serve_packed_span_t spans[2];
    loom_serve_packing_plan_t plan = loom_serve_pack_spans(2, ready, 400, 2, 400, 0, spans);
    CHECK(plan.span_count == 2, "T5 span_count %zu", plan.span_count);
    CHECK(plan.token_count == 400, "T5 token_count %zu", plan.token_count);
    CHECK(spans[0].token_count == 100, "T5 s0 %zu", spans[0].token_count);
    CHECK(spans[1].token_count == 300, "T5 s1 %zu", spans[1].token_count);
    printf("  T5 gap fill (100,300) c=400-> spans (100,300) tokens 400\n");
  }
  // T6: first deferred row keeps priority even when a later small row fills a gap.
  {
    loom_serve_ready_span_t ready[3] = {{100, 1}, {500, 500}, {10, 1}};
    loom_serve_packed_span_t spans[2];
    loom_serve_packing_plan_t plan = loom_serve_pack_spans(3, ready, 500, 2, 500, 0, spans);
    CHECK(plan.span_count == 2, "T6 span_count %zu", plan.span_count);
    CHECK(plan.token_count == 110, "T6 token_count %zu", plan.token_count);
    CHECK(plan.deferred, "T6 not deferred");
    CHECK(plan.next_row == 1, "T6 next_row %zu", plan.next_row);
    printf("  T6 defer-priority          -> spans (100,10) tokens 110, next_row 1\n");
  }
}

// ------------------------------------------------- campaign arms as (requested, granted, padding)

static void campaign_arms(void) {
  printf("campaign arm triples (v1 limit 4096; identical numbers in abi_v1_golden.loom):\n");
  uint32_t limit = 4096;
  check_arm("4100 first", limit, 4096, 4, 80, 4096);   // pad 0
  check_arm("4100 stub", limit, 4, 1, 3, 4);           // pad 0
  check_arm("4112 first (A4)", limit, 4096, 4, 80, 4096);
  check_arm("4112 cont (A4)", limit, 16, 4, 12, 16);   // pad 0
  check_arm("4098 first (N2)", limit, 4096, 4, 80, 4096);
  check_arm("4098 stub (N2)", limit, 2, 1, 1, 2);      // pad 0
  // Counterfactual: a raw 4098 (never produced by the packer, which caps totals at
  // token_capacity) OVERFLOWS the catalog: granted 4096 < requested 4098. This is the
  // detection case for any future packer that writes raw sums, so assert the overflow.
  {
    uint32_t granted = abi_granted(4098, limit);
    CHECK(granted < 4098, "4098 raw: overflow not detected (granted %u)", granted);
    CHECK(abi_ordinal(4098, 2) == 92, "4098 raw: ordinal %u", abi_ordinal(4098, 2));
    printf("  %-22s requested=(4098,2) granted=%u OVERFLOW detected, ordinal=92\n",
           "4098 raw (issue)", granted);
  }
  check_arm("4092 (issue)", limit, 4092, 4, 80, 4096); // pad 4
  check_arm("4094 (issue)", limit, 4094, 4, 80, 4096); // pad 2
  check_arm("4095", limit, 4095, 4, 80, 4096);         // pad 1
  check_arm("3000 prefill", limit, 3000, 4, 80, 4096); // pad 1096
  check_arm("1025 odd", limit, 1025, 4, 68, 2048);     // pad 1023
  check_arm("(3,1)", limit, 3, 1, 3, 4);               // pad 1
  check_arm("(5,2)", limit, 5, 2, 7, 8);               // pad 3
  check_arm("(1,1)", limit, 1, 1, 0, 1);               // pad 0
}

// ------------------------------------------------------------------- property sweep

static uint64_t rng_state = 0x9e3779b97f4a7c15ULL;
static uint32_t rng(void) {
  rng_state ^= rng_state << 13;
  rng_state ^= rng_state >> 7;
  rng_state ^= rng_state << 17;
  return (uint32_t)(rng_state >> 32);
}

static void property_sweep(void) {
  printf("property sweep (deterministic LCG, 800 cases):\n");
  int padded = 0;
  for (uint32_t cap : (uint32_t[]){16, 4096}) {
    for (int iter = 0; iter < 400; ++iter) {
      uint32_t rows = 1 + rng() % 8;
      loom_serve_ready_span_t ready[8];
      for (uint32_t i = 0; i < rows; ++i) {
        uint32_t tokens = 1 + rng() % cap;
        uint32_t minimum = (rng() & 1) ? 1 : (1 + rng() % tokens);
        if (minimum > tokens) minimum = tokens;
        ready[i] = (loom_serve_ready_span_t){tokens, minimum};
      }
      uint32_t span_cap = 1 + rng() % (rows + 1);
      if (span_cap > rows) span_cap = rows;
      uint32_t chunk = 1 + rng() % cap;
      uint32_t cursor = rng() % rows;
      loom_serve_packed_span_t spans[8];
      loom_serve_packing_plan_t plan = loom_serve_pack_spans(rows, ready, cap, span_cap, chunk, cursor, spans);

      CHECK(plan.span_count <= span_cap, "cap %u: span_count %zu > %u", cap, plan.span_count, span_cap);
      CHECK(plan.token_count <= cap, "cap %u: token_count %zu > cap", cap, plan.token_count);
      uint32_t sum = 0;
      for (uint32_t i = 0; i < plan.span_count; ++i) {
        sum += (uint32_t)spans[i].token_count;
        const loom_serve_ready_span_t* r = &ready[spans[i].row_index];
        CHECK(spans[i].token_count >= r->minimum_count,
              "cap %u: span %zu below minimum %zu < %zu", cap, i, spans[i].token_count, r->minimum_count);
        CHECK(spans[i].token_count <= r->token_count, "cap %u: span %zu above ready", cap, i);
      }
      CHECK(sum == plan.token_count, "cap %u: sum %u != token_count %zu", cap, sum, plan.token_count);

      if (plan.span_count) {
        uint32_t granted = abi_granted((uint32_t)plan.token_count, cap);
        CHECK(granted >= plan.token_count,
              "cap %u: CATALOG MISS granted %u < requested %zu (implicit overflow)", cap, granted, plan.token_count);
        if (granted > plan.token_count) ++padded;
      }
    }
  }
  printf("  800 plans, all invariants held; %d plans carried positive implicit padding\n", padded);
}

int main(void) {
  golden_plans();
  campaign_arms();
  property_sweep();
  if (failures) {
    printf("PACKING TEST: %d FAILURES\n", failures);
    return 1;
  }
  printf("PACKING TEST: all checks passed\n");
  return 0;
}
