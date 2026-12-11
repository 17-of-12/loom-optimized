# model-20261211 — the wall-time model as a check (L4 enforcement lane)

`docs/WALL-TIME-MODEL-20261211.md` states the programme's cost model in prose. This campaign turns
its falsifiable parts into checks and scores its predictions against what the tree now has. No
card, no service, no kernel changes: read-only except this directory and the model doc's Status
section.

## Contents

| file | what it is |
|---|---|
| `SCORE.md` | the score table: every falsifiable claim in the model, what the records show, HELD / REFUTED / UNTESTED |
| `lever_axis.py` | invariant (a): classifies a lane's lever axis (bytes / dispatches / occupancy / instructions), verifies every cited number against the committed record, and refuses any claim that quotes an instruction delta as a wall prediction without an E45 statement |
| `unknowns_check.py` | invariant (b): asserts §7's unknowns list against tree anchors, plus a completeness leg for facts that postdate §7/§8 |
| `records/lever-claims-20261211.json` | the five closed lanes (GGM, M16, LCP, SPL, NTH): lever, axes, quoted wall prediction, E45 statement, observed outcome, citations |
| `records/unknowns-anchors-20261211.json` | §7 items 1–7 bound to their tree anchors |
| `records/lds-staging-prediction-20261211.json` | the numeric prediction for §5 lever #1 (LDS staging of `g_ink_attn_split_swa` + `sconv1_swa_kv_prep`), with inputs, arithmetic, interval and falsifiers |

## Runs

    python3 lever_axis.py                 # batch over the five closed lanes; exit 0
    python3 lever_axis.py --check-one GGM # one lane; exit 1 = wall prediction REFUSED
    python3 unknowns_check.py             # §7 accuracy + completeness; exit 0

Both scripts are fail-closed: a cited number that does not recompute from its record, a missing
anchor file, or a new campaign directory touching an anchor's subject is a named error, never a
silently dropped check.

## Headline results (2026-12-11)

* C1's numeric prediction (+0.4 % [−0.7, +1.6]) is **UNTESTED**: the window closed DEPLOY-FAILED
  (arm B wedged the iGPU, zero B rounds). The gate's FAIL is not a confirmation.
* The predictor ranking holds for every closure it cites: rows 2–11 of the score table are HELD;
  the dispatch *price* (row 6) and the C1 residency route (row 5) are UNTESTED; §8's "tonight's
  window settles residency" is REFUTED as a forward-looking claim.
* `lever_axis.py` would have flagged all four null lanes (GGM, M16, LCP, SPL) before their card
  windows were bought, and flags NTH as the axis the model does not price.
* `unknowns_check.py`: §7 items 1–7 accurate; one new item added to the model doc's Status
  section (the C1 arm-B wedge — an L1-EXACT program change that wedged the device, and the loss
  of predictor 3's second datum).
* New prediction for the LDS-staging lever: **−3.1 % at 127K-class decode, −1.3 % at 192K-class,
  interval −1.1 % to −5.7 %**, with four named falsifiers and a bar consequence (a 192K-shape
  window does not pass the 2.5 % bar on this arithmetic).