// Minimal iree/base/api.h shim for compiling the real packing.c standalone in the
// W25-C lane test. packing.c uses only iree_host_size_t, iree_max and iree_min.
#ifndef IREE_BASE_API_H_
#define IREE_BASE_API_H_

#include <stddef.h>

typedef size_t iree_host_size_t;

#define iree_max(a, b) ((a) > (b) ? (a) : (b))
#define iree_min(a, b) ((a) < (b) ? (a) : (b))

#endif  // IREE_BASE_API_H_
