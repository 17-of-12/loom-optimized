# Amendment 1 (2026-12-19, before analysis of the recorded window)

The window ran `20261219T145427Z` with the three depths registered in PROTOCOL.md. All four SHORT
records are **void under the protocol's own cache rule**: at a 518-token prompt the server returned
`cached_tokens=0` (the prefix cache's minimum unit is 4 KiB / 4,096 tokens), and PROTOCOL requires
`cached_tokens >= 0.95 * prompt_tokens` on measured legs. No prompt, arm, pin, threshold or measured
D32/D132 record changes.

Decision: SHORT is removed from the verdict depth set (retained in `runs.jsonl` as raw exploratory
data only); the pre-registered decision uses **D32 and D132**, the two depths the prior
`apu-ref-d3-vs-deployed-d3-20261207` protocol validated and the comparison this window replaces.
Thresholds and block plan remain unchanged.
