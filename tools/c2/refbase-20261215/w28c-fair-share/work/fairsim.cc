// W28-C differential simulator.
//
// Three packers are linked into one binary and run over the same geometries:
//   ref_pack_spans   = the deployed packer, work/packing_ref.c, a byte-exact copy of
//                      loom/src/loom/serve/service/text/packing.c at the W25-C pin
//                      (sha256 75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b,
//                      verified against w25c-abi-v1-surface/tests/packing_split_test.cc)
//   prop_pack_spans  = the proposed fix, work/packing_proposed.c (patch/packing.c.patch)
//                      - ascending visit order + equal-share expansion
//   bal_pack_spans   = variant B, work/packing_variant_b.c - the cursor kept, only the
//                      equal-share expansion (the smaller diff)
// Symbols are renamed with -D so all three coexist (see work/build.sh).
//
// For every geometry W22-A/W23-A/W25-A/W26-A/W26-B/W27-A/W27-B recorded, plus the deep
// geometries W19-C's "33 epochs of 4x33390" figure covers (4x4096, 4x8000, 4x33390 and
// the rows=2 / rows=1 counterparts), each packer is measured four ways:
//
//   1. single-epoch probe     every cursor value -> distinct ordered plans (k_ordered)
//                             and distinct row->grant assignments (k_assign: W27-A's k),
//                             plus the plan at cursor 0 (the tuple to compare against
//                             what the deployed service logged).
//   2. epoch-sequence sim     drive the packer the way service.c does (feed the plan
//                             back: remaining[r] -= granted, cursor = plan.next_row)
//                             until the submission drains: epochs, per-epoch (t/spans),
//                             and the token-conservation check (sum of grants == sum of
//                             ready lengths, per row, checked on every epoch).
//   3. permutation scan       every session->row assignment (all 24 for rows=4, 8
//                             sampled for rows=8) -> distinct per-session outcomes.
//                             1 == the plan is order-invariant, which is the property
//                             the fingerprint campaign needs.
//   4. v1 epoch-ABI           from the abi_v1.loom mirror (copied from W25-C): catalog
//                             ordinal / record count / padding for the plan, flagged
//                             when records < t (negative padding) or when the catalog's
//                             span field disagrees with the span count (silent remap).
//
// Output: one human-readable block per geometry, a machine-readable `GEOM|...` line per
// geometry (consumed by bin/mkrecords.py -> records/*.json), and a randomized
// differential sweep (default 600 ready tables, every permutation each) summary.
//
// Usage: work/fairsim [sweep_cases]      (build: work/build.sh; ~1s, g++ only)

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "loom/serve/service/text/packing.h"

extern "C" {
loom_serve_packing_plan_t ref_pack_spans(iree_host_size_t, const loom_serve_ready_span_t*,
                                         iree_host_size_t, iree_host_size_t,
                                         iree_host_size_t, iree_host_size_t,
                                         loom_serve_packed_span_t*);
loom_serve_packing_plan_t prop_pack_spans(iree_host_size_t, const loom_serve_ready_span_t*,
                                          iree_host_size_t, iree_host_size_t,
                                          iree_host_size_t, iree_host_size_t,
                                          loom_serve_packed_span_t*);
loom_serve_packing_plan_t bal_pack_spans(iree_host_size_t, const loom_serve_ready_span_t*,
                                         iree_host_size_t, iree_host_size_t,
                                         iree_host_size_t, iree_host_size_t,
                                         loom_serve_packed_span_t*);
}

