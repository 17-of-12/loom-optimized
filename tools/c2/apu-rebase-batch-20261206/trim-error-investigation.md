# trim_error investigation — `POST /v1/pools/trim` HTTP 400 on every prefill probe

docs/50 row 12. Investigated 2026-12-07 (repo-only; no host service touched).

## Symptom

Every prefill record in this window carries `trim_error: "HTTP Error 400: Bad Request"`.
Scanned all 16 prefill records across `onbox/**/runs.jsonl`:

```
prefill records found: 16
cached_tokens values: {0: 16}
void reasons:          {'none': 16}
trim_error values:     {'HTTP Error 400: Bad Request': 16}
```

Sample (P12, arm A): `value 1600.7 tok/s, prompt_tokens 12053 (expect 12023, 0.25% dev),
wall 7.53 s (budget 30 s), cached_tokens 0` — a valid, cold measurement.

## Root cause (confirmed from the SDK 0.3.0 server binary)

`window.py::trim_pools` issues `POST /v1/pools/trim` with an **empty body** (`data=b"{}"`).
The server's trim parser (`loom_serve_resources_parse_trim`, and the endpoint's own strings in
`/home/austinsr/loom-0.3.0/.venv/bin/loom-serve`) requires two fields:

```
trim requires pool and target_bytes
trim requires a nonempty pool key
unknown trim pool '%.*s'
unknown, duplicate or wrongly typed trim field '%.*s'
```

i.e. a valid body is `{"pool": "<nonempty known pool key>", "target_bytes": <nonzero uint64>}`.
An empty object has no fields, so the parser takes the missing-fields path and returns HTTP 400.
`str(urllib.error.HTTPError)` renders only the status line, which is why the record shows the
generic "HTTP Error 400: Bad Request" rather than the specific reason.

## Impact — the measurements are valid

The trim is a PROTOCOL §3 / P12 hygiene step ("cold: fresh nonce, pool trim, cached_tokens must
be 0"), but the property it protects — `cached_tokens == 0` — is in fact guaranteed by the
**unique nonce / distinct prefix per trial**, not by the trim. All 16 records show
`cached_tokens: 0` and none was voided, so the cold-prefill requirement held on every probe
despite the trim never succeeding. The trim call is best-effort cleanup ("a failed trim is
recorded, not fatal"); its failure did not touch the measured request, which ran separately and
produced valid `value` and `prompt_tokens`. **No record in this window is affected.**

## Why no fix is shipped here

A correct body needs (a) the pool key and (b) a `target_bytes` policy. Neither is registered in
the repository: the arm deck (`deploy/inkling-apu-pool64.json`,
`tools/c2/apu-pool64-20261203/deck-inkling-apu-pool64.json`) carries only the model id
`inkling-apu-pool64`, not a trim pool key, and the `target_bytes` semantics (retained vs freed)
and a safe value are not recorded anywhere in the tree. Constructing a body would be a guess, and
it could not be verified against the live server because this task forbids host-service access.
Per the fail-closed rule, a plausible-looking trim body from an unverified pool key / target is
not shipped.

`window.py::trim_pools` carries a comment at the call site recording the contract and this
finding, so a future window that reuses the driver knows why the call 400s and what a correct
body requires. A complete fix needs the pool key and target policy from the serving deck on
strix-play (out of scope here), or the trim step dropped from the protocol on the grounds that
the unique nonce already guarantees coldness.

## Status

`investigated` — root cause identified with binary evidence; measurement validity confirmed
(16/16 cold, 0 voided); driver annotated; a verified fix requires information outside the repo.