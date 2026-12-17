// Copyright 2026 The IREE Authors
//
// Licensed under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

// W28-C variant B: the SMALLEST possible patch - the budget-sharing half of the fix only.
//
// The reference cursor is used for two jobs at once:
//   (i)  which rows receive spans when span_capacity < the number of ready rows
//        (row-to-row fairness: the cursor round-robins the scarce slots), and
//  (ii)  which row gets truncated when token_capacity runs out (the bug W26-A/W27-A/B
//        measured: the truncation follows the row table / arrival order).
//
// The full patch (work/packing_proposed.c) removes both: rows are visited in ascending
// index order and the leftover budget is shared in equal quotients. Variant B keeps the
// cursor for (i) and only replaces the sequential pour with the equal-share rounds, so
// the diff is confined to the expansion loop and the plan's cursor contract is
// untouched. This file exists so the maintainer can see which half of the fix produces
// which effect; work/fairsim measures all three packers side by side.
//
// Measured difference (see REPORT.md section 5): for the p4096 rows=4 4x1025 cell both
// variants give every session the same plan (1024,1024,1024,1024); variant A also
// removes the four orderings of the span list (k_ordered 4 -> 1), variant B keeps them
// (k_ordered stays 4) because the span list still starts at the cursor.

#include "loom/serve/service/text/packing.h"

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
    const iree_host_size_t row = (cursor + visited) % row_count;  // unchanged
    if (!ready[row].token_count || ready[row].minimum_count > token_capacity) {
      continue;
    }
    if (count < span_capacity && ready[row].minimum_count <= remaining) {
      spans[count++] =
          (loom_serve_packed_span_t){row, ready[row].minimum_count};
      remaining -= ready[row].minimum_count;
    } else if (deferred_row == row_count) {
      deferred_row = row;
    }
    if (deferred_row < row_count && (!remaining || count == span_capacity)) {
      break;
    }
  }
  // Equal-share rounds replace the sequential pour (identical to the full patch).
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
      break;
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
