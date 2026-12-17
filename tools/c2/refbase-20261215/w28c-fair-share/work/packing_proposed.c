// Copyright 2026 The IREE Authors
//
// Licensed under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

// W28-C proposed patch applied to loom/serve/service/text/packing.c
// (reference 75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b).
//
// Two behavioural changes, everything else is byte-identical to the reference:
//
//   1. Rows are visited in ascending index order instead of rotating through the
//      persistent `service->cursor`, so the admitted set and the deferred row are a
//      function of the ready table alone (the cursor stays in the signature; the
//      epoch.c / service.c contract for next_row/next_span is unchanged).
//   2. The leftover budget is shared equally across the admitted rows instead of
//      poured into the first span until it reaches its ceiling. Rows whose ceiling is
//      below the equal quotient keep their ceiling and release their share to the
//      others (max-min fair share); the remainder below the final quotient is left
//      unspent and is picked up by the next epoch instead of being handed to one row.
//
// Effect on the cell the campaign measures (rows=4, token_capacity=4096, four
// 1025-token prompts, measured by W26-A as 1025/1025/1025/1021 + a 4-token
// continuation whose owner rotates with the row table): the plan becomes
// 1024/1024/1024/1024 + a 4-token 4-span continuation, identical for every row and
// for every session-to-row assignment.

#include "loom/serve/service/text/packing.h"

// Highest grant one span may reach in this epoch: the row's ready length bounded by
// the configured chunk size, never below what the row was already given.
static iree_host_size_t loom_serve_span_ceiling(
    const loom_serve_ready_span_t* ready, const loom_serve_packed_span_t* span,
    iree_host_size_t chunk_size) {
  return iree_max(span->token_count,
                  iree_min(ready[span->row_index].token_count, chunk_size));
}

loom_serve_packing_plan_t loom_serve_pack_spans(
    iree_host_size_t row_count, const loom_serve_ready_span_t* ready,
    iree_host_size_t token_capacity, iree_host_size_t span_capacity,
    iree_host_size_t chunk_size, iree_host_size_t cursor,
    loom_serve_packed_span_t* spans) {
  iree_host_size_t count = 0;
  iree_host_size_t remaining = token_capacity;
  iree_host_size_t deferred_row = row_count;
  for (iree_host_size_t visited = 0; visited < row_count; ++visited) {
    // W28-C: ascending resident order replaces the rotating cursor. With
    // span_capacity >= the number of eligible rows the admitted set no longer
    // depends on history at all; below that bound the lowest indices win slots,
    // which is deterministic without being arrival-dependent.
    const iree_host_size_t row = visited;  // was: (cursor + visited) % row_count
    if (!ready[row].token_count || ready[row].minimum_count > token_capacity) {
      continue;
    }
    if (count < span_capacity && ready[row].minimum_count <= remaining) {
      spans[count++] =
          (loom_serve_packed_span_t){row, ready[row].minimum_count};
      remaining -= ready[row].minimum_count;
    } else if (deferred_row == row_count) {
      // Filling a later gap must not lose the first deferred row's priority.
      deferred_row = row;
    }
    // Once admission is full and next priority is known, later rows cannot
    // change either decision.
    if (deferred_row < row_count && (!remaining || count == span_capacity)) {
      break;
    }
  }
  // W28-C: balanced expansion. The reference gives span 0 everything it can absorb
  // before span 1 sees a token, so an over-subscribed epoch truncates exactly one
  // row and which row is truncated is the row table. Sharing each round's budget in
  // equal quotients keeps every grant a function of the ready table, and the row
  // order stops mattering: 4 x 1025 -> 1024,1024,1024,1024 (t = 4096, the same v1
  // packet the deployed packer emits) with the 4-token remainder granted whole in
  // the following epoch. A round stops when nothing can absorb the quotient, so the
  // unspent remainder (< the number of rows still short) becomes padding.
  iree_host_size_t expanded_span = count;
  for (;;) {
    iree_host_size_t short_rows = 0;
    for (iree_host_size_t i = 0; i < count; ++i) {
      const iree_host_size_t limit =
          loom_serve_span_ceiling(ready, &spans[i], chunk_size);
      if (spans[i].token_count < limit) {
        ++short_rows;
      }
    }
    if (!remaining || !short_rows) {
      break;
    }
    const iree_host_size_t share = remaining / short_rows;
    if (!share) {
      break;  // Below one equal share: leave the remainder to the next epoch.
    }
    for (iree_host_size_t i = 0; i < count; ++i) {
      loom_serve_packed_span_t* span = &spans[i];
      const iree_host_size_t limit =
          loom_serve_span_ceiling(ready, span, chunk_size);
      const iree_host_size_t extra = iree_min(share, limit - span->token_count);
      if (extra && expanded_span == count) {
        expanded_span = i;
      }
      span->token_count += extra;
      remaining -= extra;
    }
  }
  iree_host_size_t next_row = cursor;
  iree_host_size_t next_span = 0;
  if (count) {
    const iree_host_size_t first = expanded_span < count ? expanded_span : 0;
    const iree_host_size_t following = spans[first].row_index + 1;
    next_row = following == row_count ? 0 : following;
    next_span = first + 1 == count ? 0 : first + 1;
  }
  const bool deferred = deferred_row < row_count;
  return (loom_serve_packing_plan_t){
      .span_count = count,
      .token_count = token_capacity - remaining,
      .next_row = deferred ? deferred_row : next_row,
      .next_span = next_span,
      .deferred = deferred,
  };
}
