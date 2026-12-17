# CORRECTIONS — errata for `w28c-fairsim-20261217T063248Z.json`

Date: 2026-12-17 (lane W30-A, post W29-C). The record JSON is **not edited in place**: its sha256
`139d4a597355ddffc0ea7b281fcf641a09249ef6fa1eb43c4fbe1af6a3ce15d5` is committed (root
`SHA256SUMS`, line 14861 at the time of writing) and cited by
`../w29-maintainer-spec/SPEC.md` (header), `loom-optimized:docs/DETERMINISM-BOUNDARY-20261217.md`
§8, and the `w27a-packing-order`, `w26b-rowscale-overrun` and `w29c-verify` reports. Editing the
record would invalidate every one of those citations, and the same wrong string is emitted by
`../bin/mkrecords.py` line 204, so editing either side breaks the W29-C R4 result ("regenerating
the record with `bin/mkrecords.py` is json-equal to the committed record apart from
`generated_utc`"). Errata below; originals untouched.

## E1 — `inputs.reference_packing_c.pin` names a path that does not exist

- **Field:** `inputs.reference_packing_c.pin`
- **Record says:** `"75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b (== w25c-abi-v1-surface/sources/pinning)"`
- **There is no** `tools/c2/refbase-20261215/w25c-abi-v1-surface/sources/pinning` (the directory
  holds `PINS.md`, `abi_v1.c`, `abi_v1.h`, `abi_v1.loom`, `abi_v1_test.loom`, `control.loom`,
  `packing.c`, `packing.h`, `prepare.loom` — listed 2026-12-17).
- **Correct statement:** the file whose sha256 is `75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b`
  is `../work/packing_ref.c` == `w25c-abi-v1-surface/sources/packing.c` (both re-hashed
  2026-12-17), and the pin is recorded twice inside the cited lane:
  `w25c-abi-v1-surface/sources/PINS.md` (table row `loom/src/loom/serve/service/text/packing.c`
  at that sha, checkout `casper:/home/austinsr/build/hrx-system` @
  `54b42d1d0c4c91a4cfd29b554152ca173a02ce39`) and
  `w25c-abi-v1-surface/tests/source-pins.sha256` line 5
  (`75f0f1dd…  packing.c`, sha256 of that file
  `038811a6a8f48225b4a1b64318554c525bb584441196fa87c937844a238277e5`).
- **Provenance:** `lean-kernel:docs/50-OPEN-ITEMS.md` row 399 (which also retracts the
  corresponding half of the REPORT's Friction item 1 — the pin existed twice, one copy inside the
  lane it cites; what the lane paid to discover was a filename). Same erratum in the REPORT's
  dated correction block (W30-A, 2026-12-17).
- **Same wrong string, same fix, no edit:** emitted by `../bin/mkrecords.py` line 204 into this
  field. Fixing the generator changes the regenerated record's hash and breaks R4's
  json-equality with the committed record; fixing only the record breaks its SHA256SUMS line and
  the citing documents. The erratum is the correction.

## Everything else in the record: re-verified, no errata

W29-C (`../w29c-verify/records/w29c-verification-20261217.json`, checks R4/C4, R6/C6, C14)
re-ran `bin/mkrecords.py` (json-equal except `generated_utc`), re-derived all 37 cells with an
independent `kverify` binary, reproduced the W27-A cross-check (21/21), and re-applied both
patches byte-identically. No other field of the record disagrees with its raw data.