namespace {

typedef loom_serve_packing_plan_t (*PackFn)(
    iree_host_size_t, const loom_serve_ready_span_t*, iree_host_size_t, iree_host_size_t,
    iree_host_size_t, iree_host_size_t, loom_serve_packed_span_t*);

const size_t kMaxRows = 8;
const size_t kAbiLimit = 4096;  // the control deck's token_capacity == the v1 limit

// The three packers, in print order.
struct Packer {
  const char* tag;
  PackFn fn;
};
const Packer kPackers[] = {{"ref", ref_pack_spans},
                           {"prop", prop_pack_spans},
                           {"bal", bal_pack_spans}};
const size_t kPackersEnd = sizeof(kPackers) / sizeof(kPackers[0]);

// ------------------------------------------- v1 epoch-ABI mirror (port of abi_v1.loom)

uint32_t abi_level(uint32_t count) {
  uint32_t level = 0, v = count > 1 ? count - 1 : 0;
  while (v) {
    ++level;
    v >>= 1;
  }
  return level;
}
uint32_t abi_row_begin(uint32_t level) { return level * (level + 1) / 2; }
uint32_t abi_capacity(uint32_t level, uint32_t limit) {
  uint64_t power = level >= 32 ? ~0ull : (1ull << level);
  return (uint32_t)(power < (uint64_t)limit ? power : (uint64_t)limit);
}
uint32_t abi_ordinal(uint32_t tokens, uint32_t spans) {
  return abi_row_begin(abi_level(tokens)) + abi_level(spans);
}
uint32_t abi_granted(uint32_t tokens, uint32_t limit) {
  return abi_capacity(abi_level(tokens), limit);
}

// -------------------------------------------------------------- geometry table

struct Geometry {
  const char* name;
  size_t rows;
  size_t cap;
  size_t span_cap;
  size_t chunk;
  std::vector<uint32_t> prompt;  // ready tokens per row (0 = idle row)
};

// Every cell W27-A published in w27a-packing-order/records/k-table.json, plus the deep
// cells the task asks about (4x4096 / 4x8000 / 4x33390 and the rows=2, rows=1 twins),
// the W27-B arm-C deck, a span-limited rows=8 deck and two unequal-prompt decks.
std::vector<Geometry> geometries() {
  std::vector<Geometry> g;
  // --- the measured p4096 rows=4 control deck ---------------------------------
  g.push_back({"rows4 4x1025 cap4096 [W26-A D, W22-A, EXP2 D]", 4, 4096, 4, 4096,
               {1025, 1025, 1025, 1025}});
  g.push_back({"rows4 4x1028 cap4096 [W26-A D2, W25-A A4]", 4, 4096, 4, 4096,
               {1028, 1028, 1028, 1028}});
  g.push_back({"rows4 4x1026 cap4096 [W22-A, the 2-deviant rounds]", 4, 4096, 4, 4096,
               {1026, 1026, 1026, 1026}});
  g.push_back({"rows4 4x1024 cap4096 [W22-A EXP2 A: exact fit]", 4, 4096, 4, 4096,
               {1024, 1024, 1024, 1024}});
  g.push_back({"rows4 4x1020 cap4096 [W22-A: k=1]", 4, 4096, 4, 4096,
               {1020, 1020, 1020, 1020}});
  g.push_back({"rows4 4x2048 cap4096 [W26-B: predicted k=4]", 4, 4096, 4, 4096,
               {2048, 2048, 2048, 2048}});
  g.push_back({"rows4 4x2049 cap4096", 4, 4096, 4, 4096, {2049, 2049, 2049, 2049}});
  // --- the deep cells this task asks about -----------------------------------
  g.push_back({"rows4 4x4096 cap4096 [4x chunk_size exactly]", 4, 4096, 4, 4096,
               {4096, 4096, 4096, 4096}});
  g.push_back({"rows4 4x8000 cap4096", 4, 4096, 4, 4096, {8000, 8000, 8000, 8000}});
  g.push_back({"rows4 4x33390 cap4096 [W19-C, attnvar window]", 4, 4096, 4, 4096,
               {33390, 33390, 33390, 33390}});
  // --- W27-B arm-C deck (prefill_capacity 8192) ------------------------------
  g.push_back({"rows4 4x1025 cap8192 chunk8192 [W27-B C1]", 4, 8192, 4, 8192,
               {1025, 1025, 1025, 1025}});
  g.push_back({"rows4 4x2049 cap8192 chunk8192 [W27-B C2]", 4, 8192, 4, 8192,
               {2049, 2049, 2049, 2049}});
  // --- rows=2 / rows=1 decks --------------------------------------------------
  g.push_back({"rows2 2x1025 cap4096", 2, 4096, 2, 4096, {1025, 1025}});
  g.push_back({"rows2 2x2048 cap4096 [W23-A A1: k=1]", 2, 4096, 2, 4096, {2048, 2048}});
  g.push_back({"rows2 2x2049 cap4096 [W23-A A2: k=2]", 2, 4096, 2, 4096, {2049, 2049}});
  g.push_back({"rows2 2x4096 cap4096", 2, 4096, 2, 4096, {4096, 4096}});
  g.push_back({"rows2 2x8000 cap4096", 2, 4096, 2, 4096, {8000, 8000}});
  g.push_back({"rows2 2x33390 cap4096", 2, 4096, 2, 4096, {33390, 33390}});
  g.push_back({"rows1 1x1025 cap4096 [W22-A EXP-1]", 1, 4096, 1, 4096, {1025}});
  g.push_back({"rows1 1x2049 cap4096 [W26-B: k=1]", 1, 4096, 1, 4096, {2049}});
  g.push_back({"rows1 1x4096 cap4096", 1, 4096, 1, 4096, {4096}});
  g.push_back({"rows1 1x4097 cap4096 [W26-A E]", 1, 4096, 1, 4096, {4097}});
  g.push_back({"rows1 1x8000 cap4096", 1, 4096, 1, 4096, {8000}});
  g.push_back({"rows1 1x33390 cap4096", 1, 4096, 1, 4096, {33390}});
  // --- partial occupancy on a rows=4 deck, and span-limited decks ------------
  g.push_back({"rows4 2 active {1025,1025} [W23-A B2]", 4, 4096, 4, 4096,
               {1025, 1025, 0, 0}});
  g.push_back({"rows4 3 active {1025x3} [W26-B]", 4, 4096, 4, 4096,
               {1025, 1025, 1025, 0}});
  g.push_back({"rows4 3 active {1400x3} [W26-B: k=3]", 4, 4096, 4, 4096,
               {1400, 1400, 1400, 0}});
  g.push_back({"rows4 3 active {2049x3} [W26-B: k=3]", 4, 4096, 4, 4096,
               {2049, 2049, 2049, 0}});
  g.push_back({"rows4 2 active {2048,2048} [W26-B: k=1]", 4, 4096, 4, 4096,
               {2048, 2048, 0, 0}});
  g.push_back({"rows4 2 active {1024,1024} [W26-B: k=1]", 4, 4096, 4, 4096,
               {1024, 1024, 0, 0}});
  g.push_back({"rows4 4x1025 cap4096 chunk1024 [W27-A: k=1, chunk==prompt]", 4, 4096, 4,
               1024, {1025, 1025, 1025, 1025}});
  g.push_back({"rows8 8x600 cap4096 span8 [W27-A: two shorted rows]", 8, 4096, 8, 4096,
               {600, 600, 600, 600, 600, 600, 600, 600}});
  g.push_back({"rows8 8x600 cap4096 span4 [span-limited]", 8, 4096, 4, 4096,
               {600, 600, 600, 600, 600, 600, 600, 600}});
  g.push_back({"rows8 8x512 cap4096 span8 [W27-A: exact fit, k=1]", 8, 4096, 8, 4096,
               {512, 512, 512, 512, 512, 512, 512, 512}});
  g.push_back({"rows8 8x4096 cap4096 span4 [span-limited, deep]", 8, 4096, 4, 4096,
               {4096, 4096, 4096, 4096, 4096, 4096, 4096, 4096}});
  // --- unequal co-resident prompts (where invariance is only meaningful) ------
  g.push_back({"rows4 mixed {1025,1026,1027,1028} cap4096", 4, 4096, 4, 4096,
               {1025, 1026, 1027, 1028}});
  g.push_back({"rows4 mixed {100,2000,300,9000} cap4096", 4, 4096, 4, 4096,
               {100, 2000, 300, 9000}});
  return g;
}

// -------------------------------------------------------------- views / plumbing

std::string ordered_view(const loom_serve_packed_span_t* spans, size_t n) {
  char buf[768];
  int used = snprintf(buf, sizeof(buf), "{");
  for (size_t i = 0; i < n && used > 0 && (size_t)used + 16 < sizeof(buf); ++i) {
    used += snprintf(buf + used, sizeof(buf) - used, "%s%zu:%zu", i ? "," : "",
                     spans[i].row_index, spans[i].token_count);
  }
  if (used > 0) snprintf(buf + used, sizeof(buf) - (size_t)used, "}");
  return std::string(buf);
}

std::string assignment_view(size_t rows, const loom_serve_packed_span_t* spans, size_t n) {
  char buf[768];
  int used = snprintf(buf, sizeof(buf), "[");
  for (size_t r = 0; r < rows && used > 0 && (size_t)used + 16 < sizeof(buf); ++r) {
    size_t granted = 0;
    for (size_t i = 0; i < n; ++i) {
      if (spans[i].row_index == r) granted = spans[i].token_count;
    }
    used += snprintf(buf + used, sizeof(buf) - used, "%s%zu:%zu", r ? "," : "", r, granted);
  }
  if (used > 0) snprintf(buf + used, sizeof(buf) - (size_t)used, "]");
  return std::string(buf);
}

// run-length encoding of a grant sequence: {1024,1024,622} -> "1024x2,622x1"
std::string rle(const std::vector<uint32_t>& v) {
  std::string s;
  char buf[64];
  for (size_t i = 0; i < v.size();) {
    size_t j = i;
    while (j < v.size() && v[j] == v[i]) ++j;
    snprintf(buf, sizeof(buf), "%s%ux%zu", s.empty() ? "" : ",", v[i], j - i);
    s += buf;
    i = j;
    if (s.size() > 160 && i < v.size()) {
      s += ",...";
      break;
    }
  }
  return s;
}

// A prefill row is exactly what service.c:402-404 publishes: {remaining, 1}.
std::vector<loom_serve_ready_span_t> ready_from(const std::vector<uint32_t>& remaining) {
  std::vector<loom_serve_ready_span_t> ready(remaining.size(),
                                             loom_serve_ready_span_t{0, 0});
  for (size_t r = 0; r < remaining.size(); ++r) {
    if (remaining[r]) ready[r] = loom_serve_ready_span_t{remaining[r], 1};
  }
  return ready;
}

// ---------------------------------------------- single-epoch probe (W27-A's k table)

struct Probe {
  size_t k_ordered = 0;
  size_t k_assign = 0;
  std::string sample;  // plan at cursor 0
  std::string abi0;    // v1 packet fields for the cursor-0 plan
  size_t catalog_miss = 0;
  size_t span_field_off = 0;
};

Probe probe_cursors(PackFn fn, const Geometry& g) {
  Probe p;
  std::vector<std::string> ordered, assignments;
  const std::vector<loom_serve_ready_span_t> ready = ready_from(g.prompt);
  std::vector<loom_serve_packed_span_t> spans(std::max<size_t>(1, g.rows),
                                               loom_serve_packed_span_t{0, 0});
  for (size_t cursor = 0; cursor < g.rows; ++cursor) {
    std::fill(spans.begin(), spans.end(), loom_serve_packed_span_t{0, 0});
    const loom_serve_packing_plan_t plan =
        fn(g.rows, ready.data(), g.cap, g.span_cap, g.chunk, cursor, spans.data());
    const std::string ov = ordered_view(&spans[0], plan.span_count);
    const std::string av = assignment_view(g.rows, &spans[0], plan.span_count);
    if (cursor == 0) {
      p.sample = ov;
      char ab[96];
      if (plan.span_count) {
        const uint32_t granted = abi_granted((uint32_t)plan.token_count, (uint32_t)g.cap);
        snprintf(ab, sizeof(ab), "v1[ordinal=%u granted=%u padding=%u]",
                 abi_ordinal((uint32_t)plan.token_count, (uint32_t)plan.span_count),
                 granted, granted - (uint32_t)plan.token_count);
      } else {
        snprintf(ab, sizeof(ab), "v1[empty plan]");
      }
      p.abi0 = ab;
    }
    if (std::find(ordered.begin(), ordered.end(), ov) == ordered.end()) {
      ordered.push_back(ov);
      ++p.k_ordered;
    }
    if (std::find(assignments.begin(), assignments.end(), av) == assignments.end()) {
      assignments.push_back(av);
      ++p.k_assign;
    }
    if (plan.span_count && plan.token_count) {
      const uint32_t granted = abi_granted((uint32_t)plan.token_count, (uint32_t)g.cap);
      if (granted < plan.token_count) ++p.catalog_miss;
      if (abi_capacity(abi_level((uint32_t)plan.span_count), granted) != plan.span_count) {
        ++p.span_field_off;
      }
    }
  }
  return p;
}

// ------------------------------------------------- epoch-sequence simulation

struct Sim {
  size_t epochs = 0;
  uint64_t tokens = 0;
  bool complete = false;
  size_t invariant_break = 0;  // span>ready, span<minimum, t>cap, spans>slots, sum!=t
  size_t catalog_miss = 0;     // v1 records < t (negative padding)
  std::string shapes;          // first epochs as "t/spans t/spans ..."
  std::string per_session;     // "sN:grants|sM:grants|..." (sorted by session id)

