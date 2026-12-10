/* variant_build.c — full-program compile for the ctrl-fused variant.
 *
 * Phase 1: load the .loom module, select the named target profile (no hardware),
 *          run the command-product build (the same operation loom-serve's
 *          runtime JIT runs at registration; cf. loom-benchmark case_request.c)
 *          with the @llm.* config bindings from VARIANT_CONFIG (JSON string).
 * Phase 2 (VARIANT_COMPILE_REQUESTS=1): compile every published kernel request
 *          through the PREPARED_LOW target pipeline (full codegen, the same
 *          leaf operation serve's JIT runs on a cache miss).
 *
 * Usage: variant_build <program.loom> <family:selector> <out-prefix> [root ...]
 *   roots default to the 6 public command defs of the Inkling-2 program.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "loomc/loomc.h"
#include "loomc/context.h"
#include "loomc/module.h"
#include "loomc/source.h"
#include "loomc/workspace.h"
#include "loomc/compile.h"
#include "loomc/product.h"
#include "loomc/target/configured.h"
#include "loomc/target/cmd/program.h"

static const char *kDefaultRoots[] = {
    "llm_advance", "llm_verify", "llm_dflash_warm",
    "llm_dflash_propose", "llm_prep_q8_0g_q4_0s", "llm_prep_f32e_bf16c",
};

typedef struct {
  loomc_request_t **items;
  loomc_host_size_t count, cap;
} req_list_t;

static void dump_requests(const req_list_t *list, const char *dir) {
  char path[4096];
  for (loomc_host_size_t i = 0; i < list->count; i++) {
    loomc_source_t *src = loomc_request_source(list->items[i]);
    if (!src) continue;
    loomc_byte_span_t bytes = loomc_source_contents(src);
    snprintf(path, sizeof(path), "%s/req-%04zu.bin", dir, i);
    FILE *f = fopen(path, "wb");
    if (!f) continue;
    fwrite(bytes.data, 1, bytes.data_length, f);
    fclose(f);
  }
}

static loomc_status_t sink_publish(void *user_data, loomc_request_t *request) {
  req_list_t *list = (req_list_t *)user_data;
  if (list->count == list->cap) {
    list->cap = list->cap ? list->cap * 2 : 128;
    list->items = realloc(list->items, list->cap * sizeof(*list->items));
  }
  list->items[list->count++] = request;
  return loomc_ok_status();
}

static void fail(const char *what, loomc_status_t s) {
  char buf[2048];
  loomc_host_size_t len = 0;
  loomc_status_format(s, 0, NULL, &len);
  if (len > sizeof(buf) - 1) len = sizeof(buf) - 1;
  loomc_status_format(s, sizeof(buf), buf, &len);
  buf[len] = 0;
  fprintf(stderr, "FAIL %s: %s\n", what, buf);
  loomc_status_free(s);
}

static void dump_result(const loomc_result_t *result, const char *what) {
  if (!result) {
    printf("  (no result handle for %s)\n", what);
    return;
  }
  loomc_host_size_t n = loomc_result_diagnostic_count(result);
  if (n == 0) printf("  [%s] no diagnostics; succeeded=%d\n", what,
                     (int)loomc_result_succeeded(result));
  for (loomc_host_size_t i = 0; i < n && i < 8; i++) {
    const loomc_diagnostic_t *d = loomc_result_diagnostic_at(result, i);
    if (!d) continue;
    printf("  [%s] sev=%d code=", what, (int)d->severity);
    fwrite(d->code.data, 1, d->code.size, stdout);
    printf(" message=");
    fwrite(d->message.data, 1, d->message.size, stdout);
    if (d->formatted_text.size) {
      printf(" text=");
      fwrite(d->formatted_text.data, 1, d->formatted_text.size, stdout);
    }
    printf("\n");
  }
}

int main(int argc, char **argv) {
  if (argc < 4) {
    fprintf(stderr,
            "usage: %s <program.loom> <family:selector> <out-prefix> [root ...]\n",
            argv[0]);
    return 2;
  }
  const char *path = argv[1];
  const char *spec = argv[2];
  const char *prefix = argv[3];
  loomc_host_size_t n_roots = sizeof(kDefaultRoots) / sizeof(kDefaultRoots[0]);
  loomc_string_view_t *roots =
      (loomc_string_view_t *)calloc(n_roots, sizeof(loomc_string_view_t));
  if (argc > 4) {
    for (int i = 4; i < argc; i++) roots[i - 4] = loomc_make_cstring_view(argv[i]);
    n_roots = (loomc_host_size_t)(argc - 4);
  } else {
    for (loomc_host_size_t i = 0; i < n_roots; i++)
      roots[i] = loomc_make_cstring_view(kDefaultRoots[i]);
  }

  loomc_allocator_t alloc = loomc_allocator_system();
  struct timespec t0, t1;
  clock_gettime(CLOCK_MONOTONIC, &t0);
  int rc = 1;

  loomc_target_environment_t *env = NULL;
  loomc_status_t status =
      loomc_target_environment_create_configured(alloc, &env);
  if (!loomc_status_is_ok(status)) { fail("env create", status); return 1; }

  loomc_target_profile_t *profile = NULL;
  status = loomc_target_profile_select(env, loomc_make_cstring_view(spec), alloc,
                                       &profile);
  if (!loomc_status_is_ok(status)) { fail("profile select", status); return 1; }

  loomc_context_target_options_t target_options = {
      .type = LOOMC_STRUCTURE_TYPE_CONTEXT_TARGET_OPTIONS,
      .structure_size = sizeof(target_options),
      .target_environment = env,
  };
  loomc_context_options_t context_options = {
      .type = LOOMC_STRUCTURE_TYPE_CONTEXT_OPTIONS,
      .structure_size = sizeof(context_options),
      .next = &target_options,
  };
  loomc_context_t *ctx = NULL;
  status = loomc_context_create(&context_options, alloc, &ctx);
  if (!loomc_status_is_ok(status)) { fail("context create", status); return 1; }

  loomc_workspace_t *ws = NULL;
  status = loomc_workspace_create(NULL, alloc, &ws);
  if (!loomc_status_is_ok(status)) { fail("workspace create", status); return 1; }

  FILE *f = fopen(path, "rb");
  if (!f) { fprintf(stderr, "cannot open %s\n", path); return 1; }
  loomc_source_t *src = NULL;
  status = loomc_source_create_from_file(f, NULL, alloc, &src);
  fclose(f);
  if (!loomc_status_is_ok(status)) { fail("source create", status); return 1; }

  loomc_module_t *module = NULL;
  loomc_result_t *r1 = NULL;
  status = loomc_module_deserialize_text_from_source(ctx, ws, src, NULL, alloc,
                                                     &module, &r1);
  if (!loomc_status_is_ok(status)) { fail("deserialize api", status); return 1; }
  if (!loomc_result_succeeded(r1)) {
    printf("PARSE/TYPECHECK FAILED for %s:\n", path);
    dump_result(r1, "deserialize");
    loomc_result_release(r1);
    return 1;
  }
  clock_gettime(CLOCK_MONOTONIC, &t1);
  printf("parse+typecheck OK (%.2f s); building command product for %s...\n",
         (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) / 1e9, spec);

  const char *cjson = getenv("VARIANT_CONFIG");
  loomc_config_options_t config = {
      .json_object = loomc_make_cstring_view(cjson ? cjson : "{}"),
      .flags = LOOMC_CONFIG_POLICY_FLAG_REQUIRE_RESOLVED,
  };
  req_list_t requests = {0};
  loomc_cmd_program_module_options_t po = {
      .type = LOOMC_STRUCTURE_TYPE_CMD_PROGRAM_MODULE_OPTIONS,
      .structure_size = sizeof(po),
      .provider_name = loomc_make_cstring_view("variant-build"),
      .root_symbols = roots,
      .root_symbol_count = n_roots,
      .artifact_flags = LOOMC_EMIT_ARTIFACT_FLAG_PRIMARY |
                        LOOMC_EMIT_ARTIFACT_FLAG_TARGET_LISTING,
      .config = config,
      .target_profile = profile,
      .request_sink = (loomc_request_sink_t){.publish = sink_publish,
                                             .user_data = &requests},
  };
  loomc_product_t *product = NULL;
  loomc_result_t *r2 = NULL;
  status = loomc_cmd_program_product_build_module(ws, module, &po, alloc,
                                                  &product, &r2);
  if (!loomc_status_is_ok(status)) { fail("product build api", status); return 1; }
  if (!loomc_result_succeeded(r2)) {
    printf("PRODUCT BUILD FAILED for %s:\n", spec);
    dump_result(r2, "product");
    loomc_result_release(r2);
    loomc_result_release(r1);
    return 1;
  }
  loomc_host_size_t np = loomc_cmd_program_product_program_count(product);
  printf("product OK: %zu roots, %zu kernel requests published\n", np,
         requests.count);
  rc = 0;
  loomc_host_size_t na = loomc_result_artifact_count(r2);
  for (loomc_host_size_t i = 0; i < na; i++) {
    const loomc_artifact_t *a = loomc_result_artifact_at(r2, i);
    if (!a) continue;
    char name[4096];
    snprintf(name, sizeof(name), "%s.art%zu", prefix, i);
    status = loomc_artifact_write_to_path(a, loomc_make_cstring_view(name),
                                          alloc);
    if (loomc_status_is_ok(status))
      printf("  wrote %s (format=%.*s)\n", name, (int)a->format.size,
             a->format.data);
  }

  if (getenv("VARIANT_DUMP_REQUESTS"))
    dump_requests(&requests, getenv("VARIANT_DUMP_REQUESTS"));

  if (getenv("VARIANT_COMPILE_REQUESTS")) {
    loomc_compiler_t *compiler = NULL;
    status = loomc_compiler_create(ctx, NULL, alloc, &compiler);
    if (!loomc_status_is_ok(status)) { fail("compiler create", status); goto done; }

    loomc_target_pipeline_options_t tpo = {
        .type = LOOMC_STRUCTURE_TYPE_TARGET_PIPELINE_OPTIONS,
        .structure_size = sizeof(tpo),
        .kind = LOOMC_TARGET_PIPELINE_KIND_PREPARED_LOW,
    };
    loomc_pass_program_t *pp = NULL;
    loomc_result_t *rpp = NULL;
    status = loomc_pass_program_create_from_target_pipeline(ctx, &tpo, alloc, &pp,
                                                            &rpp);
    if (!loomc_status_is_ok(status)) { fail("pass program create", status); goto done; }
    if (!loomc_result_succeeded(rpp)) {
      printf("PASS PROGRAM FAILED:\n");
      dump_result(rpp, "pipeline");
      loomc_result_release(rpp);
      goto done;
    }
    loomc_result_release(rpp);

    struct timespec c0, c1;
    clock_gettime(CLOCK_MONOTONIC, &c0);
    unsigned ok = 0;
    for (loomc_host_size_t i = 0; i < requests.count; i++) {
      loomc_workspace_t *kws = NULL;
      status = loomc_workspace_create(NULL, alloc, &kws);
      if (!loomc_status_is_ok(status)) { fail("kernel workspace", status); break; }
      loomc_product_t *kp = NULL;
      loomc_result_t *kr = NULL;
      status = loomc_compile_request(compiler, kws, pp, requests.items[i], NULL,
                                     alloc, &kp, &kr);
      if (!loomc_status_is_ok(status)) {
        fail("compile_request api", status);
        loomc_workspace_release(kws);
        break;
      }
      if (!loomc_result_succeeded(kr)) {
        printf("KERNEL REQUEST %zu FAILED:\n", i);
        dump_result(kr, "kernel");
        loomc_result_release(kr);
        loomc_workspace_release(kws);
        break;
      }
      loomc_host_size_t ka = kp ? loomc_product_artifact_count(kp) : 0;
      ok++;
      if (i < 3 || i == requests.count - 1 || (i % 100) == 0) {
          printf("  req %zu/%zu OK artifacts=%zu\n", i, requests.count, ka);
      }
      if (kp) loomc_product_release(kp);
      loomc_result_release(kr);
      loomc_workspace_release(kws);
    }
    clock_gettime(CLOCK_MONOTONIC, &c1);
    printf("kernel compile: %u/%zu requests compiled (%.1f s)\n", ok,
           requests.count,
           (c1.tv_sec - c0.tv_sec) + (c1.tv_nsec - c0.tv_nsec) / 1e9);
    if (ok != requests.count) rc = 1;
    loomc_pass_program_release(pp);
    loomc_compiler_release(compiler);
  }

done:
  for (loomc_host_size_t i = 0; i < requests.count; i++)
    loomc_request_release(requests.items[i]);
  loomc_result_release(r2);
  loomc_result_release(r1);
  if (product) loomc_product_release(product);
  loomc_module_release(module);
  loomc_source_release(src);
  loomc_workspace_release(ws);
  loomc_context_release(ctx);
  loomc_target_profile_release(profile);
  loomc_target_environment_release(env);
  clock_gettime(CLOCK_MONOTONIC, &t1);
  printf("total: %.1f s, rc=%d\n",
         (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) / 1e9, rc);
  return rc;
}
