# walls.jsonl — ceiling and marginal-gains records

Every claim that a bucket is at its roof, or that only marginal gains remain, must be a JSONL
record here, keyed to the package revision it was measured on. A revision change makes the record
stale; the morning report prints it as STALE and the tracker validator refuses to close a bundle
with an AT ROOF stop reason against a stale record.

Schema (one object per line):

```json
{
  "date": "YYYY-MM-DD",
  "package": "nemochonk",
  "revision": "0f0e1e17a6775a23f017228aa5f7d59e50ced9f1",
  "row": "decode-32k",
  "bucket": "moe-decode",
  "kind": "at-roof | ceiling-below-1pct | diminishing-returns | leader-net-zero | costs-another-row | correctness",
  "floor_ms": 0.0,
  "measured_ms": 0.0,
  "ratio": 0.0,
  "evidence": ["absolute-or-repo-relative paths"],
  "ablations": ["paths to zero-operand/no-op/most-removable ablations"],
  "designs_tried": 1,
  "reviewer": "agent-or-session",
  "reviewed": false
}
```

`reviewed` must be true and `kind` must be one of the six stop reasons in
`/home/austinsr/.agents/skills/loom-kb/method/decisions.md` §6. An unreviewed record is printed as
PENDING REVIEW, never as AT ROOF.