  // Canonical outcome key: the epoch shape plus what each session was granted. It
  // answers "what did each session get" without also encoding "which row did it sit
  // in", which is exactly the question order-invariance asks.
  std::string key() const { return shapes + " " + per_session; }
};

// perm[r] = the session sitting in row r (the service keeps one row per session,
// session.c:26-52, so a permutation is exactly a different admission outcome).
Sim simulate(PackFn fn, const Geometry& g, const std::vector<size_t>& perm_in,
             size_t max_epochs = 500) {
  Sim s;
  const size_t rows = g.rows;
  std::vector<size_t> perm = perm_in;
  if (perm.empty()) {
    for (size_t r = 0; r < rows; ++r) perm.push_back(r);  // identity
  }
  std::vector<uint32_t> remaining(rows, 0);
  std::vector<std::vector<uint32_t> > grants(rows);
  for (size_t r = 0; r < rows && r < perm.size(); ++r) {
    remaining[r] = perm[r] < g.prompt.size() ? g.prompt[perm[r]] : 0;
  }
  std::vector<loom_serve_packed_span_t> spans(std::max<size_t>(1, rows),
                                               loom_serve_packed_span_t{0, 0});
  const size_t slots = std::min(rows, g.span_cap);
  size_t cursor = 0;
  for (size_t epoch = 0; epoch < max_epochs; ++epoch) {
    bool any = false;
    for (size_t r = 0; r < rows; ++r) {
      if (remaining[r]) any = true;
    }
    if (!any) {
      s.complete = true;
      break;
    }
    const std::vector<loom_serve_ready_span_t> ready = ready_from(remaining);
    std::fill(spans.begin(), spans.end(), loom_serve_packed_span_t{0, 0});
    const loom_serve_packing_plan_t plan =
        fn(rows, ready.data(), g.cap, g.span_cap, g.chunk, cursor, spans.data());
    if (plan.span_count > slots) ++s.invariant_break;
    if (plan.token_count > g.cap) ++s.invariant_break;
    size_t sum = 0;
    for (size_t i = 0; i < plan.span_count && i < spans.size(); ++i) {
      const size_t row = spans[i].row_index;
      if (row >= rows) {
        ++s.invariant_break;
        continue;
      }
      if (spans[i].token_count < ready[row].minimum_count) ++s.invariant_break;
      const size_t grant = std::min<size_t>(spans[i].token_count, remaining[row]);
      if (spans[i].token_count > ready[row].token_count) ++s.invariant_break;
      remaining[row] -= (uint32_t)grant;
      grants[row].push_back((uint32_t)grant);
      sum += grant;
    }
    if (plan.span_count && sum != plan.token_count) ++s.invariant_break;
    if (plan.span_count && abi_granted((uint32_t)plan.token_count, (uint32_t)g.cap) <
                               plan.token_count) {
      ++s.catalog_miss;
    }
    if (s.shapes.size() < 60) {
      char buf[32];
      snprintf(buf, sizeof(buf), "%s%zu/%zu", s.shapes.empty() ? "" : " ",
               (size_t)plan.token_count, plan.span_count);
      s.shapes += buf;
    }
    s.epochs++;
    s.tokens += plan.token_count;
    cursor = plan.next_row;
    if (!plan.span_count) break;  // nothing packable while rows remain
  }
  // Token conservation and the per-session factorisation, per resident session: what
  // every resident was granted in total must be what it was ready for (nothing lost,
  // nothing duplicated).
  std::vector<std::string> entries;
  for (size_t r = 0; r < rows && r < perm.size(); ++r) {
    if (perm[r] >= g.prompt.size()) continue;
    uint64_t total = 0;
    for (size_t i = 0; i < grants[r].size(); ++i) total += grants[r][i];
    if (g.prompt[perm[r]] == 0 && grants[r].empty()) continue;
    char buf[320];
    snprintf(buf, sizeof(buf), "s%zu:%s=%llu/%u", perm[r], rle(grants[r]).c_str(),
             (unsigned long long)total, g.prompt[perm[r]]);
    entries.push_back(std::string(buf));
  }
  std::sort(entries.begin(), entries.end());
  for (size_t i = 0; i < entries.size(); ++i) {
    if (i) s.per_session += "|";
    s.per_session += entries[i];
  }
  return s;
}

std::vector<std::vector<size_t> > permutations(size_t n, size_t limit) {
  std::vector<size_t> v(n);
  for (size_t i = 0; i < n; ++i) v[i] = i;
  std::vector<std::vector<size_t> > out;
  if (n == 0) return out;
  do {
    out.push_back(v);
    if (out.size() >= limit) break;
  } while (std::next_permutation(v.begin(), v.end()));
  return out;
}

// ------------------------------------------------- per-packer measurement

struct Measure {
  Probe probe;
  Sim identity;
  size_t perms = 0;
  size_t variants = 0;  // distinct per-session outcomes over all permutations
};

Measure measure(const Packer& pk, const Geometry& g) {
  Measure m;
  m.probe = probe_cursors(pk.fn, g);
  m.identity = simulate(pk.fn, g, std::vector<size_t>());
  const size_t limit = g.rows <= 4 ? 24 : 8;
  const std::vector<std::vector<size_t> > perms = permutations(g.rows, limit);
  m.perms = perms.size();
  std::vector<std::string> keys;
  for (size_t i = 0; i < perms.size(); ++i) {
    const Sim s = simulate(pk.fn, g, perms[i]);
    if (std::find(keys.begin(), keys.end(), s.key()) == keys.end()) keys.push_back(s.key());
  }
  m.variants = keys.size();
  return m;
}

// ------------------------------------------------- randomized differential sweep

uint64_t g_rng = 0x9e3779b97f4a7c15ull;  // the same LCG W25-C's property sweep uses
uint32_t rng() {
  g_rng ^= g_rng << 13;
  g_rng ^= g_rng >> 7;
  g_rng ^= g_rng << 17;
  return (uint32_t)(g_rng >> 32);
}

struct Sweep {
  size_t tables = 0;
  size_t break_count[3] = {0, 0, 0};
  size_t miss[3] = {0, 0, 0};
  size_t variant_tables[3] = {0, 0, 0};  // tables where >1 assignment -> >1 outcome
};

void random_sweep(size_t cases, Sweep& out) {
  const size_t caps[2] = {16, 4096};
  for (size_t iter = 0; iter < cases; ++iter) {
    Geometry g;
    g.name = "random";
    g.rows = 1 + (size_t)(rng() % kMaxRows);
    g.cap = caps[iter % 2];
    g.span_cap = g.rows;  // deck default (service.c:937 span_capacity = row_count)
    g.chunk = g.cap;      // deployed value (model_registration.c:759 chunk = prefill)
    for (size_t r = 0; r < g.rows; ++r) g.prompt.push_back(1 + rng() % (uint32_t)g.cap);
    const size_t limit = g.rows <= 4 ? 24 : 6;
    const std::vector<std::vector<size_t> > perms = permutations(g.rows, limit);
    for (size_t p = 0; p < kPackersEnd; ++p) {
      std::vector<std::string> keys;
      for (size_t i = 0; i < perms.size(); ++i) {
        const Sim s = simulate(kPackers[p].fn, g, perms[i], 60);
        out.break_count[p] += s.invariant_break;
        out.miss[p] += s.catalog_miss;
        if (keys.size() < 4 && std::find(keys.begin(), keys.end(), s.key()) == keys.end()) {
          keys.push_back(s.key());
        }
      }
      if (keys.size() > 1) ++out.variant_tables[p];
    }
    ++out.tables;
  }
}

// ---------------------------------------------------------------------- printing

// W27-A's published rule: k = 1 when every active row fits inside token_capacity at
// once, otherwise k = the number of ACTIVE rows (not `rows` - an idle row is never the
// shorted one - and not min(rows, span_capacity) either). The harness prints it next to
// the measured k so a reader can see where the rule and the measurement part company;
// every cell where they differ is listed under `rule_exceptions` in the record.
size_t k_active(const Geometry& g) {
  size_t active = 0;
  for (size_t i = 0; i < g.prompt.size(); ++i) {
    if (g.prompt[i]) ++active;
  }
  return active;
}

size_t k_sum(const Geometry& g) {
  size_t sum = 0;
  for (size_t i = 0; i < g.prompt.size(); ++i) sum += g.prompt[i];
  return sum;
}

size_t k_rule_w27a(const Geometry& g) {
  return (k_sum(g) <= g.cap) ? 1u : k_active(g);
}

void print_geometry(const Geometry& g) {
  printf("=== %s\n", g.name);
  printf("    rows=%zu active=%zu token_capacity=%zu span_capacity=%zu chunk_size=%zu "
         "sum_ready=%zu\n",
         g.rows, k_active(g), g.cap, g.span_cap, g.chunk, k_sum(g));
  printf("    k_rule_w27a=%zu (1 if sum<=token_capacity else active rows)\n",
         k_rule_w27a(g));
  for (size_t p = 0; p < kPackersEnd; ++p) {
    const Measure m = measure(kPackers[p], g);
    printf("  %-4s k_ordered=%zu k_assign=%zu perms=%zu variants=%zu "
           "epochs=%zu tokens=%llu complete=%s breaks=%zu miss=%zu\n      %s\n      %s\n",
           kPackers[p].tag, m.probe.k_ordered, m.probe.k_assign, m.perms, m.variants,
           m.identity.epochs, (unsigned long long)m.identity.tokens,
           m.identity.complete ? "yes" : "NO", m.identity.invariant_break,
           m.identity.catalog_miss, m.identity.shapes.c_str(),
           m.identity.per_session.c_str());
    printf("      plan@cursor0=%s %s\n", m.probe.sample.c_str(), m.probe.abi0.c_str());
  }
  printf("\n");
}

std::string geom_line(const Geometry& g) {
  size_t sum = 0;
  for (size_t i = 0; i < g.prompt.size(); ++i) sum += g.prompt[i];
  const size_t active = k_active(g), rule_w27a = k_rule_w27a(g);
  char buf[900];
  int used = snprintf(buf, sizeof(buf),
                      "GEOM|%s|rows=%zu|active=%zu|cap=%zu|span=%zu|chunk=%zu|sum=%zu"
                      "|rule_w27a=%zu",
                      g.name, g.rows, active, g.cap, g.span_cap, g.chunk, sum, rule_w27a);
  if (used <= 0 || (size_t)used >= sizeof(buf) - 1) return std::string();
  for (size_t p = 0; p < kPackersEnd; ++p) {
    const Measure m = measure(kPackers[p], g);
    const int n = snprintf(buf + used, sizeof(buf) - used,
                           "|%s_k=%zu|%s_perms=%zu|%s_variants=%zu|%s_epochs=%zu|"
                           "%s_tokens=%llu|%s_complete=%d|%s_break=%zu|%s_miss=%zu",
                           kPackers[p].tag, m.probe.k_assign, kPackers[p].tag, m.perms,
                           kPackers[p].tag, m.variants, kPackers[p].tag, m.identity.epochs,
                           kPackers[p].tag, (unsigned long long)m.identity.tokens,
                           kPackers[p].tag, (int)m.identity.complete, kPackers[p].tag,
                           m.identity.invariant_break, kPackers[p].tag,
                           m.identity.catalog_miss);
    if (n <= 0 || (size_t)(used + n) >= sizeof(buf) - 1) return std::string();
    used += n;
  }
  return std::string(buf);
}

}  // namespace

