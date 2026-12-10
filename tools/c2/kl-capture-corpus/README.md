# The KL capture corpus, pinned

`kl-entropy.txt` — 556,210 B, 184,000 tokens of high-entropy text. sha256
`030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3`.

**Why this file is committed.** Every KL arm in this tree — `kl-control-20261129`,
`spangard-20261130/card/scripts/kl_arm.sh`, the e1dot4 window, the headp40 evidence —
pins the corpus **by sha at `/tmp/kl-entropy.txt`** and refuses to run when the sha
moves ("no re-synthesis pre-registered"). `/tmp` is not durable and is a shared tmpfs
on venus (AGENTS trap 22), so on 2026-12-10 the corpus was found **absent from every
host except casper**, and every KL arm would have stopped at its precondition. The
sha was still recoverable on casper, so this is a copy of that byte-identical file,
committed so the pin has a durable home.

The instruments keep reading `/tmp/kl-entropy.txt` — do not repoint them in place
without re-running an arm, because the sha is what makes two arms comparable. Stage
it where the instrument expects it, then verify:

```bash
install -m 644 tools/c2/kl-capture-corpus/kl-entropy.txt /tmp/kl-entropy.txt
sha256sum /tmp/kl-entropy.txt    # 030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3
```

If the sha does not match, **stop**: a corpus that drifted invalidates every KL number
it produces, silently, because KL is computed between two arms fed the *same* file.