int main(int argc, char** argv) {
  printf("W28-C fairsim - deployed packing.c (75f0f1dd) vs the proposed fair-share "
         "packing.c vs variant B (expansion only)\n\n");
  const std::vector<Geometry> gs = geometries();
  std::vector<std::string> lines;
  for (size_t i = 0; i < gs.size(); ++i) {
    print_geometry(gs[i]);
    const std::string line = geom_line(gs[i]);
    if (!line.empty()) lines.push_back(line);
  }
  printf("=== MACHINE READABLE (one line per geometry)\n");
  for (size_t i = 0; i < lines.size(); ++i) printf("%s\n", lines[i].c_str());

  const size_t cases = argc > 1 ? (size_t)atoi(argv[1]) : 600;
  Sweep sw;
  random_sweep(cases, sw);
  printf("\n=== RANDOMIZED DIFFERENTIAL SWEEP (%zu random ready tables, cap 16 and 4096 "
         "alternating, all permutations for rows<=4 / 6 sampled above)\n", cases);
  for (size_t p = 0; p < kPackersEnd; ++p) {
    printf("  %-4s invariant_breaks=%zu catalog_misses=%zu tables_with_>1_outcome=%zu\n",
           kPackers[p].tag, sw.break_count[p], sw.miss[p], sw.variant_tables[p]);
  }
  char line[256];
  snprintf(line, sizeof(line),
           "SWEEP|tables=%zu|ref_break=%zu|prop_break=%zu|bal_break=%zu|ref_miss=%zu|"
           "prop_miss=%zu|bal_miss=%zu|ref_variant_tables=%zu|prop_variant_tables=%zu|"
           "bal_variant_tables=%zu",
           sw.tables, sw.break_count[0], sw.break_count[1], sw.break_count[2], sw.miss[0],
           sw.miss[1], sw.miss[2], sw.variant_tables[0], sw.variant_tables[1],
           sw.variant_tables[2]);
  printf("%s\n", line);
  return 0;
}
